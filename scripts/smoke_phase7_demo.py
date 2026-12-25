"""Run the local demo through real services on fictional accounts and ticket state."""
import argparse
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import resource
from secrets import token_urlsafe
import socket
import sqlite3
from time import monotonic
from zoneinfo import ZoneInfo

from benchmark_phase6 import snapshot_catalog
from check_phase7_ready import local_url
from maintidoc.config import PROJECT_ROOT
from maintidoc.contracts import QuestionRequest
from maintidoc.identity import IdentityStore, NOTICE_VERSION
from maintidoc.maintenance_contracts import TicketDraft, TicketReview
from maintidoc.maintenance_store import MaintenanceStore
from maintidoc.workflow import ControlledWorkflow, WorkflowAccessError

EQUIPMENT = 'SAN-LAB-2000'
DOCUMENT = 'SAN-MAN-001'
FIXTURES = PROJECT_ROOT / 'benchmarks/vision-fixtures'


def start_accounts(path):
    password = os.environ.get('MAINTIDOC_PHASE07_FIXTURE_PASSWORD') or token_urlsafe(24)
    with IdentityStore(path) as store:
        store.bootstrap('admin@example.com', 'Administration démo', password)
        admin = store.login('admin@example.com', password)
        principals = {}
        for name, role, group in [('requester', 'user', 'san-demo'), ('supervisor', 'supervisor', 'san-demo'),
                                  ('outsider', 'technician', 'san-other')]:
            address = f'{name}@example.com'
            token = store.invite(admin, address, name, role, [group])
            store.activate(token, password, NOTICE_VERSION)
            principals[name] = store.principal(store.login(address, password))
    return principals


def start(flow, principal, question, photo=None):
    return flow.start(QuestionRequest(
        question=question, equipment=EQUIPMENT, document_ids=[DOCUMENT], rerank=False,
        model='qwen3:4b', vision_model='maintidoc-qwen3-vl:2b' if photo else None,
        photo=(FIXTURES / photo).read_bytes() if photo else None,
    ), principal)


def snapshot_database(source, destination):
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as database:
        with closing(sqlite3.connect(destination)) as target:
            database.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                raise RuntimeError('La copie SQLite a échoué au contrôle d’intégrité.')
    destination.chmod(0o600)


def count_tickets(path):
    with MaintenanceStore(path) as store:
        return store.db.execute('SELECT count(*) FROM records WHERE operation_key IS NOT NULL').fetchone()[0]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def cites(result, page):
    return result.get('response', {}).get('status') == 'answered' and any(
        citation['document_id'] == DOCUMENT and citation['page'] == page
        for citation in result['response']['citations']
    )


def timed(report, name, action):
    started = monotonic()
    try:
        result = action()
    except Exception as exc:
        report['checks'][name] = {'ok': False, 'seconds': round(monotonic() - started, 3), 'error': str(exc)}
        raise
    report['checks'][name] = {'ok': True, 'seconds': round(monotonic() - started, 3), **result}


