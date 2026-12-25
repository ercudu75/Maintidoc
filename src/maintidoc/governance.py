"""Protected privacy requests and incident register for the local demonstration.

External erasure, backup restoration and legal notification decisions require
an accountable operator; submitting a request never marks those tasks complete.
"""
from calendar import monthrange
from datetime import datetime, timezone
import json
from uuid import uuid4

from .compliance import CASABLANCA, deployment_policy, earliest_due, frameworks_for, rights_schedule
from .identity import IdentityError

RIGHTS = ('access', 'rectification', 'erasure', 'restriction', 'objection', 'portability')
TERMINAL = ('completed', 'refused')
ERASURE_ACTIONS = ('identity', 'workflow', 'maintenance', 'catalog', 'backups', 'providers')
REQUIRED_ACTIONS = {
    'access': ('delivery',), 'portability': ('delivery',),
    'rectification': ('correction', 'recipients'),
    'restriction': ('restriction', 'recipients'), 'objection': ('decision',),
    'erasure': ERASURE_ACTIONS,
}


class Governance:
    def __init__(self, identities, *, frameworks=None):
        self.identities = identities
        self.db = identities.db
        self.frameworks = frameworks_for(deployment_policy()) if frameworks is None else frameworks
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS privacy_cases(
                id TEXT PRIMARY KEY, user_id TEXT NOT NULL, right_name TEXT NOT NULL,
                received REAL NOT NULL, target REAL NOT NULL, deadline TEXT NOT NULL,
                status TEXT NOT NULL, response TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS privacy_schedules(
                case_id TEXT PRIMARY KEY REFERENCES privacy_cases ON DELETE CASCADE,
                constraints_json TEXT NOT NULL, target REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS privacy_case_events(
                id INTEGER PRIMARY KEY, case_id TEXT NOT NULL REFERENCES privacy_cases ON DELETE CASCADE,
                actor TEXT NOT NULL, at REAL NOT NULL, action TEXT NOT NULL,
                outcome TEXT NOT NULL, evidence TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS privacy_blocks(user_id TEXT PRIMARY KEY, reason TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS provider_blocks(provider TEXT PRIMARY KEY,incident_id TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS security_incidents(
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, aware_at REAL NOT NULL,
                decision_due REAL NOT NULL, risk TEXT NOT NULL, decision TEXT NOT NULL,
                high_risk INTEGER NOT NULL DEFAULT 0);
        ''')

    def request(self, session, right):
        if right not in RIGHTS:
            raise IdentityError('Droit inconnu.')
        now = self.identities.clock()
        with self.identities.transaction():
            user = self.identities.user(session)
            existing = self.db.execute("SELECT id FROM privacy_cases WHERE user_id=? AND right_name=? AND status NOT IN ('completed','refused')",
                                       (user['id'],right)).fetchone()
            if existing:
                return existing['id']
            if self.db.execute("SELECT count(*) FROM privacy_cases WHERE user_id=? AND status NOT IN ('completed','refused')",(user['id'],)).fetchone()[0] >= len(RIGHTS):
                raise IdentityError('Consultez les demandes déjà en attente.')
            case = str(uuid4())
            constraints, target = rights_schedule(now, right, self.frameworks)
            self.db.execute('INSERT INTO privacy_cases VALUES(?,?,?,?,?,?,?,?)',
                            (case,user['id'],right,now,target,earliest_due(constraints),'pending',''))
            self._save_schedule(case, constraints, target)
            self.identities.event(user['id'],'privacy_requested')
        return case

    def cases(self, session):
        user = self.identities.user(session)
        output = []
        for row in self.db.execute('SELECT * FROM privacy_cases WHERE (? OR user_id=?) ORDER BY received',
                                   (user['role']=='admin',user['id'])):
            constraints, target = self._schedule(row)
            output.append(dict(row) | {
                'constraints': constraints, 'target': target,
                'deadline': earliest_due(constraints),
                'internal_target_overdue': row['status'] not in TERMINAL and target < self.identities.clock(),
                'required_actions': REQUIRED_ACTIONS[row['right_name']],
            })
        return output

    def _schedule(self, row):
        schedule = self.db.execute('SELECT * FROM privacy_schedules WHERE case_id=?',(row['id'],)).fetchone()
        if schedule:
            return json.loads(schedule['constraints_json']), schedule['target']
        # Historical columns are retained. Apply the current policy to the original receipt.
        return rights_schedule(row['received'], row['right_name'], self.frameworks)

    def _save_schedule(self, case_id, constraints, target):
        self.db.execute('INSERT OR REPLACE INTO privacy_schedules VALUES(?,?,?)',
                        (case_id, json.dumps(constraints), target))

    def _open_case(self, case_id):
        row = self.db.execute('SELECT * FROM privacy_cases WHERE id=?',(case_id,)).fetchone()
        if not row or row['status'] in TERMINAL:
            raise IdentityError('Demande introuvable ou déjà clôturée.')
        return row

    def _case_event(self, actor, case_id, action, outcome, evidence):
        if not 1 <= len(evidence.strip()) <= 2000:
            raise IdentityError('Indiquez une justification ou une référence entre 1 et 2 000 caractères.')
        self.db.execute(
            'INSERT INTO privacy_case_events(case_id,actor,at,action,outcome,evidence) VALUES(?,?,?,?,?,?)',
            (case_id, actor['id'], self.identities.clock(), action, outcome, evidence.strip()),
        )

    def _action_results(self, case_id):
        return {row['action']: row['outcome'] for row in self.db.execute(
            'SELECT action,outcome FROM privacy_case_events WHERE case_id=? ORDER BY id', (case_id,))}

    def history(self, session, case_id):
        self.identities.administrator(session)
        return [dict(row) for row in self.db.execute(
            'SELECT at,action,outcome,evidence FROM privacy_case_events WHERE case_id=? ORDER BY id', (case_id,))]

    def qualify(self, session, case_id, evidence, *, ma_article8=False):
        """Review applicability against the configured decision without changing receipt."""
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            row = self._open_case(case_id)
            previous, previous_target = self._schedule(row)
            reviewed, target = rights_schedule(row['received'], row['right_name'], self.frameworks)
            # Retain previously recorded obligations and calculated dates.
            constraints = {**reviewed, **previous}
            if ma_article8:
                if ('ma' not in constraints or row['right_name'] not in ('erasure', 'restriction')):
                    raise IdentityError('Cette qualification ne correspond pas à la demande.')
                if constraints['ma']['rule'] != 'clear_days':
                    constraints['ma'] = {'rule':'clear_days', 'days':10, 'due':None}
            self._case_event(actor, case_id, 'applicability', 'reviewed', evidence)
            self._save_schedule(case_id, constraints, min(target, previous_target))

    def record_due(self, session, case_id, framework, due, evidence):
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            row = self._open_case(case_id)
            constraints, target = self._schedule(row)
            rule = constraints.get(framework, {})
            if (framework != 'ma' or rule.get('rule') not in {'clear_days', 'without_delay'}
                    or rule.get('due') or due.utcoffset() is None or due.timestamp() < row['received']):
                raise IdentityError('Échéance initiale invalide ou déjà renseignée.')
            self._case_event(actor, case_id, 'due', 'reviewed', evidence)
            rule['due'] = due.astimezone(timezone.utc).isoformat()
            self._save_schedule(case_id, constraints, target)

    def record_report(self, session, case_id, evidence):
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            self._open_case(case_id)
            self._case_event(actor, case_id, 'postponement', 'recorded', evidence)

    def extend_eu(self, session, case_id, evidence):
        """Record an EU extension after the handler has notified the person."""
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            row = self._open_case(case_id)
            constraints, target = self._schedule(row)
            eu = constraints.get('eu')
            now = self.identities.clock()
            if (not eu or eu.get('original_due') or
                    datetime.fromisoformat(eu['due']).timestamp() < now):
                raise IdentityError('La prolongation RGPD ne peut pas être enregistrée pour cette demande.')
            received = datetime.fromtimestamp(row['received'], CASABLANCA)
            year, month = divmod(received.year * 12 + received.month - 1 + 3, 12)
            month += 1
            latest = received.replace(year=year, month=month, day=min(received.day, monthrange(year,month)[1]))
            self._case_event(actor, case_id, 'eu_extension', 'notified', evidence)
            eu['original_due'] = eu['due']
            eu['due'] = latest.astimezone(timezone.utc).isoformat()
            self._save_schedule(case_id, constraints, target)

    def record_action(self, session, case_id, action, outcome, evidence):
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            row = self._open_case(case_id)
            if action not in REQUIRED_ACTIONS[row['right_name']] or outcome not in {
                    'pending','done','not_applicable','retained'}:
                raise IdentityError('Action ou résultat invalide.')
            self._case_event(actor, case_id, action, outcome, evidence)
            self.db.execute("UPDATE privacy_cases SET status='partial' WHERE id=?", (case_id,))

    def close_case(self, session, case_id, outcome, response):
        if outcome not in TERMINAL:
            raise IdentityError('État de clôture invalide.')
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            row = self._open_case(case_id)
            results = self._action_results(case_id)
            if outcome == 'completed' and any(
                    results.get(action) not in {'done','not_applicable','retained'}
                    for action in REQUIRED_ACTIONS[row['right_name']]):
                raise IdentityError('Certaines actions requises attendent encore un résultat.')
            self._case_event(actor, case_id, 'closure', outcome, response)
            self.db.execute('UPDATE privacy_cases SET status=?,response=? WHERE id=?',
                            (outcome,response.strip(),case_id))

    def erase_local(self, session, case_id, journal, data_root):
        """Erase scoped credentials/checkpoints after a separate admin confirmation."""
        from .privacy_recovery import erase_workflows, record_erasure, redact_identity
        from pathlib import Path
        identity_file = self.db.execute('PRAGMA database_list').fetchone()['file']
        if Path(journal).resolve() == Path(identity_file).resolve():
            raise IdentityError('Le journal de reprise doit être indépendant de la base des comptes.')
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            row = self._open_case(case_id)
            if row['right_name'] != 'erasure':
                raise IdentityError('Sélectionnez une demande d’effacement.')
            subject = row['user_id']
            self.identities._manageable_account(actor, subject, allow_erased=True)
            record_erasure(journal, subject, self.identities.clock())
            redact_identity(self.identities, subject)
            self._case_event(actor, case_id, 'identity', 'done',
                             'Identifiants et accès locaux supprimés. Référence relationnelle conservée.')
            self._case_event(actor, case_id, 'workflow', 'pending', 'Nettoyage des parcours à vérifier.')
            self.db.execute("UPDATE privacy_cases SET status='partial' WHERE id=?", (case_id,))
        removed, busy = erase_workflows(data_root, subject)
        self.record_action(session, case_id, 'workflow', 'pending' if busy else 'done',
                           f'Parcours retirés : {removed}. Parcours encore actifs : {busy}.')
        return removed, busy

    def respond(self, session, case_id, response, *, restrict=False, journal=None):
        """Record an accountable assessment; broad erasure never auto-completes."""
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            row = self._open_case(case_id)
            if not 1 <= len(response.strip()) <= 2000:
                raise IdentityError('Ajoutez une réponse entre 1 et 2 000 caractères avant d’enregistrer l’évaluation.')
            if restrict:
                target = self.db.execute('SELECT role FROM users WHERE id=?',(row['user_id'],)).fetchone()
                if target is None or target['role']=='admin':
                    raise IdentityError('La suspension d’un compte administrateur est protégée dans ce parcours.')
                from .privacy_recovery import restrict_identity, record_restriction
                if journal:
                    record_restriction(journal, row['user_id'], row['right_name'])
                restrict_identity(self.identities, row['user_id'], row['right_name'])
            self._case_event(actor, case_id, 'assessment', 'recorded', response)
            self.db.execute("UPDATE privacy_cases SET status=CASE WHEN status='partial' THEN status ELSE 'assessed' END,response=? WHERE id=?",
                            (response.strip(),case_id))
            self.identities.event(actor['id'],'privacy_assessed')

    def rectify_name(self, session, name):
        if not 1 <= len(name.strip()) <= 100:
            raise IdentityError('Nom invalide.')
        with self.identities.transaction():
            user = self.identities.user(session)
            self.db.execute('UPDATE users SET name=? WHERE id=?',(name.strip(),user['id']))
            self.identities.event(user['id'],'profile_rectified')

    def export(self, session, maintenance):
        """Own data only; internal notes and other actors' identities are omitted."""
        user = self.identities.user(session)
        output = self.identities.export_account(session)
        output['rights_requests'] = [r for r in self.cases(session) if r['user_id']==user['id']]
        rows = maintenance.db.execute("""SELECT r.* FROM records r LEFT JOIN ticket_security s ON s.ticket_id=r.record_id
            WHERE COALESCE(s.requester_user_id,json_extract(r.payload,'$.created_by'))=?""",(user['id'],)).fetchall()
        output['tickets'] = []
        for row in rows:
            messages = maintenance.db.execute('SELECT timestamp,text FROM ticket_messages WHERE ticket_id=? AND internal=0',(row['record_id'],)).fetchall()
            output['tickets'].append({key:row[key] for key in ('record_id','equipment_id','timestamp','title','description','status')}
                                     | {'messages':[dict(r) for r in messages]})
        output['invitations'] = [dict(r) for r in self.db.execute('SELECT email,role,expires,invalidated FROM invitations WHERE email=?',(user['email'],))]
        output['scope'] = 'Données locales structurées; relecture des textes libres et copies externes à traiter par le responsable.'
        return output

    def incident(self, session, *, risk, decision, compromised_user=None, high_risk=False, disable_cloud=False):
        with self.identities.transaction():
            actor = self.identities.administrator(session)
            if not risk.strip() or not decision.strip() or len(risk)+len(decision)>3000:
                raise IdentityError('Documentez le risque et la décision.')
            now, incident = self.identities.clock(), str(uuid4())
            self.db.execute('INSERT INTO security_incidents VALUES(?,?,?,?,?,?,?)',
                            (incident,actor['id'],now,now+72*3600,risk,decision,int(high_risk)))
            if disable_cloud:
                self.db.executemany('INSERT OR REPLACE INTO provider_blocks VALUES(?,?)',
                                    [(p,incident) for p in ('Groq','Gemini','OCR.space','EmailJS')])
            if compromised_user:
                self.db.execute('DELETE FROM sessions WHERE user_id=?',(compromised_user,))
                self.db.execute('UPDATE resets SET invalidated=? WHERE user_id=?',(now,compromised_user))
                self.db.execute('UPDATE invitations SET invalidated=? WHERE email=(SELECT email FROM users WHERE id=?)',(now,compromised_user))
            self.identities.event(actor['id'],'incident_recorded')
        return incident
