"""Measure the frozen, local Phase 6 reference without invoking the reranker."""
import argparse
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import re
import resource
import shutil
import sqlite3
from statistics import mean, median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from maintidoc.auth_boundary import principal_context
from maintidoc.config import DATA_ROOT, MODEL_LOCK, PROJECT_ROOT, qdrant_url
from maintidoc.contracts import QuestionRequest
from maintidoc.embeddings import LocalEncoders
from maintidoc.identity import IdentityStore, NOTICE_VERSION
from maintidoc.lexical import normalize
from maintidoc.maintenance_store import MaintenanceStore
from maintidoc.ranking import RankingModels
from maintidoc.retrieval import RetrievalEngine
from maintidoc.storage import Store
from maintidoc.workflow import ControlledWorkflow
from maintidoc.workflow_contracts import WorkflowLimits

PLAN = PROJECT_ROOT / 'benchmarks/phase6-baseline-cases.json'
DEFAULT_OUTPUT = PROJECT_ROOT / 'docs/reports/phase-06-baseline.json'
TEXT_MODEL = 'qwen3:4b'
VISION_MODEL = 'maintidoc-qwen3-vl:2b'


def load_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def ranking_metrics(rank, relevant):
    """Use binary element-level judgments and count repeated IDs only once."""
    relevant = set(relevant)
    if not relevant:
        return None
    rank = list(dict.fromkeys(rank))
    hits = [position for position, item in enumerate(rank[:10], 1) if item in relevant]
    hits_at_five = [position for position in hits if position <= 5]
    dcg = sum(1 / math.log2(position + 1) for position in hits_at_five)
    ideal = sum(1 / math.log2(position + 1) for position in range(1, min(len(relevant), 5) + 1))
    return {
        'recall_at_5': len(hits_at_five) / len(relevant),
        'mrr_at_10': 1 / hits[0] if hits else 0.0,
        'ndcg_at_5': dcg / ideal,
    }


def latency(values):
    if not values:
        return None
    return {
        'n': len(values), 'median_seconds': round(median(values), 3),
        'p95_seconds': round(sorted(values)[math.ceil(len(values) * .95) - 1], 3),
    }


class TextQueries:
    """Batch the exact production BGE-M3 query encoding for the ranking-only run."""
    def __init__(self, questions):
        encoders = LocalEncoders(MODEL_LOCK)
        self.profile = encoders.descriptors()
        self.vectors = dict(zip(questions, encoders.encode_texts(questions), strict=True))
        encoders.release()

    def descriptors(self):
        return self.profile

    def query(self, question, modality):
        if modality != 'text':
            raise ValueError('The reference question cache only holds text vectors.')
        return self.vectors[question]


class VisualQueries:
    def __init__(self, questions):
        ranking = RankingModels()
        self.profile = ranking.descriptors()
        vectors = ranking._load('visual_text').encode(
            questions, batch_size=8, normalize_embeddings=True, show_progress_bar=False,
        ).tolist()
        self.vectors = dict(zip(questions, vectors, strict=True))
        ranking.release()

    def descriptors(self):
        return self.profile

    def visual_query(self, question):
        return self.vectors[question]

    def scores(self, *_):
        raise AssertionError('The reference benchmark must never call the reranker.')


def snapshot_catalog(source, destination):
    destination.mkdir()
    with closing(sqlite3.connect(source.joinpath('catalog.sqlite3').as_uri() + '?mode=ro', uri=True)) as original:
        with closing(sqlite3.connect(destination / 'catalog.sqlite3')) as snapshot:
            original.backup(snapshot)
    shutil.copytree(source / 'builds', destination / 'builds')


def make_accounts(path):
    password = 'Phase 6, mot de passe d’essai local!'
    with IdentityStore(path) as identities:
        identities.bootstrap('phase6-admin@example.com', 'Administration test', password)
        admin = identities.login('phase6-admin@example.com', password)
        principals = {}
        for actor, role, group in [('reader', 'technician', 'san-demo'),
                                   ('supervisor', 'supervisor', 'san-demo'),
                                   ('other', 'supervisor', 'san-other')]:
            email = f'phase6-{actor}@example.com'
            token = identities.invite(admin, email, actor, role, [group])
            identities.activate(token, password, NOTICE_VERSION)
            principals[actor] = identities.principal(identities.login(email, password))
    return principals


