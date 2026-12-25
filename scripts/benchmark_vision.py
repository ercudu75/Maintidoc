"""Replay the fixed Vision fixtures through the local controlled workflow."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ollama import Client

from maintidoc.config import DATA_ROOT, PROJECT_ROOT
from maintidoc.contracts import QuestionRequest
from maintidoc.storage import Store
from maintidoc.workflow import ControlledWorkflow
from maintidoc.workflow_contracts import Principal, WorkflowLimits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path, help='Path for raw results.')
    parser.add_argument('--case', action='append', help='Only run the given case. May be repeated.')
    args = parser.parse_args()
    output = args.output
    manifest = PROJECT_ROOT / 'benchmarks' / 'vision-cases.json'
    suite = json.loads(manifest.read_text(encoding='utf-8'))
    selected = set(args.case or [])
    if selected - {case['id'] for case in suite['cases']}:
        parser.error('Unknown Vision benchmark case.')
    cases = [case for case in suite['cases'] if not selected or case['id'] in selected]
    document = 'SAN-MAN-001'
    text_model, vision_model = 'qwen3:4b', 'maintidoc-qwen3-vl:2b'
    principal = Principal(subject='vision-benchmark', session_id=str(uuid4()), groups=['san-demo'])
    limits = WorkflowLimits(seconds=180)
    with Store(DATA_ROOT) as store:
        active, = store.authorized_builds(principal.groups, [document])
    available = {model.model: model.digest for model in Client().list().models}
    report = {
        'started_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'suite': suite['version'],
        'document': {key: active[key] for key in ('document_id', 'revision', 'build_id', 'source_hash')},
        'models': {model: available[model] for model in (text_model, vision_model)},
        'limits': limits.model_dump(),
        'protocol': 'Une exécution par image dans le parcours contrôlé. Les photos sont jointes à la demande. Le SAN-LAB-2000 est le contexte documentaire saisi et le modèle visible doit encore être distingué. Reranker désactivé.',
        'cases': [],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='maintidoc-vision-benchmark-') as folder:
        with ControlledWorkflow(DATA_ROOT, Path(folder), limits=limits) as workflow:
            for case in cases:
                photo = (manifest.parent / case['file']).read_bytes()
                if sha256(photo).hexdigest() != case['sha256']:
                    raise ValueError(f"Image modifiée : {case['file']}")
                request = QuestionRequest(question=case['question'], equipment='SAN-LAB-2000',
                                          document_ids=[document], photo=photo,
                                          model=text_model, vision_model=vision_model)
                print(f"Essai {case['id']} · {case['label']}", flush=True)
                result = workflow.start(request, principal)
                row = {key: result.get(key) for key in ('execution', 'response', 'error', 'elapsed', 'calls', 'trace', 'progress')}
                row['support_checks'] = result.get('result', {}).get('support_checks', [])
                report['cases'].append({'case': case, **row})
                output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                response = row['response']
                print(f"{case['id']} : {response['status']} en {row['elapsed']:.1f} s ({row['calls']} appels)", flush=True)
                print(response['clarification_question'] or response['answer'], flush=True)


if __name__ == '__main__':
    main()
