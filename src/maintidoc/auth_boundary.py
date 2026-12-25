"""Validate the authenticated principal at local server and MCP read/write boundaries."""
import os
from hashlib import sha256
from contextlib import contextmanager
from contextvars import ContextVar

from .identity import IdentityStore, IdentityError

CURRENT_PRINCIPAL = ContextVar('maintidoc_principal', default=None)


@contextmanager
def principal_context(principal):
    authenticated_user(principal)
    token = CURRENT_PRINCIPAL.set(principal)
    try:
        yield
    finally:
        CURRENT_PRINCIPAL.reset(token)


def authorize_groups(groups):
    if not os.environ.get('MAINTIDOC_IDENTITY_DB'):
        return None
    principal = CURRENT_PRINCIPAL.get()
    if principal is None:
        raise IdentityError('Contexte utilisateur authentifié requis.')
    authenticated_user(principal)
    if sorted(groups) != sorted(principal.groups):
        raise IdentityError('Périmètre non autorisé.')
    return principal


def session_binding(principal):
    """Persist an ownership binding, never an authenticated bearer credential."""
    if principal.subject.startswith('user:'):
        return 'sha256:' + sha256(principal.session_id.encode()).hexdigest()
    return principal.session_id


def authenticated_user(principal, *, identities=None):
    path = os.environ.get('MAINTIDOC_IDENTITY_DB')
    if not path:
        if principal.subject.startswith('user:'):
            raise IdentityError('Service d’identité indisponible.')
        return None
    if identities is None:
        with IdentityStore(path,read_only=True) as store:
            return authenticated_user(principal, identities=store)
    user = identities.user(principal.session_id)
    trusted = identities.principal(principal.session_id)
    blocked_table = identities.db.execute("SELECT 1 FROM sqlite_master WHERE name='privacy_blocks'").fetchone()
    if blocked_table and identities.db.execute('SELECT 1 FROM privacy_blocks WHERE user_id=?',(user['id'],)).fetchone():
        raise IdentityError('Traitement suspendu : consultez votre demande de confidentialité.')
    if principal != trusted:
        raise IdentityError('Identité ou droits invalides.')
    return user