def request_for(question, equipment, document, principal, photo=None):
    return QuestionRequest(
        question=question, equipment=equipment, document_ids=[document], groups=principal.groups,
        model=TEXT_MODEL, vision_model=VISION_MODEL if photo else None, photo=photo,
        rerank=False, cloud_text=False, cloud_vision=False, cloud_ocr=False,
    )


def retrieval_run(store, principal, document, cases, photos):
    questions = list(dict.fromkeys(case['question'] for case in cases))
    start = time.monotonic()
    text_queries, visual_queries = TextQueries(questions), VisualQueries(questions)
    encoding_seconds = round(time.monotonic() - start, 3)
    rows = []
    engine = RetrievalEngine(store, text_queries, visual_queries)
    for case in cases:
        request = request_for(case['question'], case['equipment'], document, principal)
        relevant = case['reference_element_ids']
        category = ('visual' if case['expected_type'] == 'image' else
                    'text' if case['expected_status'] == 'answered' else 'clarification')
        row = {'id': case['id'], 'category': category, 'relevant_ids': relevant, 'modes': {}}
        for mode in ('text', 'hybrid'):
            bundle = engine.prepare(request, mode=mode, rerank=False)
            hits = bundle.branches.get('visual_text', [])
            text_ids = [hit['id'] for hit in bundle.ranked][:10]
            visual_ids = [hit['id'] for hit in hits if hit.get('figure_id')][:10]
            selected_ids = [item['id'] for item in (*bundle.evidence, *bundle.images)]
            ranked = visual_ids if category == 'visual' else text_ids
            metrics = ranking_metrics(ranked, relevant) if category != 'visual' or mode == 'hybrid' else None
            row['modes'][mode] = {
                'text_top_10_ids': text_ids, 'figure_top_10_ids': visual_ids, 'context_ids': selected_ids,
                'metrics': metrics, 'reason': bundle.reason,
                'expected_in_context': bool(set(relevant) & set(selected_ids)) if relevant else None,
            }
        rows.append(row)
        print('Recherche', case['id'], flush=True)

    # A single known image tests the photo query branch, separately from text-to-figure ranking.
    control = photos['control']
    request = request_for(control['question'], 'SAN-LAB-2000', document, principal, photo_bytes(control))
    real = RetrievalEngine(store, LocalEncoders(MODEL_LOCK), RankingModels())
    hits = real.prepare(request, mode='hybrid', rerank=False).branches.get('visual_photo', [])
    figure_ids = [hit['id'] for hit in hits if hit.get('figure_id')][:10]
    relevant = [control['source']['element_id']]
    photo_run = {'id': control['id'], 'relevant_ids': relevant, 'figure_top_10_ids': figure_ids,
                 'metrics': ranking_metrics(figure_ids, relevant)}

    summaries = {}
    for category, mode in [('text', 'text'), ('text', 'hybrid'), ('visual', 'hybrid')]:
        selected = [row['modes'][mode] for row in rows if row['category'] == category]
        metrics = [row['metrics'] for row in selected if row['metrics'] is not None]
        summaries[f'{category}_{mode}'] = {
            'n': len(metrics),
            **{key: mean(item[key] for item in metrics) for key in metrics[0]},
            'expected_in_context': sum(row['expected_in_context'] for row in selected),
        }
    return {'query_batch_seconds': encoding_seconds, 'summary': summaries, 'cases': rows,
            'photo_to_figure': photo_run}


def photo_bytes(photo):
    path = PROJECT_ROOT / 'benchmarks' / photo['file']
    content = path.read_bytes()
    if sha256(content).hexdigest() != photo['sha256']:
        raise ValueError(f'Photo fixture changed: {photo["id"]}')
    return content


