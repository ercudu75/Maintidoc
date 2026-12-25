"""Check the deployed Kiri application from inside the Streamlit container."""
import json
import os
import sys
from time import monotonic

import httpx

from maintidoc.config import DATA_ROOT, ollama_url, qdrant_url
from maintidoc.contracts import QuestionRequest
from maintidoc.identity import IdentityStore
from maintidoc.workflow import ControlledWorkflow
from maintidoc.workflow_contracts import WorkflowLimits

DOCUMENT = 'SAN-MAN-001'
EQUIPMENT = 'SAN-LAB-2000'


def get_json(url):
    response = httpx.get(url, timeout=8, trust_env=False)
    response.raise_for_status()
    return response.json()


def check_endpoints():
    qdrant = qdrant_url()
    ollama = ollama_url()
    httpx.get(f'{qdrant}/readyz', timeout=8, trust_env=False).raise_for_status()
    httpx.get('http://127.0.0.1:8501/_stcore/health', timeout=8, trust_env=False).raise_for_status()
    tags = get_json(f'{ollama}/api/tags')['models']
    models = {item['name']: item['digest'] for item in tags if item['name'] in {'qwen3:4b', 'maintidoc-qwen3-vl:2b'}}
    if len(models) != 2:
        raise RuntimeError('Les modèles Ollama du profil de démo doivent être disponibles sur le Mac.')
    return {'urls': {'qdrant': qdrant, 'ollama': ollama}, 'qdrant': get_json(qdrant)['version'],
            'ollama': get_json(f'{ollama}/api/version')['version'], 'models': models}


def check_request(flow, principal, question, page, expected_model_calls):
    request = QuestionRequest(
        question=question, equipment=EQUIPMENT, document_ids=[DOCUMENT], model='qwen3:4b',
        rerank=False,
    )
    started = monotonic()
    state = flow.start(request, principal)
    duration = round(monotonic() - started, 3)
    response = state['response']
    valid = any(citation['document_id'] == DOCUMENT and citation['page'] == page
                for citation in response.get('citations', []))
    trace = [item['node'] for item in state['trace']]
    result = {'seconds': duration, 'status': response.get('status'), 'reason': state.get('error'),
              'pages': sorted({item['page'] for item in response.get('citations', [])}), 'trace': trace,
              'local_attempts': state['versions'].get('answer', {}).get('model_attempts', []),
              'model_calls': state['calls']}
    result['ok'] = valid and response.get('status') == 'answered' and state['calls'] >= expected_model_calls
    return result


def main():
    password = os.environ['MAINTIDOC_PHASE07_FIXTURE_PASSWORD']
    path = DATA_ROOT / 'identity.sqlite3'
    os.environ['MAINTIDOC_IDENTITY_DB'] = str(path)
    with IdentityStore(path) as store:
        principal = store.principal(store.login('requester@example.com', password))
    report = {'status': 'failed', 'endpoints': check_endpoints()}
    with ControlledWorkflow(DATA_ROOT, DATA_ROOT / 'workflow', limits=WorkflowLimits(seconds=120)) as flow:
        report['document'] = check_request(
            flow, principal, 'À quoi sert la carte HBA selon le manuel du SAN-LAB-2000 ?', 3, 2,
        )
    report['status'] = 'passed' if (
        report['document']['ok'] and 'retrieve' in report['document']['trace']
        and {attempt['stage'] for attempt in report['document']['local_attempts']
             if attempt['provider'] == 'Ollama' and attempt['outcome'] == 'completed'} == {'generation', 'review'}
    ) else 'failed'
    # Report only metadata, timing and the expected citations' pages, never credentials or raw prompts.
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report['status'] == 'passed'


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