def request_release_smoke(root, qdrant, output):
    os.environ['MAINTIDOC_QDRANT_URL'] = local_url(qdrant)
    os.environ['MAINTIDOC_IDENTITY_DB'] = str(root / 'identity.sqlite3')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false')
    library = root
    maintenance = root / 'maintenance-demo.sqlite3'
    principals = start_accounts(root / 'identity.sqlite3')
    reader, supervisor, outsider = (principals[role] for role in ('requester', 'supervisor', 'outsider'))
    report = {'status': 'running', 'date': datetime.now(ZoneInfo('Africa/Casablanca')).isoformat(timespec='seconds'),
              'checks': {}, 'lock_sha256': sha256((PROJECT_ROOT / 'uv.lock').read_bytes()).hexdigest()}

    def manager():
        return ControlledWorkflow(library, root / 'workflow', maintenance_path=maintenance)

    def documentary(flow, question, page, photo=None, expect_model=False):
        result = start(flow, reader, question, photo)
        require(cites(result, page), f'Citation attendue page {page}, état {result.get("error")}.')
        if expect_model:
            require(result['calls'] > 0 and result['response']['observations'], 'Le modèle de vision n’a pas été exercé.')
        return {'page': page, 'model_calls': result['calls'], 'mcp_calls': result['mcp_calls']}

    def unclear(flow):
        result = start(flow, reader, 'Cette photo permet-elle de confirmer que l’alarme AL-01 est observée sur le SAN-LAB-2000 ?',
                       'fig-04-blur.png')
        response = result['response']
        require(response['status'] == 'needs_clarification' and not response['claims'], 'Une clarification était attendue.')
        return {'clarification': response['clarification_question'], 'model_calls': result['calls']}

    def history(flow):
        result = start(flow, supervisor, 'Consulte l’historique, les tickets ouverts et clôturés')
        names = sorted(result.get('maintenance_records', {}))
        require(names == ['get_closed_tickets', 'get_equipment_history', 'get_open_tickets'],
                f'Consultation MCP incomplète. {result.get("error")}')
        return {'tools': names, 'mcp_calls': result['mcp_calls']}

    def denied(flow):
        result = start(flow, outsider, 'Que signifie AL-02 ?')
        require(result.get('error') == 'inaccessible_sources' and not result['response']['citations'],
                'La source ne doit pas être lisible hors groupe.')
        return {'code': result['error']}

    def prepare(flow, code):
        result = start(flow, reader, f'Prépare un ticket pour le code {code}.')
        require(result['execution'] == 'waiting_for_approval',
                f'Brouillon attendu. État {result["execution"]}, cause {result.get("error")}.')
        return result['run_id'], TicketDraft.model_validate(result['ticket_draft'])

    def decide(draft, decision):
        return TicketReview(decision=decision, revision=draft.revision, digest=draft.digest(),
                            reason='Exercice de refus.' if decision == 'reject' else None)

    try:
        with manager() as flow:
            timed(report, 'texte_page_3', lambda: documentary(flow, 'Quel est le rôle du WWPN ?', 3))
            timed(report, 'panneau_page_5', lambda: documentary(
                flow, 'Quel code d’alarme est affiché sur cette photo, et que signifie-t-il dans le manuel ?',
                5, 'panel-al-02.png'))
            timed(report, 'figure_modele_local', lambda: documentary(
                flow, 'Que signifie AL-01 dans le manuel ? Décris aussi les couleurs visibles sur cette image.',
                5, 'fig-04.png', expect_model=True))
            timed(report, 'photo_floue', lambda: unclear(flow))
            timed(report, 'lecture_mcp', lambda: history(flow))
            timed(report, 'droits_documentaires', lambda: denied(flow))
            pending = []

            def draft_without_write():
                pending.extend(prepare(flow, 'AL-03'))
                require(count_tickets(maintenance) == 0, 'Un brouillon ne doit pas ouvrir de ticket.')
                return {'tickets': 0}

            timed(report, 'brouillon_sans_ecriture', draft_without_write)

        with manager() as flow:
            def approved_once():
                run_id, draft = pending
                result = flow.review_ticket(run_id, reader, decide(draft, 'approve'))
                outcome = result.get('ticket_outcome') or {}
                require(outcome.get('status') == 'created', f'Création non confirmée. {result.get("error")}')
                ticket = outcome['receipt']['record_id']
                try:
                    flow.review_ticket(run_id, reader, decide(draft, 'approve'))
                except ValueError:
                    pass
                else:
                    raise RuntimeError('Une validation répétée aurait dû être bloquée.')
                require(count_tickets(maintenance) == 1, 'Une seule création attendue après validation.')
                return {'ticket_id': ticket, 'tickets': 1, 'repeated_approval_blocked': True}

            def reject_ticket():
                run_id, draft = prepare(flow, 'AL-01')
                result = flow.review_ticket(run_id, reader, decide(draft, 'reject'))
                require(result['ticket_outcome']['status'] == 'rejected' and count_tickets(maintenance) == 1,
                        'Le refus ne doit pas créer de ticket supplémentaire.')
                return {'tickets': 1, 'outcome': 'rejected'}

            timed(report, 'approbation_apres_redemarrage_workflow', approved_once)
            timed(report, 'refus_sans_creation', reject_ticket)

        def restore_state():
            restored = root / 'state-restored'
            restored.mkdir()
            (restored / 'workflow').mkdir()
            for relative in ('identity.sqlite3', 'maintenance-demo.sqlite3', 'workflow/workflow.sqlite3'):
                snapshot_database(root / relative, restored / relative)
            require(count_tickets(restored / 'maintenance-demo.sqlite3') == 1, 'Le ticket doit survivre à la copie.')
            os.environ['MAINTIDOC_IDENTITY_DB'] = str(restored / 'identity.sqlite3')
            try:
                with ControlledWorkflow(library, restored / 'workflow',
                                        maintenance_path=restored / 'maintenance-demo.sqlite3') as restored_flow:
                    try:
                        restored_flow.review_ticket(pending[0], reader, decide(pending[1], 'approve'))
                    except (WorkflowAccessError, ValueError):
                        pass
                    else:
                        raise RuntimeError('La copie ne doit pas rejouer une décision.')
            finally:
                os.environ['MAINTIDOC_IDENTITY_DB'] = str(root / 'identity.sqlite3')
            require(count_tickets(restored / 'maintenance-demo.sqlite3') == 1, 'Un ticket a été rejoué.')
            return {'restored_ticket_count': 1, 'restored_approval_blocked': True}

        def unavailable():
            with socket.socket() as reserve:
                reserve.bind(('127.0.0.1', 0))
                os.environ['MAINTIDOC_QDRANT_URL'] = f'http://127.0.0.1:{reserve.getsockname()[1]}'
                try:
                    with manager() as flow:
                        state = start(flow, reader, 'Que signifie AL-02 ?')
                finally:
                    os.environ['MAINTIDOC_QDRANT_URL'] = qdrant
            require(state['response']['status'] == 'error' and not state['response']['citations'],
                    'L’indisponibilité doit échouer sans inventer de réponse.')
            return {'code': state['error']}

        timed(report, 'restauration_etat_fictif', restore_state)
        timed(report, 'panne_qdrant_isolee', unavailable)
        with manager() as flow:
            timed(report, 'reprise_apres_panne', lambda: documentary(flow, 'Quel est le rôle du WWPN ?', 3))
        report['status'] = 'passed'
    except Exception:
        report['status'] = 'failed'
        raise
    finally:
        report['largest_worker_rss_bytes'] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', type=Path, required=True, help='Restored documentation library only.')
    parser.add_argument('--state', type=Path, required=True, help='Fresh, disposable directory.')
    parser.add_argument('--qdrant', default='http://127.0.0.1:16333')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--prepare-only', action='store_true', help='Initialize demo accounts without running the smoke test.')
    args = parser.parse_args()
    if args.prepare_only and not os.environ.get('MAINTIDOC_PHASE07_FIXTURE_PASSWORD'):
        parser.error('Set MAINTIDOC_PHASE07_FIXTURE_PASSWORD for the accounts you will use in the browser.')
    if not args.prepare_only and not args.output:
        parser.error('--output is required for the smoke test.')
    directory = args.state.resolve()
    snapshot_catalog(args.library.resolve(), directory)
    directory.chmod(0o700)
    if args.prepare_only:
        start_accounts(directory / 'identity.sqlite3')
        print('Comptes fictifs initialisés dans le dossier de démonstration.')
    else:
        request_release_smoke(directory, args.qdrant, args.output.resolve())