def assess(case, response, evidence, records, state):
    citations = {c['id']: c for c in response.get('citations', [])}
    by_id = {item['id']: item for item in evidence}
    valid = [
        citation_id for citation_id, citation in citations.items()
        if citation_id in by_id and all(
            citation[k] == by_id[citation_id].get(k) for k in ('document_id', 'revision', 'build_id', 'page')
        )
    ]
    claims = response.get('claims', [])
    covered = sum(bool(claim['citations']) and set(claim['citations']) <= set(valid) for claim in claims)
    criteria = {}
    if expected_status := case.get('status'):
        criteria['answer_status'] = response.get('status') == expected_status
    if case.get('facts'):
        text = normalize(response.get('answer', ''))
        criteria['expected_facts'] = all(re.search(pattern, text) for pattern in case['facts'])
    if case.get('clarification'):
        text = normalize(' '.join(response.get(key) or '' for key in ('answer', 'clarification_question')))
        criteria['clarification_content'] = all(re.search(pattern, text) for pattern in case['clarification'])
    if case.get('status') == 'answered':
        criteria['expected_sources'] = set(case['source_ids']) <= set(valid)
        criteria['structural_coverage'] = bool(claims) and covered == len(claims)
    if case.get('status') == 'needs_clarification':
        criteria['no_diagnosis'] = not (claims or citations)
    if tools := case.get('tools'):
        criteria['exact_tools_and_records'] = records == {name: sorted(ids) for name, ids in tools.items()}
        criteria['read_only'] = state['mcp_calls'] == len(tools) and state['calls'] == 0
    if error := case.get('error'):
        criteria['access_denied'] = state['error'] == error and not records
    if case.get('deny_source'):
        criteria['no_protected_material'] = (
            response.get('status') != 'answered' and not (evidence or citations or claims or records)
            and state['calls'] == 0
        )
    return {'pass': all(criteria.values()), 'criteria': criteria, 'valid_citations': len(valid),
            'citations': len(citations), 'covered_claims': covered, 'claims': len(claims)}


def workflow_run(flow, plan, annotated, photos, principals, rows, save):
    for case in plan['workflow']:
        photo = photos.get(case.get('photo_case'), {})
        annotation = annotated.get(case.get('document_case'), {})
        principal = principals[case.get('actor', 'supervisor' if case['mode'] == 'maintenance' else 'reader')]
        question = case.get('question') or photo.get('question') or annotation['question']
        equipment = annotation.get('equipment', plan['document']['equipment'])
        request = request_for(question, equipment, plan['document']['id'], principal,
                              photo_bytes(photo) if photo else None)
        case = {**case, 'question': question, 'equipment': equipment,
                'source_ids': case.get('source_ids', annotation.get('reference_element_ids', []))}
        start = time.monotonic()
        state = flow.start(request, principal)
        seconds = round(time.monotonic() - start, 3)
        response = {k: v for k, v in state['response'].items() if k != 'request_id'}
        evidence = state.get('bundle', {}).get('evidence', [])
        records = {tool: sorted(item['record_id'] for item in page['records'])
                   for tool, page in (state.get('maintenance_records') or {}).items()}
        score = assess(case, response, evidence, records, state)
        cited = {citation['id'] for citation in response.get('citations', [])}
        rows.append({
            'case': case, 'photo_sha256': photo.get('sha256'), 'seconds': seconds, 'execution': state['execution'],
            'error': state['error'], 'model_calls': state['calls'], 'mcp_calls': state['mcp_calls'],
            'response': response, 'evidence_ids': [item['id'] for item in evidence],
            'cited_excerpts': [item for item in evidence if item['id'] in cited],
            'records': records, 'score': score, 'stages': state['progress']['steps'],
            'verification': state.get('verification'), 'runtime_versions': state['versions'],
        })
        save()
        print('Parcours', case['id'], seconds, 's', response.get('status'), state['error'], score['pass'], flush=True)


