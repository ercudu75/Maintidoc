"""Replay local erasure decisions independently of the restored snapshot."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
import sqlite3

from .identity import IdentityError, IdentityStore, token_hash


@contextmanager
def _journal(path):
    path = Path(path).resolve()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS erased_accounts(subject TEXT PRIMARY KEY, requested REAL NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS restricted_accounts(subject TEXT PRIMARY KEY, reason TEXT NOT NULL)')
        yield db


def record_erasure(path, subject, now):
    """Commit the recovery marker before changing the primary database."""
    with _journal(path) as db:
        db.execute('INSERT OR IGNORE INTO erased_accounts VALUES(?,?)', (subject, now))


def record_restriction(path, subject, reason):
    with _journal(path) as db:
        db.execute('INSERT OR REPLACE INTO restricted_accounts VALUES(?,?)', (subject, reason))


def restrict_identity(identities, subject, reason):
    identities.db.execute('INSERT OR IGNORE INTO privacy_blocks VALUES(?,?)', (subject, reason))
    identities.db.execute('DELETE FROM sessions WHERE user_id=?', (subject,))


def redact_identity(identities, subject):
    """Keep the disabled relational identifier while removing account credentials."""
    db = identities.db
    row = db.execute('SELECT email,role FROM users WHERE id=?', (subject,)).fetchone()
    if row is None:
        return
    if row['role'] == 'admin':
        raise IdentityError('Préparez d’abord la continuité de l’administration.')
    db.execute('PRAGMA secure_delete=ON')
    db.execute('DELETE FROM sessions WHERE user_id=?', (subject,))
    db.execute('DELETE FROM resets WHERE user_id=?', (subject,))
    db.execute('DELETE FROM invitations WHERE email=?', (row['email'],))
    db.execute('DELETE FROM login_attempts WHERE email_hash=?', (token_hash(row['email']),))
    db.execute('DELETE FROM identity_events WHERE actor=?', (subject,))
    db.execute('INSERT OR IGNORE INTO privacy_blocks VALUES(?,?)', (subject, 'local_erasure'))
    db.execute('UPDATE privacy_blocks SET reason=? WHERE user_id=?', ('local_erasure', subject))
    placeholder = sha256(subject.encode()).hexdigest()[:32] + '@erased.invalid'
    db.execute("""UPDATE users SET email=?, name='Compte effacé', password_hash='',
                  active=0, verified_at=0, notice_version='' WHERE id=?""", (placeholder, subject))


def erase_workflows(data_root, subject):
    directory = Path(data_root) / 'workflow'
    if not (directory / 'workflow.sqlite3').is_file():
        return 0, 0
    from .workflow import ControlledWorkflow
    with ControlledWorkflow(data_root, directory) as workflow:
        return workflow.erase_subject(subject)


def replay_recovery(identity_path, journal, data_root):
    """Run offline, before serving restored data. Repeat safely after failure."""
    journal, identity_path = Path(journal).resolve(), Path(identity_path).resolve()
    if journal == identity_path or not journal.is_file() or not identity_path.is_file():
        raise ValueError('La base restaurée et le journal indépendant sont requis.')
    with closing(sqlite3.connect(journal.as_uri() + '?mode=ro', uri=True)) as db:
        subjects = [row[0] for row in db.execute('SELECT subject FROM erased_accounts ORDER BY subject')]
        restrictions = db.execute('SELECT subject,reason FROM restricted_accounts ORDER BY subject').fetchall()
    counts = {'identity': 0, 'restrictions': 0, 'workflows': 0, 'active': 0}
    with IdentityStore(identity_path) as identities:
        from .governance import Governance
        Governance(identities)
        with identities.transaction():
            for subject, reason in restrictions:
                if identities.db.execute("SELECT 1 FROM users WHERE id=? AND role<>'admin'", (subject,)).fetchone():
                    restrict_identity(identities, subject, reason)
                    counts['restrictions'] += 1
        for subject in subjects:
            with identities.transaction():
                redact_identity(identities, subject)
            removed, busy = erase_workflows(data_root, subject)
            counts['identity'] += 1
            counts['workflows'] += removed
            counts['active'] += busy
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', type=Path, required=True)
    parser.add_argument('--journal', type=Path, required=True)
    args = parser.parse_args()
    if args.journal.resolve().is_relative_to(args.data_root.resolve()):
        parser.error('Le journal de reprise doit être séparé de l’instantané restauré.')
    counts = replay_recovery(args.data_root / 'identity.sqlite3', args.journal, args.data_root)
    print('Rejeu local :', counts)
    if counts['active']:
        raise SystemExit('Des parcours restent actifs. Gardez la restauration hors service et réessayez.')


if __name__ == '__main__':
    main()
