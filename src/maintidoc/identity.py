"""Persistent accounts, hashed invitations and revocable server-side sessions."""
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
import secrets
import sqlite3
from threading import BoundedSemaphore
import time
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from email_validator import validate_email

from .workflow_contracts import Principal

PASSWORDS = PasswordHasher()
NOTICE_VERSION = 'phase5-demo-v1'
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
PASSWORD_WORK = BoundedSemaphore(2)


class IdentityError(ValueError):
    """Safe error suitable for display without exposing credentials."""


def token_hash(token):
    return sha256(token.encode()).hexdigest()


def valid_token(token):
    return isinstance(token, str) and len(token) == 43 and TOKEN.fullmatch(token) is not None


@contextmanager
def password_work():
    if not PASSWORD_WORK.acquire(blocking=False):
        raise IdentityError('Service de connexion occupé. Réessayez dans quelques instants.')
    try:
        yield
    finally:
        PASSWORD_WORK.release()


@lru_cache(maxsize=1)
def _dummy_digest():
    return PASSWORDS.hash(secrets.token_urlsafe(24))


def email_address(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 254:
        raise IdentityError('Adresse e-mail invalide.')
    return validate_email(value, check_deliverability=False).normalized.casefold()


class IdentityStore:
    def __init__(self, path, *, clock=time.time, read_only=False):
        self.clock = clock
        path = Path(path)
        if read_only:
            try:
                self.db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=5)
            except sqlite3.Error:
                raise IdentityError('Connexion requise ou session expirée.') from None
            self.db.row_factory = sqlite3.Row
            return
        from .retention import load_policy
        self.policy = load_policy()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(path, isolation_level=None, timeout=5)
        path.chmod(0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS users(
                id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
                password_hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER NOT NULL,
                verified_at REAL NOT NULL, notice_version TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
                hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users,
                expires REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS invitations(
                hash TEXT PRIMARY KEY, email TEXT NOT NULL, name TEXT NOT NULL,
                role TEXT NOT NULL, invited_by TEXT NOT NULL REFERENCES users,
                expires REAL NOT NULL, invalidated REAL);
            CREATE TABLE IF NOT EXISTS identity_events(
                id INTEGER PRIMARY KEY, actor TEXT, event TEXT NOT NULL, at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS login_attempts(
                email_hash TEXT NOT NULL, at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS user_groups(
                user_id TEXT REFERENCES users, group_name TEXT,
                PRIMARY KEY(user_id,group_name));
            CREATE TABLE IF NOT EXISTS invitation_groups(
                hash TEXT REFERENCES invitations ON DELETE CASCADE, group_name TEXT,
                PRIMARY KEY(hash,group_name));
            CREATE TABLE IF NOT EXISTS resets(
                hash TEXT PRIMARY KEY,user_id TEXT REFERENCES users,
                expires REAL NOT NULL,invalidated REAL);
            CREATE TABLE IF NOT EXISTS telegram_poll_cursor(
                bot_hash TEXT PRIMARY KEY, next_update INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS telegram_codes(
                hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users,
                session_hash TEXT NOT NULL REFERENCES sessions(hash) ON DELETE CASCADE,
                expires REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS telegram_links(
                chat_id INTEGER PRIMARY KEY, user_id TEXT UNIQUE NOT NULL REFERENCES users,
                nonce TEXT NOT NULL, session_hash TEXT NOT NULL REFERENCES sessions(hash) ON DELETE CASCADE,
                equipment TEXT, run_id TEXT);
            CREATE TABLE IF NOT EXISTS work_leases(
                user_id TEXT PRIMARY KEY,run_id TEXT NOT NULL,expires REAL NOT NULL);
        """)
        # Backfill accounts made by the first local identity schema.
        self.db.execute("INSERT OR IGNORE INTO user_groups SELECT id, CASE WHEN role='admin' THEN 'san-read-only' ELSE 'san-demo' END FROM users WHERE id NOT IN (SELECT user_id FROM user_groups)")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def event(self, actor, action):
        self.db.execute('INSERT INTO identity_events(actor,event,at) VALUES(?,?,?)',
                        (actor, action, self.clock()))

    @staticmethod
    def password_hash(password):
        if not isinstance(password, str) or not 12 <= len(password) <= 128:
            raise IdentityError('Le mot de passe doit contenir entre 12 et 128 caractères.')
        with password_work():
            return PASSWORDS.hash(password)

    def bootstrap(self, email, name, password):
        """Local operator command creates only the initial administrator."""
        digest = self.password_hash(password)
        with self.transaction():
            if self.db.execute('SELECT 1 FROM users LIMIT 1').fetchone():
                raise IdentityError('Le compte initial existe déjà.')
            return self._create(email, name, digest, 'admin', NOTICE_VERSION)

    def _create(self, email, name, digest, role, notice, groups=None):
        user_id = 'user:' + str(uuid4())
        self.db.execute('INSERT INTO users VALUES(?,?,?,?,?,1,?,?)',
                        (user_id, email_address(email), name.strip()[:100], digest, role, self.clock(), notice))
        self.event(user_id, 'account_created')
        for group in groups or (['san-read-only'] if role == 'admin' else ['san-demo']):
            self.db.execute('INSERT INTO user_groups VALUES(?,?)', (user_id, group))
        return user_id

    def user(self, session):
        if not valid_token(session):
            raise IdentityError('Connexion requise ou session expirée.')
        try:
            row = self.db.execute("""SELECT u.id,u.email,u.name,u.role
                                  FROM users u JOIN sessions s ON s.user_id=u.id
                                  WHERE s.hash=? AND s.expires>? AND u.active=1""",
                                  (token_hash(session), self.clock())).fetchone()
        except sqlite3.Error:
            raise IdentityError('Connexion requise ou session expirée.') from None
        if not row:
            raise IdentityError('Connexion requise ou session expirée.')
        return {k: row[k] for k in ('id', 'email', 'name', 'role')}

    def session_remaining(self, session):
        """Browser persistence uses the existing absolute server expiry, without renewal."""
        self.user(session)
        expiry = self.db.execute('SELECT expires FROM sessions WHERE hash=?',(token_hash(session),)).fetchone()
        if not expiry:
            raise IdentityError('Session expirée.')
        return max(0,int(expiry[0]-self.clock()))

    def administrator(self, session):
        user = self.user(session)
        if user['role'] != 'admin':
            raise IdentityError('Droit administrateur requis.')
        return user

    def login(self, email, password):
        if not isinstance(password, str) or not 12 <= len(password) <= 128:
            raise IdentityError('Identifiants invalides.')
        try:
            normalized = email_address(email)
        except ValueError:
            raise IdentityError('Identifiants invalides.') from None
        with password_work():
            return self._login(normalized, password)

    def _login(self, normalized, password):
        fingerprint = token_hash(normalized)
        with self.transaction():
            attempts = self.db.execute('SELECT count(*) FROM login_attempts WHERE email_hash=? AND at>?',
                                       (fingerprint, self.clock() - 900)).fetchone()[0]
            if attempts >= 5:
                raise IdentityError('Trop de tentatives. Réessayez dans quinze minutes.')
            self.db.execute('INSERT INTO login_attempts VALUES(?,?)', (fingerprint, self.clock()))
            row = self.db.execute('SELECT * FROM users WHERE email=? AND active=1', (normalized,)).fetchone()
        try:
            dummy = _dummy_digest()
            PASSWORDS.verify(row['password_hash'] if row else dummy, password)
        except (InvalidHashError, VerificationError):
            raise IdentityError('Identifiants invalides.') from None
        if not row:
            raise IdentityError('Identifiants invalides.')
        with self.transaction():
            # A reset or deactivation may commit while verification is in flight.
            if not self.db.execute('SELECT 1 FROM users WHERE id=? AND active=1 AND password_hash=?',
                                   (row['id'], row['password_hash'])).fetchone():
                raise IdentityError('Identifiants invalides.')
            session = secrets.token_urlsafe(32)
            self.db.execute('INSERT INTO sessions VALUES(?,?,?)',
                            (token_hash(session), row['id'], self.clock() + 3600))
            self.db.execute('DELETE FROM login_attempts WHERE email_hash=?', (fingerprint,))
            self.event(row['id'], 'login')
        return session

    def logout(self, session):
        self.db.execute('DELETE FROM sessions WHERE hash=?', (token_hash(session),))

    def acquire_work(self, session, run_id):
        """Bound simultaneous jobs and hourly work per authenticated person."""
        with self.transaction():
            user = self.user(session)
            now = self.clock()
            self.db.execute('DELETE FROM work_leases WHERE expires<=?',(now,))
            if self.db.execute('SELECT 1 FROM work_leases WHERE user_id=?',(user['id'],)).fetchone():
                raise IdentityError('Une demande est déjà en cours pour votre compte.')
            count = self.db.execute("SELECT count(*) FROM identity_events WHERE actor=? AND event='work_started' AND at>?",(user['id'],now-3600)).fetchone()[0]
            if count >= 20:
                raise IdentityError('Limite horaire de traitement atteinte.')
            self.db.execute('INSERT INTO work_leases VALUES(?,?,?)',(user['id'],run_id,now+610))
            self.event(user['id'],'work_started')

    def release_work(self, user_id, run_id):
        self.db.execute('DELETE FROM work_leases WHERE user_id=? AND run_id=?',(user_id,run_id))

    def invite(self, session, email, name, role='user', groups=None):
        if role not in {'user', 'technician', 'supervisor', 'admin'}:
            raise IdentityError('Rôle invalide.')
        normalized = email_address(email)
        groups = self.validate_groups(role, groups)
        with self.transaction():
            administrator = self.administrator(session)
            if self.db.execute('SELECT 1 FROM users WHERE email=?', (normalized,)).fetchone():
                raise IdentityError('Ce compte existe déjà.')
            recent = self.db.execute("SELECT count(*) FROM identity_events WHERE actor=? AND event='invited' AND at>?",
                                     (administrator['id'], self.clock() - 3600)).fetchone()[0]
            if recent >= 20:
                raise IdentityError('Limite horaire des invitations atteinte.')
            self.db.execute('UPDATE invitations SET invalidated=? WHERE email=? AND invalidated IS NULL',
                            (self.clock(), normalized))
            token = secrets.token_urlsafe(32)
            self.db.execute('INSERT INTO invitations VALUES(?,?,?,?,?,?,NULL)',
                            (token_hash(token), normalized, name.strip()[:100], role,
                             administrator['id'], self.clock() + self.policy.invitation_valid_hours*3600))
            self.db.executemany('INSERT INTO invitation_groups VALUES(?,?)',
                                [(token_hash(token), group) for group in groups])
            self.event(administrator['id'], 'invited')
        return token

    def activate(self, token, password, notice_version):
        if notice_version != NOTICE_VERSION:
            raise IdentityError('Consultez la notice avant d’activer votre compte.')
        query = 'SELECT * FROM invitations WHERE hash=? AND expires>? AND invalidated IS NULL'
        if not valid_token(token) or not self.db.execute(query, (token_hash(token), self.clock())).fetchone():
            raise IdentityError('Invitation expirée ou déjà utilisée.')
        digest = self.password_hash(password)
        with self.transaction():
            invitation = self.db.execute(query, (token_hash(token), self.clock())).fetchone()
            if not invitation:
                raise IdentityError('Invitation expirée ou déjà utilisée.')
            groups = [row[0] for row in self.db.execute('SELECT group_name FROM invitation_groups WHERE hash=?', (token_hash(token),))]
            user_id = self._create(invitation['email'], invitation['name'], digest, invitation['role'], notice_version, groups)
            self.db.execute('UPDATE invitations SET invalidated=? WHERE hash=?', (self.clock(), token_hash(token)))
        return user_id

    def disable(self, session, user_id):
        with self.transaction():
            administrator = self.administrator(session)
            self._manageable_account(administrator, user_id)
            self.db.execute('UPDATE users SET active=0 WHERE id=?', (user_id,))
            self.db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            self.event(administrator['id'], 'account_disabled')

    def _manageable_account(self, administrator, user_id, *, allow_erased=False):
        """The user-management workflow cannot disable or demote an administrator."""
        target = self.db.execute('SELECT id,role,active,password_hash FROM users WHERE id=?',(user_id,)).fetchone()
        if target is None:
            raise IdentityError('Compte inconnu.')
        if administrator['id']==user_id or target['role']=='admin':
            raise IdentityError('Les comptes administrateurs sont protégés dans la gestion des utilisateurs.')
        if not allow_erased and not target['password_hash']:
            raise IdentityError('Ce compte a fait l’objet d’un effacement local.')
        return target

    def managed_users(self, session):
        self.administrator(session)
        return [dict(row) for row in self.db.execute(
            "SELECT id,name,email,role,active FROM users WHERE role!='admin' AND password_hash<>'' ORDER BY name,email")]

    def enable(self, session, user_id):
        with self.transaction():
            actor = self.administrator(session)
            self._manageable_account(actor,user_id)
            self.db.execute('UPDATE users SET active=1 WHERE id=?',(user_id,))
            self.event(actor['id'],'account_enabled')

    def principal(self, session):
        user = self.user(session)
        groups = [r[0] for r in self.db.execute('SELECT group_name FROM user_groups WHERE user_id=? ORDER BY group_name', (user['id'],))]
        return Principal(subject=user['id'], session_id=session, groups=groups)

    @staticmethod
    def validate_groups(role, groups):
        groups = sorted(set(groups or (['san-read-only'] if role == 'admin' else ['san-demo'])))
        if not groups or not set(groups) <= {'san-demo', 'san-other', 'san-read-only'}:
            raise IdentityError('Périmètre inconnu.')
        if role == 'admin' and groups != ['san-read-only']:
            raise IdentityError('Le rôle administrateur ne confère pas de droit de maintenance.')
        return groups

    def change_access(self, session, user_id, role, groups=None):
        """Trusted administration changes revoke every old session immediately."""
        if role not in {'user', 'technician', 'supervisor', 'admin'}:
            raise IdentityError('Rôle invalide.')
        with self.transaction():
            actor = self.administrator(session)
            self._manageable_account(actor,user_id)
            if groups is None and role!='admin':
                groups = [row[0] for row in self.db.execute('SELECT group_name FROM user_groups WHERE user_id=?',(user_id,))]
            groups = self.validate_groups(role, groups)
            self.db.execute('UPDATE users SET role=? WHERE id=?', (role, user_id))
            self.db.execute('DELETE FROM user_groups WHERE user_id=?', (user_id,))
            self.db.executemany('INSERT INTO user_groups VALUES(?,?)', [(user_id,g) for g in groups])
            self.db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            self.event(actor['id'], 'access_changed')

    def cancel_invitation(self, session, email):
        with self.transaction():
            actor = self.administrator(session)
            self.db.execute('UPDATE invitations SET invalidated=? WHERE email=? AND invalidated IS NULL',
                            (self.clock(), email_address(email)))
            self.event(actor['id'], 'invitation_cancelled')

    def revoke_invitation_token(self, session, token):
        """Revoke only the failed send, preserving a concurrently replaced link."""
        with self.transaction():
            actor = self.administrator(session)
            self.db.execute('UPDATE invitations SET invalidated=? WHERE hash=? AND invited_by=? AND invalidated IS NULL',
                            (self.clock(),token_hash(token),actor['id']))
            self.event(actor['id'],'invitation_send_failed')

    def request_reset(self, email):
        """Only the mail adapter receives this bearer token; UI always stays generic."""
        normalized = email_address(email)
        with self.transaction():
            row = self.db.execute('SELECT id FROM users WHERE email=? AND active=1', (normalized,)).fetchone()
            if not row:
                return None
            recent = self.db.execute("SELECT count(*) FROM identity_events WHERE actor=? AND event='reset_requested' AND at>?",
                                     (row['id'], self.clock()-3600)).fetchone()[0]
            if recent >= 3:
                return None
            self.db.execute('UPDATE resets SET invalidated=? WHERE user_id=? AND invalidated IS NULL', (self.clock(),row['id']))
            token = secrets.token_urlsafe(32)
            self.db.execute('INSERT INTO resets VALUES(?,?,?,NULL)', (token_hash(token),row['id'],self.clock()+1800))
            self.event(row['id'], 'reset_requested')
            return token

    def reset_password(self, token, password):
        query = """SELECT r.user_id FROM resets r JOIN users u ON u.id=r.user_id
                   WHERE r.hash=? AND r.expires>? AND r.invalidated IS NULL AND u.active=1"""
        if not valid_token(token) or not self.db.execute(query, (token_hash(token), self.clock())).fetchone():
            raise IdentityError('Lien de réinitialisation invalide ou expiré.')
        digest = self.password_hash(password)
        with self.transaction():
            row = self.db.execute(query, (token_hash(token),self.clock())).fetchone()
            if not row:
                raise IdentityError('Lien de réinitialisation invalide ou expiré.')
            self.db.execute('UPDATE users SET password_hash=? WHERE id=? AND active=1', (digest,row['user_id']))
            self.db.execute('DELETE FROM sessions WHERE user_id=?', (row['user_id'],))
            self.db.execute('UPDATE resets SET invalidated=? WHERE user_id=?', (self.clock(),row['user_id']))
            self.event(row['user_id'], 'password_reset')

    def purge(self):
        with self.transaction():
            self.db.execute('DELETE FROM invitations WHERE COALESCE(invalidated,expires)<?', (self.clock() - self.policy.invitation_cleanup_hours*3600,))
            self.db.execute('DELETE FROM telegram_codes WHERE expires<=?', (self.clock(),))
            self.db.execute('DELETE FROM sessions WHERE expires<=?', (self.clock(),))
            self.db.execute('DELETE FROM resets WHERE COALESCE(invalidated,expires)<?', (self.clock()-172800,))
            self.db.execute('DELETE FROM login_attempts WHERE at<?', (self.clock() - 900,))
            self.db.execute('DELETE FROM identity_events WHERE at<?', (self.clock() - self.policy.audit_event_days*86400,))
            days = self.policy.closed_privacy_case_days
            if days and self.db.execute("SELECT 1 FROM sqlite_master WHERE name='privacy_case_events'").fetchone():
                return self.db.execute("""DELETE FROM privacy_cases WHERE status IN ('completed','refused')
                    AND id IN (SELECT case_id FROM privacy_case_events WHERE action='closure' AND at<?)""",
                    (self.clock() - days * 86400,)).rowcount
        return 0

    def export_account(self, session):
        user = self.user(session)
        output = {'account': user, 'events': [dict(r) for r in self.db.execute(
            'SELECT event,at FROM identity_events WHERE actor=? ORDER BY at', (user['id'],))]}
        link = self.db.execute('''SELECT t.chat_id,s.expires FROM telegram_links t
            JOIN sessions s ON s.hash=t.session_hash WHERE t.user_id=? AND s.expires>?''',
            (user['id'], self.clock())).fetchone()
        if link:
            output['telegram_link'] = dict(link)
        return output


def main():
    import argparse
    import getpass
    from .config import DATA_ROOT
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['bootstrap', 'purge'])
    parser.add_argument('--email')
    args = parser.parse_args()
    with IdentityStore(DATA_ROOT / 'identity.sqlite3') as store:
        if args.command == 'bootstrap':
            if not args.email:
                parser.error('--email requis')
            store.bootstrap(args.email, input('Nom administrateur : '), getpass.getpass('Mot de passe : '))
            print('Compte administrateur créé.')
        else:
            store.purge()
            print('Nettoyage des identités terminé.')


if __name__ == '__main__':
    main()