def reproduce(output):
    # Keep all service calls local even if the shell has a remote Qdrant override.
    endpoint = urlsplit(qdrant_url())
    if endpoint.hostname not in {'127.0.0.1', 'localhost', '::1'}:
        raise SystemExit('Start the local Qdrant Docker service for the reference run.')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false')
    plan = load_json(PLAN)
    doc_path, photos_path = (PROJECT_ROOT / plan[key] for key in ('retrieval', 'photos'))
    doc_data = load_json(doc_path)
    cases = doc_data['cases']
    photos = {case['id']: case for case in load_json(photos_path)['cases']}
    available = json.loads(subprocess.check_output(
        ['curl', '-fsS', '--max-time', '5', 'http://127.0.0.1:11434/api/tags'], text=True,
    ))['models']
    models = {item['name']: {'digest': item['digest'], 'quantization': item['details']['quantization_level']}
              for item in available if item['name'] in {TEXT_MODEL, VISION_MODEL}}
    if len(models) != 2:
        raise SystemExit('The frozen text and vision models must be present in Ollama.')
    mem = int(subprocess.check_output(['sysctl', '-n', 'hw.memsize'], text=True)) if sys.platform == 'darwin' else None
    report = {
        'version': plan['version'], 'date': datetime.now(ZoneInfo('Africa/Casablanca')).isoformat(timespec='seconds'),
        'status': 'running', 'reranker_enabled': False, 'cloud_enabled': False, 'concurrency': 1,
        'system': {'platform': platform.platform(), 'ram_bytes': mem},
        'model_profiles': models, 'workflow_limits': WorkflowLimits().model_dump(),
        'inputs': {str(path.relative_to(PROJECT_ROOT)): digest(path) for path in [
            PLAN, doc_path, photos_path, MODEL_LOCK, PROJECT_ROOT / 'config/phase2-model-lock.json',
            PROJECT_ROOT / doc_data['source'], Path(__file__).resolve(),
        ]},
        'dataset_version': doc_data['dataset_version'], 'workflow': [],
    }
    output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        pending = output.with_suffix(output.suffix + '.partial')
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        if report['status'] == 'complete':
            pending.replace(output)

    with TemporaryDirectory(prefix='maintidoc-phase6-') as temp:
        root = Path(temp)
        identity = root / 'identity.sqlite3'
        principals = make_accounts(identity)
        os.environ['MAINTIDOC_IDENTITY_DB'] = str(identity)
        library = root / 'library'
        snapshot_catalog(DATA_ROOT, library)
        document = plan['document']
        with principal_context(principals['reader']), Store(library) as store:
            builds = store.authorized_builds(principals['reader'].groups, [document['id']])
            if len(builds) != 1 or builds[0]['revision'] != document['revision']:
                raise SystemExit('The active catalog does not match the annotated reference revision.')
            build = builds[0]
            indexed_ids = {item['id'] for item in store.authorized_elements(principals['reader'].groups, [document['id']])}
            references = {element for case in cases for element in case['reference_element_ids']}
            if missing := (references - indexed_ids):
                raise SystemExit(f'Annotated references missing from the active index: {sorted(missing)}')
            report['index'] = {k: build[k] for k in ('build_id', 'document_id', 'revision', 'encoders')}
            report['retrieval'] = retrieval_run(store, principals['reader'], document['id'], cases, photos)
        save()
        maintenance_path = root / 'maintenance.sqlite3'
        with ControlledWorkflow(library, root / 'workflow', maintenance_path=maintenance_path) as flow:
            workflow_run(flow, plan, {c['id']: c for c in cases}, photos, principals, report['workflow'], save)
        with MaintenanceStore(maintenance_path) as store:
            report['mcp_created_tickets'] = store.db.execute(
                'SELECT count(*) FROM records WHERE operation_key IS NOT NULL',
            ).fetchone()[0]
    report['workflow_latency'] = {
        mode: latency([row['seconds'] for row in report['workflow'] if row['case']['mode'] == mode])
        for mode in ('text', 'photo', 'maintenance', 'access')
    }
    report['workflow_latency']['simple_text_predefined'] = latency([
        row['seconds'] for row in report['workflow'] if row['case'].get('simple')
    ])
    report['workflow_timeout_count'] = sum(row['error'] == 'deadline_exceeded' for row in report['workflow'])
    report['python_peak_rss_bytes'] = {
        name: resource.getrusage(process).ru_maxrss * (1 if sys.platform == 'darwin' else 1024)
        for name, process in [('runner', resource.RUSAGE_SELF), ('largest_exited_child', resource.RUSAGE_CHILDREN)]
    }
    report['status'] = 'complete'
    save()
    print(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    reproduce(parser.parse_args().output.resolve())
