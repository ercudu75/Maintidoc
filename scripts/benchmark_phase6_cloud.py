"""Compare the MaintiDoc cloud chain with Ollama on the allowlisted fictional demo."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from benchmark_phase6 import (
    PLAN, PROJECT_ROOT, assess, digest, load_json, photo_bytes, request_for, snapshot_catalog,
)
from maintidoc.cloud_text import CLOUD_KEY_NAMES, configured_cloud_keys, is_cloud_demo
from maintidoc.config import DATA_ROOT, qdrant_url
from maintidoc.provider_policy import provider_suspended
from maintidoc.storage import Store
from maintidoc.workflow import ControlledWorkflow
from maintidoc.workflow_backend import ProcessBackend
from maintidoc.workflow_contracts import Principal, WorkflowLimits


SCENARIOS = PROJECT_ROOT / 'benchmarks/phase6-cloud-cases.json'
REFERENCE = PROJECT_ROOT / 'docs/reports/phase-06-baseline.json'
OUTPUT = PROJECT_ROOT / 'docs/reports/phase-06-cloud.json'
PROVIDERS = dict(zip(CLOUD_KEY_NAMES, ('Groq', 'Gemini'), strict=True))
PROFILES = {'cloud_chain': CLOUD_KEY_NAMES, 'gemini_text': ('GEMINI_API_KEY',), 'local': ()}


def available_keys():
    keys = configured_cloud_keys()
    identity = Path(os.getenv('MAINTIDOC_IDENTITY_DB') or DATA_ROOT / 'identity.sqlite3')
    if not identity.is_file():
        if os.environ.get('MAINTIDOC_IDENTITY_DB'):
            raise SystemExit('The configured provider suspension database is unavailable.')
        return {name: keys[name] for name in PROVIDERS if name in keys}
    # The synthetic operator mode never uses real accounts, but respects incident suspensions.
    with patch.dict(os.environ, {'MAINTIDOC_IDENTITY_DB': str(identity)}):
        return {name: keys[name] for name, provider in PROVIDERS.items()
                if name in keys and not provider_suspended(provider)}


def run_case(flow, case, profile, document, principal, annotations, photos):
    photo = photos.get(case.get('photo_case'))
    annotation = annotations.get(case.get('document_case'), {})
    question = case.get('question') or (photo or {}).get('question') or annotation['question']
    equipment = annotation.get('equipment', document['equipment'])
    request = request_for(question, equipment, document['id'], principal, photo_bytes(photo) if photo else None)
    request = request.model_copy(update={
        'cloud_text': profile != 'local', 'cloud_vision': bool(photo) and profile == 'cloud_chain',
    })
    case = {**case, 'question': question, 'source_ids': case.get('source_ids', annotation.get('reference_element_ids', []))}
    start = monotonic()
    state = flow.start(request, principal)
    seconds = round(monotonic() - start, 3)
    response = {key: value for key, value in state['response'].items() if key != 'request_id'}
    evidence = state.get('bundle', {}).get('evidence', [])
    score = assess(case, response, evidence, {}, state)
    cited_ids = {item['id'] for item in response.get('citations', [])}
    versions = state['versions'].get('answer', {})
    return {
        'case': case, 'profile': profile, 'seconds': seconds, 'execution': state['execution'],
        'error': state['error'], 'model_calls': state['calls'], 'mcp_calls': state['mcp_calls'],
        'photo_sha256': photo['sha256'] if photo else None, 'response': response, 'score': score,
        'stages': state['progress']['steps'], 'review': state.get('verification'),
        'model_attempts': versions.get('model_attempts', []) + versions.get('vision_attempts', []),
        'photo_ocr': versions.get('photo_ocr'),
        'cited_excerpts': [item for item in evidence if item['id'] in cited_ids],
    }


def run(output):
    if urlsplit(qdrant_url()).hostname not in {'127.0.0.1', 'localhost', '::1'}:
        raise SystemExit('The benchmark requires local Qdrant.')
    if os.environ.get('MAINTIDOC_IDENTITY_DB'):
        raise SystemExit('Run this operator benchmark in a separate process without an active account context.')
    keys = available_keys()
    if any(name not in keys for name in CLOUD_KEY_NAMES):
        raise SystemExit('Both API keys must be configured and both providers must be available under the local release policy.')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false')
    scenario = load_json(SCENARIOS)
    plan = load_json(PLAN)
    baseline = load_json(REFERENCE)
    annotation_path, photo_path = (PROJECT_ROOT / plan[key] for key in ('retrieval', 'photos'))
    annotations = {item['id']: item for item in load_json(annotation_path)['cases']}
    photos = {item['id']: item for item in load_json(photo_path)['cases']
              if item['id'] in scenario['approved_photo_fixtures']}
    baseline_cases = {item['id']: item for item in plan['workflow']}
    cases = {**baseline_cases, scenario['additional_case']['id']: scenario['additional_case']}
    run_ids = {
        'cloud_chain': [*scenario['reference_cases'], scenario['additional_case']['id']],
        'gemini_text': scenario['provider_comparison'], 'local': scenario['provider_comparison'],
    }
    selected = {case_id for profile_ids in run_ids.values() for case_id in profile_ids}
    for case_id in selected:
        if (photo_id := cases[case_id].get('photo_case')) and photo_id not in photos:
            raise SystemExit(f'Unapproved image in benchmark case {case_id}.')

    report = {
        'version': scenario['version'], 'date': datetime.now(ZoneInfo('Africa/Casablanca')).isoformat(timespec='seconds'),
        'status': 'running', 'reference_sha256': digest(REFERENCE), 'build': baseline['index'],
        'limits': WorkflowLimits().model_dump(), 'concurrency': 1, 'reranker_enabled': False,
        'scope': 'Fictional technical demo only, synthetic operator profile, no real account or tickets.',
        'inputs': {str(path.relative_to(PROJECT_ROOT)): digest(path) for path in [
            SCENARIOS, PLAN, annotation_path, photo_path, Path(__file__).resolve(),
        ]},
        'local_reference': [{'id': row['case']['id'], 'seconds': row['seconds'], 'score': row['score'],
                             'status': row['response'].get('status')}
                            for row in baseline['workflow'] if row['case']['id'] in scenario['reference_cases']],
        'rows': [],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    pending = output.with_suffix(output.suffix + '.partial')

    def save():
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    with TemporaryDirectory(prefix='maintidoc-phase6-cloud-') as tmp:
        root = Path(tmp)
        library = root / 'library'
        snapshot_catalog(DATA_ROOT, library)
        principal = Principal(subject='phase6-demo-operator', session_id='phase6-demo-operator-session', groups=['san-demo'])
        document = plan['document']
        with Store(library) as store:
            builds = store.authorized_builds(principal.groups, [document['id']])
            if (len(builds) != 1 or not is_cloud_demo(builds[0])
                    or builds[0]['build_id'] != report['build']['build_id']):
                raise SystemExit('The active index must match the exact fictional baseline manual.')
        for profile, allowed in PROFILES.items():
            backend = ProcessBackend(library)
            # Filter credential availability only. The production worker makes and validates every provider call.
            def profile_keys():
                current = available_keys()
                return {name: current[name] for name in allowed if name in current}

            with patch('maintidoc.workflow_backend.configured_cloud_keys', side_effect=profile_keys):
                with ControlledWorkflow(library, root / profile, backend=backend) as flow:
                    for case_id in run_ids[profile]:
                        row = run_case(flow, cases[case_id], profile, document, principal, annotations, photos)
                        report['rows'].append(row)
                        save()
                        providers = [(item['provider'], item['outcome']) for item in row['model_attempts']]
                        print(profile, case_id, row['seconds'], row['response'].get('status'), providers, flush=True)
    report['status'] = 'complete'
    save()
    pending.replace(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    run(parser.parse_args().output.resolve())
