"""SQLite transactions for demo equipment, approval, and ticket writes."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import os
import re
import sqlite3
import time
from uuid import uuid4

from .maintenance_contracts import (
    MAX_RECORDS, MaintenanceRecord, RecordPage, TicketClosureReceipt, TicketDraft, TicketIssue, TicketReceipt,
    TicketReview, TicketTriageResult,
)
from .photo_alarm import equipment_key
from .auth_boundary import authenticated_user, session_binding

APPROVAL_TTL = 600
ADMIN_TICKETS_PAGE_SIZE = MAX_RECORDS

SCHEMA = """
CREATE TABLE IF NOT EXISTS maintenance_seed (version INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS equipment (equipment_id TEXT PRIMARY KEY, lookup_key TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS equipment_access (
    equipment_id TEXT REFERENCES equipment, group_name TEXT, can_write INTEGER NOT NULL,
    PRIMARY KEY(equipment_id, group_name)
);
CREATE TABLE IF NOT EXISTS records (
    record_id TEXT PRIMARY KEY, equipment_id TEXT NOT NULL REFERENCES equipment,
    kind TEXT NOT NULL, timestamp TEXT NOT NULL, title TEXT NOT NULL,
    description TEXT NOT NULL, status TEXT NOT NULL, operation_key TEXT UNIQUE,
    payload TEXT
);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, subject TEXT NOT NULL, session_id TEXT NOT NULL,
    scope TEXT NOT NULL, payload TEXT NOT NULL, digest TEXT NOT NULL,
    revision INTEGER NOT NULL, expires REAL NOT NULL, status TEXT NOT NULL, rejection_reason TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_ref TEXT PRIMARY KEY, draft_id TEXT NOT NULL REFERENCES drafts,
    revision INTEGER NOT NULL, digest TEXT NOT NULL, operation_key TEXT NOT NULL UNIQUE,
    expires REAL NOT NULL, consumed INTEGER NOT NULL DEFAULT 0, UNIQUE(draft_id, revision)
);
CREATE TABLE IF NOT EXISTS audit_events (
    event_id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, event TEXT NOT NULL,
    subject TEXT NOT NULL, equipment_id TEXT, request_id TEXT, draft_id TEXT,
    revision INTEGER, ticket_id TEXT, outcome TEXT
);
CREATE TABLE IF NOT EXISTS ticket_closure_approvals (
    approval_ref TEXT PRIMARY KEY, request_id TEXT NOT NULL, record_id TEXT NOT NULL REFERENCES records,
    equipment_id TEXT NOT NULL REFERENCES equipment, subject TEXT NOT NULL, session_id TEXT NOT NULL,
    reason TEXT NOT NULL, expires REAL NOT NULL, closed_at TEXT
);
CREATE INDEX IF NOT EXISTS committed_ticket_closures
    ON ticket_closure_approvals(record_id) WHERE closed_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS maintenance_records_by_status ON records(equipment_id,kind,status);
CREATE TABLE IF NOT EXISTS ticket_security (
    ticket_id TEXT PRIMARY KEY REFERENCES records,
    requester_user_id TEXT NOT NULL, approved_by_user_id TEXT,
    executed_by TEXT NOT NULL, execution_channel TEXT NOT NULL,
    assigned_technician_id TEXT, restricted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ticket_messages (
    message_id INTEGER PRIMARY KEY, ticket_id TEXT REFERENCES records,
    author TEXT NOT NULL, timestamp TEXT NOT NULL, text TEXT NOT NULL,
    internal INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ticket_actions (
    id INTEGER PRIMARY KEY, ticket_id TEXT REFERENCES records, timestamp TEXT NOT NULL,
    action TEXT NOT NULL, approved_by_user_id TEXT NOT NULL,
    executed_by TEXT NOT NULL, execution_channel TEXT NOT NULL
);
"""

RECORD_DETAILS = '''
    SELECT r.record_id,r.equipment_id,r.kind,r.timestamp,r.title,r.description,r.payload,
           r.status,a.closed_at,a.subject AS closed_by,a.reason
    FROM records r LEFT JOIN ticket_closure_approvals a
        ON r.status='closed' AND a.record_id=r.record_id AND a.closed_at IS NOT NULL
'''

DEMO_RECORDS = [
    ('INC-104', 'SAN-LAB-2000', 'incident', '2026-09-18T09:00:00Z', 'Perte de chemin HBA1',
     'Perte temporaire sur le fabric A. Surveillance après vérification documentaire.', 'historical'),
    ('INC-117', 'SAN-LAB-2000', 'incident', '2026-10-02T11:00:00Z', 'Pré-alerte disque B03',
     'Événement fictif. Examiner l’état du groupe de protection.', 'historical'),
    ('INC-125', 'SAN-LAB-2000', 'incident', '2026-10-20T14:00:00Z', 'Capacité à 88 %',
     'Volume VOL-DB. Analyse de tendance consignée.', 'historical'),
    ('TKT-DEMO-001', 'SAN-LAB-2000', 'ticket', '2026-10-21T12:00:00Z', 'Suivi du signal AL-02',
     'Le technicien a demandé un contrôle documentaire de la pré-alerte disque.', 'open'),
]


class MaintenanceError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class MaintenanceStore:
    """The trusted adapter records review decisions. MCP tools write tickets."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self.db = sqlite3.connect(path, timeout=3, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        with self._write():
            if 'rejection_reason' not in {row['name'] for row in self.db.execute('PRAGMA table_info(drafts)')}:
                self.db.execute('ALTER TABLE drafts ADD COLUMN rejection_reason TEXT')
            inserted = self.db.execute('INSERT OR IGNORE INTO maintenance_seed VALUES (1)')
            if inserted.rowcount:
                for name, group in (('SAN-LAB-2000', 'san-demo'), ('SAN-LAB-2099', 'san-other')):
                    self.db.execute('INSERT INTO equipment VALUES (?,?)', (name, equipment_key(name)))
                    self.db.execute('INSERT INTO equipment_access VALUES (?,?,1)', (name, group))
                self.db.execute('INSERT INTO equipment_access VALUES (?,?,0)', ('SAN-LAB-2000', 'san-read-only'))
                self.db.executemany('INSERT INTO records VALUES (?,?,?,?,?,?,?,NULL,NULL)', DEMO_RECORDS)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    @contextmanager
    def _write(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _audit(self, event, principal, *, draft=None, equipment_id=None, ticket_id=None, outcome=None, request_id=None):
        self.db.execute('''INSERT INTO audit_events
            (timestamp,event,subject,equipment_id,request_id,draft_id,revision,ticket_id,outcome)
            VALUES (?,?,?,?,?,?,?,?,?)''',
            (_timestamp(), event, principal.subject, draft.equipment_id if draft else equipment_id,
             draft.request_id if draft else request_id, draft.draft_id if draft else None,
             draft.revision if draft else None, ticket_id, outcome))

    def authorize(self, principal, equipment_id, *, write=False, administrative=False):
        from .auth_boundary import authenticated_user
        from .identity import IdentityError
        try:
            user = authenticated_user(principal)
            if user and user['role']=='admin' and (not administrative or write):
                raise IdentityError('Le rôle administrateur ne donne pas accès à la maintenance.')
        except IdentityError:
            raise MaintenanceError('maintenance_access_denied') from None
        # The local stdio adapter supplies the principal outside tool arguments.
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 -]{0,63}', equipment_id):
            raise MaintenanceError('unknown_equipment')
        equipment = self.db.execute('SELECT equipment_id FROM equipment WHERE lookup_key=?',
                                    (equipment_key(equipment_id),)).fetchone()
        if equipment is None:
            raise MaintenanceError('unknown_equipment')
        equipment_id = equipment['equipment_id']
        permissions = self.db.execute('SELECT group_name,can_write FROM equipment_access WHERE equipment_id=?',
                                      (equipment_id,)).fetchall()
        if not any(row['group_name'] in principal.groups and (not write or row['can_write']) for row in permissions):
            raise MaintenanceError('maintenance_access_denied')
        return equipment_id

    def list_records(self, principal, equipment_id, kind, limit, offset, request_id, *, closed=False):
        status = 'historical' if kind == 'incident' else ('closed' if closed else 'open')
        event = 'history_read' if kind == 'incident' else ('closed_tickets_read' if closed else 'tickets_read')
        with self._write():
            equipment_id = self.authorize(principal, equipment_id)
            from .auth_boundary import authenticated_user
            user = authenticated_user(principal)
            if user and user['role'] in {'user', 'technician'} and kind != 'ticket':
                raise MaintenanceError('maintenance_access_denied')
            owner_filter = ""
            params = [equipment_id, kind, status]
            if user and user['role'] in {'user', 'technician'}:
                owner_filter = (" AND COALESCE((SELECT requester_user_id FROM ticket_security WHERE ticket_id=r.record_id),json_extract(r.payload, '$.created_by'))=?"
                                if user['role'] == 'user' else
                                " AND (SELECT assigned_technician_id FROM ticket_security WHERE ticket_id=r.record_id)=?")
                params.append(principal.subject)
            owner_filter += ' AND NOT EXISTS(SELECT 1 FROM ticket_security WHERE ticket_id=r.record_id AND restricted=1)'
            rows = self.db.execute(RECORD_DETAILS + '''
                WHERE r.equipment_id=? AND r.kind=? AND r.status=?''' + owner_filter + '''
                ORDER BY COALESCE(a.closed_at, r.timestamp) DESC, r.record_id DESC LIMIT ? OFFSET ?''',
                (*params, limit + 1, offset)).fetchall()
            self._audit(event, principal, equipment_id=equipment_id, outcome='ok', request_id=request_id)
        return RecordPage(records=[self._visible_record(row, principal) for row in rows[:limit]],
                          next_offset=offset + limit if len(rows) > limit else None)

    def list_own_tickets(self, principal, *, closed, offset=0):
        """List the signed-in requester's tickets across their allowed equipment."""
        with self._write():
            user = authenticated_user(principal)
            if not user or user['role'] != 'user':
                raise MaintenanceError('maintenance_access_denied')
            rows = self.db.execute(RECORD_DETAILS + """
                LEFT JOIN ticket_security s ON s.ticket_id=r.record_id
                WHERE r.kind='ticket' AND r.status=? AND COALESCE(s.restricted,0)=0
                  AND COALESCE(s.requester_user_id,json_extract(r.payload, '$.created_by'))=?
                  AND EXISTS (
                      SELECT 1 FROM equipment_access a WHERE a.equipment_id=r.equipment_id
                      AND a.group_name IN (SELECT value FROM json_each(?))
                  )
                ORDER BY COALESCE(a.closed_at,r.timestamp) DESC,r.record_id DESC
                LIMIT ? OFFSET ?
            """, ('closed' if closed else 'open', principal.subject,
                  json.dumps(principal.groups), MAX_RECORDS+1, offset)).fetchall()
            self._audit('own_tickets_read',principal,outcome='closed' if closed else 'open')
        return RecordPage(records=[self._visible_record(row, principal) for row in rows[:MAX_RECORDS]],
                          next_offset=offset+MAX_RECORDS if len(rows)>MAX_RECORDS else None)

    def _equipment_scopes(self, principal):
        return dict(self.db.execute("""
            SELECT equipment_id,MAX(can_write) FROM equipment_access
            WHERE group_name IN (SELECT value FROM json_each(?))
            GROUP BY equipment_id
            ORDER BY equipment_id
        """, (json.dumps(principal.groups),)))

    def ticket_equipment(self, principal):
        user = authenticated_user(principal)
        if not user or user['role'] not in {'technician','supervisor'}:
            raise MaintenanceError('maintenance_access_denied')
        return self._equipment_scopes(principal)

    def administration_equipment(self, principal):
        user = authenticated_user(principal)
        if not user or user['role'] != 'admin':
            raise MaintenanceError('maintenance_access_denied')
        return list(self._equipment_scopes(principal))

    def administration_tickets(self, principal, equipment_id, *, closed, offset=0):
        """Read scoped tickets and committed closures for the admin portal."""
        page_size = ADMIN_TICKETS_PAGE_SIZE
        with self._write():
            user = authenticated_user(principal)
            if not user or user['role'] != 'admin':
                raise MaintenanceError('maintenance_access_denied')
            equipment_id = self.authorize(principal, equipment_id, administrative=True)
            rows = self.db.execute(RECORD_DETAILS + """
                WHERE r.equipment_id=? AND r.kind='ticket' AND r.status=?
                  AND NOT EXISTS (
                      SELECT 1 FROM ticket_security s WHERE s.ticket_id=r.record_id AND s.restricted=1
                  )
                ORDER BY COALESCE(a.closed_at, r.timestamp) DESC, r.record_id DESC LIMIT ? OFFSET ?
            """, (equipment_id, 'closed' if closed else 'open', page_size + 1, offset)).fetchall()
            self._audit('admin_tickets_read', principal, equipment_id=equipment_id,
                        outcome='closed' if closed else 'open')
        return RecordPage(records=[self._visible_record(row, principal) for row in rows[:page_size]],
                          next_offset=offset + page_size if len(rows) > page_size else None)

    @staticmethod
    def _record(row):
        record = dict(row)
        payload = json.loads(record.pop('payload') or '{}')
        closure = {key: record.pop(key) for key in ('closed_at', 'closed_by', 'reason')}
        return MaintenanceRecord.model_validate({
            **record, 'closure': closure if closure['closed_at'] is not None else None,
            'related_ticket_id': payload.get('related_ticket_id'),
        })

    def _can_see(self, principal, row):
        """Ownership and assignment supplement the equipment/group permission."""
        user = authenticated_user(principal)
        security = self.db.execute('SELECT * FROM ticket_security WHERE ticket_id=?', (row['record_id'],)).fetchone()
        if security and security['restricted']:
            return False
        if not user:
            return True
        if user['role'] == 'supervisor':
            return True
        if user['role'] == 'admin':
            return False
        if user['role'] == 'technician':
            return bool(security and security['assigned_technician_id'] == principal.subject)
        owner = security['requester_user_id'] if security else json.loads(row['payload'] or '{}').get('created_by')
        return owner == principal.subject

    def _visible_record(self, row, principal):
        record = self._record(row)
        if record.related_ticket_id:
            parent = self.db.execute('SELECT * FROM records WHERE record_id=?', (record.related_ticket_id,)).fetchone()
            if parent is None or not self._can_see(principal, parent):
                record = record.model_copy(update={'related_ticket_id': None})
        return record

    def ticket_detail(self, principal, equipment_id, ticket_id):
        equipment_id = self.authorize(principal, equipment_id)
        row = self.db.execute(RECORD_DETAILS + ' WHERE r.equipment_id=? AND r.record_id=? AND r.kind=\'ticket\'', (equipment_id,ticket_id)).fetchone()
        if row is None or not self._can_see(principal, row):
            raise MaintenanceError('maintenance_access_denied')
        user = authenticated_user(principal)
        messages = self.db.execute('SELECT author,timestamp,text,internal FROM ticket_messages WHERE ticket_id=? AND (? OR internal=0) ORDER BY message_id',
                                   (ticket_id, not user or user['role'] in {'technician','supervisor'})).fetchall()
        security = self.db.execute('SELECT * FROM ticket_security WHERE ticket_id=?', (ticket_id,)).fetchone()
        timeline = [dict(r) for r in self.db.execute('SELECT timestamp,event FROM audit_events WHERE ticket_id=? ORDER BY event_id',(ticket_id,))]
        return {'ticket':self._visible_record(row,principal).model_dump(), 'actors':dict(security) if security else {'ownership':'unresolved'},
                'messages':[dict(r) for r in messages], 'timeline':timeline,
                'actions':[dict(r) for r in self.db.execute('SELECT timestamp,action,approved_by_user_id,executed_by,execution_channel FROM ticket_actions WHERE ticket_id=? ORDER BY id',(ticket_id,))]}

    def _eligible_technicians(self, equipment_id):
        from .identity import IdentityStore
        groups = [r[0] for r in self.db.execute(
            'SELECT group_name FROM equipment_access WHERE equipment_id=? AND can_write=1', (equipment_id,))]
        with IdentityStore(os.environ['MAINTIDOC_IDENTITY_DB']) as identities:
            restricted = identities.db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='privacy_blocks'").fetchone()
            restriction = (' AND NOT EXISTS(SELECT 1 FROM privacy_blocks b WHERE b.user_id=u.id)'
                           if restricted else '')
            return [dict(row) for row in identities.db.execute("""
                SELECT u.id,u.name,u.email FROM users u
                WHERE u.role='technician' AND u.active=1 AND EXISTS(
                    SELECT 1 FROM user_groups g WHERE g.user_id=u.id
                        AND g.group_name IN (SELECT value FROM json_each(?))
                )""" + restriction + ' ORDER BY u.name,u.email', (json.dumps(groups),))]

    def list_unassigned_legacy_tickets(self, principal, *, ticket_id=None):
        user = authenticated_user(principal)
        if not user or user['role'] != 'admin':
            raise MaintenanceError('maintenance_access_denied')
        return [dict(row) for row in self.db.execute("""
            SELECT r.record_id,r.equipment_id,r.title,r.status
            FROM records r LEFT JOIN ticket_security s ON s.ticket_id=r.record_id
            WHERE r.kind='ticket' AND r.status='open'
              AND COALESCE(json_extract(r.payload, '$.created_by'), 'local-demo')='local-demo'
              AND s.assigned_technician_id IS NULL AND COALESCE(s.restricted,0)=0
              AND (? IS NULL OR r.record_id=?)
              AND EXISTS(
                  SELECT 1 FROM equipment_access a WHERE a.equipment_id=r.equipment_id
                    AND a.group_name IN (SELECT value FROM json_each(?))
              )
            ORDER BY r.timestamp DESC,r.record_id
            """, (ticket_id, ticket_id, json.dumps(principal.groups)))]

    def legacy_ticket_technicians(self, principal, ticket_id):
        tickets = self.list_unassigned_legacy_tickets(principal, ticket_id=ticket_id)
        return self._eligible_technicians(tickets[0]['equipment_id']) if tickets else []

    def assign_legacy_ticket(self, principal, ticket_id, technician_id, reason):
        """Assign an old ticket for handling while preserving its original requester."""
        if not ticket_id:
            raise MaintenanceError('Sélectionnez un ticket historique.')
        if not 1 <= len(reason.strip()) <= 300:
            raise MaintenanceError('Renseignez un motif entre 1 et 300 caractères.')
        with self._write():
            tickets = self.list_unassigned_legacy_tickets(principal, ticket_id=ticket_id)
            if not tickets:
                raise MaintenanceError('Le ticket doit être ouvert, accessible et en attente d’affectation.')
            equipment_id = tickets[0]['equipment_id']
            if technician_id not in {tech['id'] for tech in self._eligible_technicians(equipment_id)}:
                raise MaintenanceError('Choisissez un technicien actif habilité pour cet équipement.')
            self.db.execute("""
                INSERT INTO ticket_security(ticket_id,requester_user_id,executed_by,execution_channel,assigned_technician_id)
                VALUES(?,'local-demo','legacy-unresolved','local-demo',?)
                ON CONFLICT(ticket_id) DO UPDATE SET assigned_technician_id=excluded.assigned_technician_id
                """, (ticket_id, technician_id))
            self._audit('legacy_technician_assigned', principal, equipment_id=equipment_id,
                        ticket_id=ticket_id, outcome=reason.strip())

    def _supervisor_assignment_equipment(self, principal, equipment_id):
        user = authenticated_user(principal)
        if not user or user['role'] != 'supervisor':
            raise MaintenanceError('maintenance_access_denied')
        return self.authorize(principal,equipment_id,write=True)

    def ticket_assignment_technicians(self, principal, equipment_id):
        equipment_id = self._supervisor_assignment_equipment(principal,equipment_id)
        return self._eligible_technicians(equipment_id)

    def assign_ticket(self, principal, equipment_id, ticket_id, technician_id):
        """Only scoped supervisors assign open tickets to eligible technicians."""
        with self._write():
            equipment_id = self._supervisor_assignment_equipment(principal,equipment_id)
            ticket = self._closure_ticket(equipment_id,ticket_id)
            if not self._can_see(principal,ticket):
                raise MaintenanceError('maintenance_access_denied')
            if ticket['status'] != 'open':
                raise MaintenanceError('Seuls les tickets ouverts peuvent être affectés.')
            if not self.db.execute('SELECT 1 FROM ticket_security WHERE ticket_id=?',(ticket_id,)).fetchone():
                raise MaintenanceError('legacy_assignment_required')
            if technician_id not in {tech['id'] for tech in self._eligible_technicians(equipment_id)}:
                raise MaintenanceError('maintenance_access_denied')
            self.db.execute('UPDATE ticket_security SET assigned_technician_id=? WHERE ticket_id=?',(technician_id,ticket_id))
            self._audit('ticket_assigned',principal,equipment_id=equipment_id,ticket_id=ticket_id)

    def migrate_owner(self, principal, equipment_id, ticket_id, requester_user_id, reason):
        """Explicit admin attribution preserves original payload and historical events."""
        user = authenticated_user(principal)
        if not user or user['role'] != 'admin' or not reason.strip():
            raise MaintenanceError('maintenance_access_denied')
        from .identity import IdentityStore
        with IdentityStore(os.environ['MAINTIDOC_IDENTITY_DB']) as identities:
            if not identities.db.execute('SELECT 1 FROM users WHERE id=? AND active=1',(requester_user_id,)).fetchone():
                raise MaintenanceError('maintenance_access_denied')
        with self._write():
            equipment_id = self.authorize(principal,equipment_id,administrative=True)
            row = self._closure_ticket(equipment_id,ticket_id)
            owner = json.loads(row['payload'] or '{}').get('created_by')
            if owner and owner != 'local-demo':
                raise MaintenanceError('maintenance_access_denied')
            self.db.execute('INSERT INTO ticket_security VALUES(?,?,NULL,?,?,NULL,0)',(ticket_id,requester_user_id,'legacy-unresolved','local-demo'))
            self._audit('legacy_owner_assigned',principal,equipment_id=equipment_id,ticket_id=ticket_id,outcome=reason.strip()[:300])

    def add_message(self, principal, equipment_id, ticket_id, text, *, internal=False):
        user = authenticated_user(principal)
        if not user or user['role'] not in {'technician','supervisor'} or not 1 <= len(text.strip()) <= 2000:
            raise MaintenanceError('maintenance_access_denied')
        with self._write():
            self.ticket_detail(principal,equipment_id,ticket_id)
            self.authorize(principal,equipment_id,write=True)
            self.db.execute('INSERT INTO ticket_messages(ticket_id,author,timestamp,text,internal) VALUES(?,?,?,?,?)',
                            (ticket_id,principal.subject,_timestamp(),text.strip(),int(internal)))

    @staticmethod
    def _ticket_issue(row):
        payload = json.loads(row['payload'] or '{}')
        if payload.get('issue'):
            return TicketIssue.model_validate(payload['issue'])
        # Older drafts put the original report before the documentary findings.
        report = row['description'].split('\n\nConstats documentaires\n\n', 1)[0]
        return TicketIssue.from_report(f"{row['title']}\n{report}")

    def _match_ticket(self, equipment_id, issue, *, possible=False, exclude=None):
        rows = self.db.execute(RECORD_DETAILS + '''
            WHERE r.equipment_id=? AND r.kind='ticket' AND r.status IN ('open','closed')
            ORDER BY (r.status='open') DESC, COALESCE(a.closed_at, r.timestamp) DESC, r.record_id DESC
        ''', (equipment_id,))
        for row in rows:
            existing = self._ticket_issue(row)
            if not possible and existing == issue:
                return row
            if (possible and existing and existing != issue and issue.overlaps(existing)
                    and row['record_id'] != exclude):
                return row
        return None

    def triage_tickets(self, principal, equipment_id, issue, request_id):
        with self._write():
            equipment_id = self.authorize(principal, equipment_id)
            match = self._match_ticket(equipment_id, issue)
            possible = self._match_ticket(equipment_id, issue, possible=True) if not match else None
            self._audit('tickets_triaged', principal, equipment_id=equipment_id, request_id=request_id,
                        ticket_id=(match or possible)['record_id'] if match or possible else None,
                        outcome=match['status'] if match else ('possible_match' if possible else 'new'))
        from .auth_boundary import authenticated_user
        user = authenticated_user(principal)
        if user and user['role'] in {'user', 'technician'}:
            for candidate in (match, possible):
                if candidate and not self._can_see(principal, candidate):
                    raise MaintenanceError('existing_ticket_restricted')
        for candidate in (match, possible):
            if candidate and self.db.execute('SELECT 1 FROM ticket_security WHERE ticket_id=? AND restricted=1', (candidate['record_id'],)).fetchone():
                raise MaintenanceError('existing_ticket_restricted')
        return TicketTriageResult(ticket=self._visible_record(match, principal) if match else None,
                                  possible_ticket=self._visible_record(possible, principal) if possible else None)

    def _check_ticket_issue(self, draft):
        if not draft.issue:
            return
        match = self._match_ticket(draft.equipment_id, draft.issue)
        if match and match['status'] == 'open':
            raise MaintenanceError('duplicate_open')
        if draft.related_ticket_id:
            related = self._closure_ticket(draft.equipment_id, draft.related_ticket_id)
            if related['status'] != 'closed' or self._ticket_issue(related) != draft.issue:
                raise MaintenanceError('recurrence_changed')
        elif match:
            raise MaintenanceError('recurrence_changed')
        if self._match_ticket(draft.equipment_id, draft.issue, possible=True,
                              exclude=draft.distinct_from_ticket_id):
            raise MaintenanceError('ticket_comparison_required')

    @staticmethod
    def _edited_report(decision):
        report = decision.description.split('\n\nConstats documentaires\n\n', 1)[0]
        return f'{decision.title}\n{report}'

    @classmethod
    def edited_issue(cls, draft, decision):
        report = cls._edited_report(decision)
        issue = TicketIssue.from_report(report)
        if issue is None and draft.issue and draft.issue.kind == 'alarm':
            issue = TicketIssue.from_report(report, observed_alarm=draft.issue.value)
            if issue and not TicketIssue.has_markers(report):
                return None
        return issue

    def audit_tool_failure(self, principal, operation, request_id, error):
        self._audit(operation, principal, request_id=request_id, outcome=error)

    @staticmethod
    def authorize_ticket_requester(principal):
        """Ticket reporting and approval belong to the authenticated requester."""
        user = authenticated_user(principal)
        if user and user['role'] != 'user':
            raise MaintenanceError('ticket_creation_forbidden')

    def save_draft(self, principal, draft, scope, expires):
        with self._write():
            self.authorize_ticket_requester(principal)
            self.authorize(principal, draft.equipment_id, write=True)
            if draft.created_by != principal.subject:
                raise MaintenanceError('maintenance_access_denied')
            self._authorize_references(principal,draft)
            self._check_ticket_issue(draft)
            inserted = self.db.execute('''INSERT OR IGNORE INTO drafts
                (draft_id,subject,session_id,scope,payload,digest,revision,expires,status) VALUES (?,?,?,?,?,?,?,?,?)''',
                (draft.draft_id, principal.subject, session_binding(principal), scope, draft.canonical(),
                 draft.digest(), draft.revision, expires, 'awaiting_approval'))
            if inserted.rowcount:
                self._audit('draft_saved', principal, draft=draft)
            else:
                existing = self._owned_draft(principal, draft.draft_id)
                if existing['digest'] != draft.digest() or existing['scope'] != scope:
                    raise MaintenanceError('draft_changed')

    def _owned_draft(self, principal, draft_id):
        row = self.db.execute('SELECT * FROM drafts WHERE draft_id=?', (draft_id,)).fetchone()
        if row is None or (row['subject'], row['session_id']) != (principal.subject, session_binding(principal)):
            raise MaintenanceError('maintenance_access_denied')
        return row

    def _authorize_references(self, principal, draft):
        if not authenticated_user(principal):
            return
        references = {reference.record_id for reference in draft.records}
        references.update(value for value in (draft.related_ticket_id,draft.distinct_from_ticket_id) if value)
        for record_id in references:
            row = self.db.execute('SELECT * FROM records WHERE record_id=?',(record_id,)).fetchone()
            if row is None:
                raise MaintenanceError('maintenance_access_denied')
            self.authorize(principal,row['equipment_id'])
            if not self._can_see(principal,row):
                raise MaintenanceError('maintenance_access_denied')

    def review(self, principal, draft_id, decision: TicketReview, scope):
        with self._write():
            self.authorize_ticket_requester(principal)
            row = self._owned_draft(principal, draft_id)
            draft = TicketDraft.model_validate_json(row['payload'])
            self.authorize(principal, draft.equipment_id, write=True)
            if row['expires'] <= time.time():
                raise MaintenanceError('approval_expired')
            if (row['scope'], row['revision'], row['digest']) != (scope, decision.revision, decision.digest):
                raise MaintenanceError('draft_changed')
            if row['status'] != 'awaiting_approval':
                raise MaintenanceError('draft_changed')
            if decision.decision == 'edit':
                revised_issue = self.edited_issue(draft, decision)
                identity_changed = (revised_issue != draft.issue if revised_issue
                                    else TicketIssue.has_markers(self._edited_report(decision)))
                if (draft.issue or revised_issue) and identity_changed:
                    raise MaintenanceError('draft_issue_changed')
                data = {**draft.model_dump(), 'revision': draft.revision + 1,
                        'title': decision.title.strip(), 'description': decision.description.strip()}
                draft = TicketDraft.model_validate(data)
                self.db.execute('UPDATE drafts SET payload=?,digest=?,revision=? WHERE draft_id=?',
                                (draft.canonical(), draft.digest(), draft.revision, draft_id))
                self._audit('draft_edited', principal, draft=draft)
                return draft
            status = 'approved' if decision.decision == 'approve' else 'rejected'
            if status == 'approved':
                self.db.execute('INSERT INTO approvals VALUES (?,?,?,?,?,?,0)',
                    (str(uuid4()), draft_id, draft.revision, draft.digest(), str(uuid4()),
                     min(row['expires'], time.time() + APPROVAL_TTL)))
            self.db.execute('UPDATE drafts SET status=?,rejection_reason=? WHERE draft_id=?',
                            (status, decision.reason, draft_id))
            self._audit(f'draft_{status}', principal, draft=draft)
            return draft

    def creation_arguments(self, principal, draft_id):
        self.authorize_ticket_requester(principal)
        row = self._owned_draft(principal, draft_id)
        draft = TicketDraft.model_validate_json(row['payload'])
        self.authorize(principal, draft.equipment_id, write=True)
        approval = self.db.execute('SELECT * FROM approvals WHERE draft_id=? AND revision=?',
                                   (draft_id, draft.revision)).fetchone()
        if approval is None or row['status'] not in {'approved', 'created'}:
            raise MaintenanceError('approval_required')
        return {'draft': draft.model_dump(), 'approval_ref': approval['approval_ref'],
                'idempotency_key': approval['operation_key']}

    def create_ticket(self, principal, draft, approval_ref, idempotency_key, *, deadline):
        with self._write():
            self.authorize_ticket_requester(principal)
            row = self._owned_draft(principal, draft.draft_id)
            self.authorize(principal, draft.equipment_id, write=True)
            self._authorize_references(principal,draft)
            grant = self.db.execute('SELECT * FROM approvals WHERE approval_ref=?', (approval_ref,)).fetchone()
            if not grant or (grant['draft_id'], grant['operation_key']) != (draft.draft_id, idempotency_key):
                raise MaintenanceError('approval_required')
            if (grant['revision'], grant['digest'], row['digest']) != (draft.revision, draft.digest(), draft.digest()):
                raise MaintenanceError('draft_changed')
            prior = self.db.execute('SELECT * FROM records WHERE operation_key=?', (idempotency_key,)).fetchone()
            if prior:
                if prior['payload'] != draft.canonical():
                    raise MaintenanceError('draft_changed')
                return self._receipt(prior)
            if row['status'] != 'approved' or grant['consumed']:
                raise MaintenanceError('approval_required')
            if min(row['expires'], grant['expires']) <= time.time():
                raise MaintenanceError('approval_expired')
            self._check_ticket_issue(draft)
            ticket_id, timestamp = f'TKT-{uuid4().hex[:12].upper()}', _timestamp()
            self.db.execute('INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?)',
                (ticket_id, draft.equipment_id, 'ticket', timestamp, draft.title, draft.description,
                 'open', idempotency_key, draft.canonical()))
            self.db.execute('INSERT INTO ticket_security VALUES(?,?,?,?,?,NULL,0)',
                            (ticket_id, principal.subject, principal.subject, 'maintidoc', 'mcp-stdio'))
            self.db.execute('INSERT INTO ticket_actions(ticket_id,timestamp,action,approved_by_user_id,executed_by,execution_channel) VALUES(?,?,?,?,?,?)',
                            (ticket_id,timestamp,'created',principal.subject,'maintidoc','mcp-stdio'))
            self.db.execute('UPDATE approvals SET consumed=1 WHERE approval_ref=?', (approval_ref,))
            self.db.execute("UPDATE drafts SET status='created' WHERE draft_id=?", (draft.draft_id,))
            self._audit('ticket_created', principal, draft=draft, ticket_id=ticket_id)
            if time.monotonic() >= deadline:
                raise MaintenanceError('mcp_timeout')
            return TicketReceipt(record_id=ticket_id, equipment_id=draft.equipment_id, timestamp=timestamp,
                                 related_ticket_id=draft.related_ticket_id)

    @staticmethod
    def _receipt(row):
        payload = json.loads(row['payload'] or '{}')
        return TicketReceipt(record_id=row['record_id'], equipment_id=row['equipment_id'], timestamp=row['timestamp'],
                             related_ticket_id=payload.get('related_ticket_id'))

    def approve_ticket_closure(self, principal, request_id, equipment_id, record_id, reason):
        """Record explicit confirmation from the trusted adapter, outside the MCP tool API."""
        from .auth_boundary import authenticated_user
        user = authenticated_user(principal)
        if user and user['role'] not in {'supervisor', 'technician'}:
            raise MaintenanceError('maintenance_access_denied')
        reason = reason.strip()
        if not 1 <= len(reason) <= 500:
            raise MaintenanceError('closure_reason_required')
        with self._write():
            equipment_id = self.authorize(principal, equipment_id, write=True)
            ticket = self._closure_ticket(equipment_id, record_id)
            if not self._can_see(principal, ticket):
                raise MaintenanceError('maintenance_access_denied')
            if ticket['status'] != 'open':
                raise MaintenanceError('ticket_already_closed')
            approval_ref = str(uuid4())
            self.db.execute('''INSERT INTO ticket_closure_approvals
                (approval_ref, request_id, record_id, equipment_id, subject, session_id, reason, expires)
                VALUES (?,?,?,?,?,?,?,?)''',
                (approval_ref, request_id, record_id, equipment_id, principal.subject,
                 session_binding(principal), reason, time.time() + APPROVAL_TTL))
        return approval_ref

    def _closure_ticket(self, equipment_id, record_id):
        ticket = self.db.execute(
            "SELECT * FROM records WHERE equipment_id=? AND record_id=? AND kind='ticket'",
            (equipment_id, record_id),
        ).fetchone()
        if ticket is None:
            raise MaintenanceError('ticket_not_found')
        return ticket

    def close_ticket(self, principal, request_id, record_id, approval_ref, *, deadline, execution_channel='mcp-stdio'):
        """Apply the approved transition once and replay the same receipt on retry."""
        with self._write():
            if execution_channel not in {'mcp-stdio','streamlit'}:
                raise MaintenanceError('maintenance_access_denied')
            grant = self.db.execute('''SELECT * FROM ticket_closure_approvals
                WHERE approval_ref=? AND request_id=? AND record_id=? AND subject=? AND session_id=?''',
                (approval_ref, request_id, record_id, principal.subject, session_binding(principal))).fetchone()
            if grant is None:
                raise MaintenanceError('closure_approval_required')
            equipment_id = self.authorize(principal, grant['equipment_id'], write=True)
            ticket = self._closure_ticket(equipment_id, record_id)
            user = authenticated_user(principal)
            if user and (user['role'] not in {'technician', 'supervisor'} or not self._can_see(principal, ticket)):
                raise MaintenanceError('maintenance_access_denied')
            if time.monotonic() >= deadline:
                raise MaintenanceError('mcp_timeout')
            closed_at = grant['closed_at']
            if closed_at is None:
                if grant['expires'] <= time.time():
                    raise MaintenanceError('approval_expired')
                if ticket['status'] != 'open':
                    raise MaintenanceError('ticket_already_closed')
                closed_at = _timestamp()
                self.db.execute("UPDATE records SET status='closed' WHERE record_id=?", (record_id,))
                self.db.execute('UPDATE ticket_closure_approvals SET closed_at=? WHERE approval_ref=?',
                                (closed_at, approval_ref))
                self.db.execute('INSERT INTO ticket_actions(ticket_id,timestamp,action,approved_by_user_id,executed_by,execution_channel) VALUES(?,?,?,?,?,?)',
                                (record_id,closed_at,'closed',principal.subject,'maintidoc',execution_channel))
                self._audit('ticket_closed', principal, equipment_id=equipment_id, ticket_id=record_id,
                            request_id=request_id, outcome='closed')
                if time.monotonic() >= deadline:
                    raise MaintenanceError('mcp_timeout')
            return TicketClosureReceipt(record_id=record_id, equipment_id=equipment_id,
                                        timestamp=ticket['timestamp'], closed_at=closed_at,
                                        closed_by=grant['subject'], reason=grant['reason'])

    def reconcile(self, principal, draft_id):
        row = self._owned_draft(principal, draft_id)
        draft = TicketDraft.model_validate_json(row['payload'])
        self.authorize(principal, draft.equipment_id, write=True)
        ticket = self.db.execute('''SELECT records.* FROM records JOIN approvals
            ON records.operation_key=approvals.operation_key
            WHERE approvals.draft_id=? AND approvals.revision=? AND approvals.digest=?''',
            (draft_id, draft.revision, draft.digest())).fetchone()
        return self._receipt(ticket) if ticket else None

    def revoke_draft(self, principal, draft_id):
        with self._write():
            row = self._owned_draft(principal, draft_id)
            if row['status'] in {'awaiting_approval', 'approved'}:
                self.db.execute("UPDATE drafts SET status='rejected' WHERE draft_id=?", (draft_id,))
                self._audit('draft_cancelled', principal, draft=TicketDraft.model_validate_json(row['payload']))
