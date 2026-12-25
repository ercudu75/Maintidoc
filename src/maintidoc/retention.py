"""Idempotent local maintenance retention; dry-run is the command default.

This command does not claim erasure of OS backups, mailboxes, cloud provider
copies or arbitrary personal information embedded in an administrative corpus.
"""
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import sqlite3
import time

from pydantic import BaseModel, ConfigDict, Field

from .config import PROJECT_ROOT, DATA_ROOT


class RetentionPolicy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    invitation_valid_hours: int = Field(default=24,ge=1,le=72)
    invitation_cleanup_hours: int = Field(default=48,ge=24,le=72)
    audit_event_days: int = Field(default=180,ge=1,le=365)
    draft_days: int = Field(default=30,ge=1,le=180)
    closed_ticket_days: int = Field(default=180,ge=1,le=3650)
    closed_privacy_case_days: int | None = Field(default=None, ge=1, le=3650)


def load_policy():
    path = PROJECT_ROOT/'config/retention-policy.json'
    return RetentionPolicy.model_validate_json(path.read_text()) if path.exists() else RetentionPolicy()


def purge_maintenance(path, *, apply=False, now=None, policy=None, active_workflows=False):
    from .maintenance_store import MaintenanceStore
    now = time.time() if now is None else now
    policy = policy or load_policy()
    stamp = lambda days: datetime.fromtimestamp(now-days*86400,timezone.utc).isoformat(timespec='seconds')
    with MaintenanceStore(Path(path)) as store:
        store.db.execute('CREATE TABLE IF NOT EXISTS retention_holds(ticket_id TEXT PRIMARY KEY,reason TEXT NOT NULL,review_at REAL NOT NULL)')
        with store._write():
            drafts = [r[0] for r in store.db.execute("SELECT draft_id FROM drafts WHERE status IN ('rejected','awaiting_approval','approved') AND expires<?",(now-policy.draft_days*86400,))]
            tickets = [] if active_workflows else [r[0] for r in store.db.execute("""SELECT r.record_id FROM records r
                JOIN ticket_closure_approvals c ON c.record_id=r.record_id AND c.closed_at IS NOT NULL
                WHERE r.status='closed' AND c.closed_at<?
                AND NOT EXISTS(SELECT 1 FROM retention_holds h WHERE h.ticket_id=r.record_id)
                AND NOT EXISTS(SELECT 1 FROM records other WHERE json_extract(other.payload,'$.related_ticket_id')=r.record_id)
                AND NOT EXISTS(SELECT 1 FROM drafts d WHERE d.status NOT IN ('created','rejected') AND json_extract(d.payload,'$.related_ticket_id')=r.record_id)
                LIMIT 100""",(stamp(policy.closed_ticket_days),))]
            event_count = store.db.execute('SELECT count(*) FROM audit_events WHERE timestamp<?',(stamp(policy.audit_event_days),)).fetchone()[0]
            counts = {'dry_run':not apply,'expired_drafts':len(drafts),'expired_closed_tickets':len(tickets),'expired_events':event_count,
                      'closed_ticket_cleanup_deferred':bool(active_workflows),
                      'holds_due_review':store.db.execute('SELECT count(*) FROM retention_holds WHERE review_at<?',(now,)).fetchone()[0]}
            if apply:
                for draft_id in drafts:
                    store.db.execute('DELETE FROM approvals WHERE draft_id=?',(draft_id,))
                    store.db.execute('DELETE FROM drafts WHERE draft_id=?',(draft_id,))
                for ticket_id in tickets:
                    row = store.db.execute('SELECT operation_key FROM records WHERE record_id=?',(ticket_id,)).fetchone()
                    draft_ids = [r[0] for r in store.db.execute('SELECT draft_id FROM approvals WHERE operation_key=?',(row[0],))]
                    for draft_id in draft_ids:
                        store.db.execute('DELETE FROM approvals WHERE draft_id=?',(draft_id,))
                        store.db.execute('DELETE FROM drafts WHERE draft_id=?',(draft_id,))
                    store.db.execute('DELETE FROM ticket_messages WHERE ticket_id=?',(ticket_id,))
                    store.db.execute('DELETE FROM ticket_security WHERE ticket_id=?',(ticket_id,))
                    store.db.execute('DELETE FROM ticket_actions WHERE ticket_id=?',(ticket_id,))
                    store.db.execute('DELETE FROM ticket_closure_approvals WHERE record_id=?',(ticket_id,))
                    store.db.execute('DELETE FROM records WHERE record_id=?',(ticket_id,))
                store.db.execute('DELETE FROM audit_events WHERE timestamp<?',(stamp(policy.audit_event_days),))
            return counts


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    DATA_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (DATA_ROOT/'.retention.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Un nettoyage est déjà en cours.') from None
        try:
            report = run_retention(args.apply)
        except Exception:
            if args.apply:
                record_retention_status('failed')
            raise
        if args.apply:
            record_retention_status('completed', report)
        print(json.dumps(report,ensure_ascii=False))


def record_retention_status(outcome, report=None):
    path = DATA_ROOT/'retention-status.json'
    try:
        previous = json.loads(path.read_text(encoding='utf-8'))
        last_success = previous.get('last_success') if isinstance(previous, dict) else None
    except (OSError, ValueError):
        last_success = None
    now = datetime.now(timezone.utc).isoformat()
    status = {'last_attempt':now, 'outcome':outcome,
              'last_success':now if outcome == 'completed' else last_success, 'counts':report}
    temporary = path.with_suffix('.tmp')
    temporary.touch(mode=0o600, exist_ok=True)
    temporary.write_text(json.dumps(status, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def run_retention(apply):
    from .identity import IdentityStore
    workflow_db = DATA_ROOT/'workflow/workflow.sqlite3'
    active = False
    if workflow_db.exists():
        with sqlite3.connect(workflow_db) as db:
            active = bool(db.execute('SELECT 1 FROM workflow_runs WHERE expires>? LIMIT 1',(time.time(),)).fetchone())
    report = purge_maintenance(DATA_ROOT/'maintenance-demo.sqlite3',apply=apply,active_workflows=active)
    if apply:
        with IdentityStore(DATA_ROOT/'identity.sqlite3') as identities:
            report['expired_privacy_cases'] = identities.purge()
        from .workflow import ControlledWorkflow
        before = 0
        if workflow_db.exists():
            with sqlite3.connect(workflow_db) as db:
                before = db.execute('SELECT count(*) FROM workflow_runs').fetchone()[0]
        with ControlledWorkflow(DATA_ROOT,DATA_ROOT/'workflow') as workflow:
            report['expired_workflows'] = before-workflow.db.execute('SELECT count(*) FROM workflow_runs').fetchone()[0]
    return report


if __name__=='__main__':
    main()
