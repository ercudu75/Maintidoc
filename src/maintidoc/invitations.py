"""Preflight and minimal EmailJS transport for approved invitation contexts."""
import json
import os
import sqlite3
from urllib.parse import urlencode, urlparse

import httpx
from dotenv import dotenv_values

from .config import PROJECT_ROOT
from .compliance import notice_ready
from .identity import IdentityError, IdentityStore, NOTICE_VERSION, email_address


def invitation_settings():
    """Local configuration contains no API key and grants no model-cloud access."""
    try:
        settings = json.loads((PROJECT_ROOT/'config/invitation-settings.json').read_text())
        return settings if isinstance(settings,dict) else {}
    except (OSError, ValueError):
        return {}


def _configuration():
    settings = invitation_settings()
    values = {**dotenv_values(PROJECT_ROOT/'.env',interpolate=False), **os.environ}
    values.setdefault('MAINTIDOC_PUBLIC_BASE_URL',settings.get('base_url',''))
    if not values.get('MAINTIDOC_PUBLIC_BASE_URL'):
        values['MAINTIDOC_PUBLIC_BASE_URL'] = settings.get('base_url','')
    return settings,values


def _valid_url(base):
    try:
        parsed = urlparse(base)
        valid = (bool(parsed.hostname) and not parsed.username and not parsed.password
                 and not parsed.query and not parsed.fragment
                 and (parsed.scheme=='https' or (parsed.scheme=='http' and parsed.hostname in {'localhost','127.0.0.1'})))
        parsed.port  # Reject malformed port specifications before issuing a link.
        return bool(valid)
    except (TypeError,ValueError):
        return False


def _personal_demo(settings, base):
    """Explicit personal/local permission is distinct from an organizational DPA review."""
    if settings.get('mode')!='personal-demo' or settings.get('enabled') is not True:
        return False
    if not _valid_url(base) or urlparse(base).hostname not in {'localhost','127.0.0.1'}:
        return False
    if settings.get('notice_version')!=NOTICE_VERSION or not settings.get('controller_name') or not settings.get('contact_email'):
        return False
    path = os.environ.get('MAINTIDOC_IDENTITY_DB')
    if not path:
        return False
    try:
        with IdentityStore(path) as identities:
            actor = identities.db.execute("SELECT email FROM users WHERE id=? AND role='admin' AND active=1",
                                          (settings.get('approved_by_user_id'),)).fetchone()
        return bool(actor and actor['email']==email_address(settings['contact_email']))
    except (OSError,ValueError,sqlite3.Error):
        return False


def invitation_blockers(*, require_notice=True):
    """Return safe, user-facing prerequisites before creating any invitation token."""
    settings,values = _configuration()
    blockers = []
    if require_notice:
        try:
            notice = (PROJECT_ROOT/'config/privacy-notice.md').read_text(encoding='utf-8').strip()
        except (OSError,UnicodeError):
            notice = ''
        if not notice_ready(notice, organizational=settings.get('mode') != 'personal-demo'):
            blockers.append('Publiez la notice de confidentialité et sa validation pour le contexte d’envoi.')
    keys = ('EMAILJS_SERVICE_ID','EMAILJS_TEMPLATE_ID','EMAILJS_PUBLIC_KEY','EMAILJS_PRIVATE_KEY')
    if any(not values.get(key) for key in keys):
        blockers.append('La connexion EmailJS doit être complétée dans la configuration du serveur.')
    base = values.get('MAINTIDOC_PUBLIC_BASE_URL','')
    if not base:
        blockers.append('L’adresse publique de MaintiDoc doit être renseignée.')
    elif not _valid_url(base):
        blockers.append('L’adresse de MaintiDoc doit être en HTTPS, ou utiliser localhost pour la démonstration.')
    from .provider_policy import provider_allowed, provider_suspended
    if provider_suspended('EmailJS') or provider_suspended('Gmail'):
        blockers.append('EmailJS est suspendu à la suite d’un incident de sécurité.')
    elif settings.get('mode')=='personal-demo' and settings.get('enabled') is True:
        if not _personal_demo(settings,base):
            blockers.append('La démonstration personnelle doit être liée à un administrateur actif et à une adresse locale.')
    elif values.get('MAINTIDOC_INVITATIONS_APPROVED')!='yes' or not all(
            provider_allowed(provider, category='invitations', organizational=True)
            for provider in ('EmailJS', 'Gmail')):
        blockers.append('Le contexte d’envoi doit être validé : démonstration personnelle locale ou revue des prestataires pour une organisation.')
    return blockers


def invite_and_send(identities, session, email, name, role='user'):
    """The administrator's chosen role applies on activation, without another approval."""
    identities.administrator(session)
    blockers = invitation_blockers()
    if blockers:
        raise IdentityError(' '.join(blockers))
    recipient = email_address(email)
    if not 1 <= len(name.strip()) <= 100:
        raise IdentityError('Renseignez un nom entre 1 et 100 caractères.')
    token = identities.invite(session,recipient,name.strip(),role)
    try:
        send_invitation(recipient,name.strip(),token)
    except Exception:
        identities.revoke_invitation_token(session,token)
        raise IdentityError('L’envoi n’a pas été confirmé. Le lien a été invalidé ; vous pouvez réessayer.') from None


def send_invitation(email, name, token, *, client=None, reset=False):
    # This transport is also used by the isolated benchmark and password reset.
    blockers = invitation_blockers(require_notice=not reset)
    if blockers:
        raise IdentityError(' '.join(blockers))
    _,values = _configuration()
    base = values['MAINTIDOC_PUBLIC_BASE_URL']
    link = base.rstrip('/')+'/?'+urlencode({'reset' if reset else 'invite':token})
    notice_link = base.rstrip('/')+'/?privacy=1'
    from .retention import load_policy
    hours = load_policy().invitation_valid_hours
    action = 'Réinitialisez votre mot de passe (30 minutes)' if reset else f'Activez votre compte ({hours} heures)'
    body = {
        'service_id':values['EMAILJS_SERVICE_ID'], 'template_id':values['EMAILJS_TEMPLATE_ID'],
        'user_id':values['EMAILJS_PUBLIC_KEY'], 'accessToken':values['EMAILJS_PRIVATE_KEY'],
        'template_params':{'to_email':email,'to_name':name,'from_name':'Admin MaintiDoc',
                           'activation_url':link,'privacy_notice_url':notice_link,
                           'message':f'{action} : {link}\nNotice de confidentialité : {notice_link}'},
    }
    try:
        if client is None:
            with httpx.Client(timeout=10,trust_env=False) as transport:
                response = transport.post('https://api.emailjs.com/api/v1.0/email/send',json=body)
        else:
            response = client.post('https://api.emailjs.com/api/v1.0/email/send',json=body)
        if response.status_code!=200:
            raise IdentityError('Invitation non confirmée par EmailJS.')
    except httpx.RequestError:
        raise IdentityError('Envoi incertain. Réessayez depuis l’administration.') from None
