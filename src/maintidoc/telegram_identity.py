"""Short-lived, revocable Telegram sessions attached to existing MaintiDoc accounts."""
import base64
import hashlib
import hmac
import secrets

from .identity import IdentityError, token_hash, valid_token


def issue_code(store, session):
    from .auth_boundary import authenticated_user
    with store.transaction():
        user = authenticated_user(store.principal(session), identities=store)
        code = secrets.token_urlsafe(32)
        store.db.execute('DELETE FROM telegram_codes WHERE user_id=? OR expires<=?',
                         (user['id'], store.clock()))
        store.db.execute('INSERT INTO telegram_codes VALUES(?,?,?,?)',
                         (token_hash(code), user['id'], token_hash(session), store.clock() + 300))
        return code


def _bearer(secret, nonce):
    digest = hmac.digest(secret.encode(), ('maintidoc-telegram:' + nonce).encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(digest).decode().rstrip('=')


def _unlink_user(store, user_id):
    store.db.execute('DELETE FROM sessions WHERE hash IN (SELECT session_hash FROM telegram_links WHERE user_id=?)', (user_id,))
    store.db.execute('DELETE FROM telegram_codes WHERE user_id=?', (user_id,))


def redeem_code(store, chat_id, code, secret):
    if not valid_token(code):
        raise IdentityError('Code invalide ou expiré.')
    with store.transaction():
        now = store.clock()
        row = store.db.execute('''SELECT c.user_id FROM telegram_codes c
            JOIN sessions s ON s.hash=c.session_hash AND s.user_id=c.user_id
            JOIN users u ON u.id=c.user_id WHERE c.hash=? AND c.expires>?
            AND s.expires>? AND u.active=1''', (token_hash(code), now, now)).fetchone()
        if not row:
            raise IdentityError('Code invalide ou expiré.')
        user_id = row['user_id']
        old = store.db.execute('SELECT user_id FROM telegram_links WHERE chat_id=?', (chat_id,)).fetchone()
        if old:
            _unlink_user(store, old['user_id'])
        _unlink_user(store, user_id)
        nonce = secrets.token_urlsafe(32)
        session = _bearer(secret, nonce)
        fingerprint = token_hash(session)
        store.db.execute('INSERT INTO sessions VALUES(?,?,?)', (fingerprint, user_id, now + 3600))
        store.db.execute('INSERT INTO telegram_links(chat_id,user_id,nonce,session_hash) VALUES(?,?,?,?)',
                         (chat_id, user_id, nonce, fingerprint))
        store.event(user_id, 'telegram_linked')
        return session


def linked_session(store, chat_id, secret):
    row = store.db.execute('SELECT * FROM telegram_links WHERE chat_id=?', (chat_id,)).fetchone()
    if not row:
        raise IdentityError('Associez votre compte depuis Mon compte → Telegram.')
    session = _bearer(secret, row['nonce'])
    store.user(session)
    return session, dict(row)


def unlink(store, session):
    with store.transaction():
        user = store.user(session)
        _unlink_user(store, user['id'])
        store.event(user['id'], 'telegram_unlinked')
