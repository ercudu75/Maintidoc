"""Persist a login through a same-origin POST; never expose its cookie to JS."""
from uuid import uuid4
import streamlit as st

from .browser_sessions import browser_sessions
from .identity import IdentityError

_JS = """
export default function({data, setStateValue}) {
    const requests = window.__maintidocSessionWrites ??= new Map();
    if (!requests.has(data.request_id)) {
        if (requests.size > 20) requests.delete(requests.keys().next().value);
        const body = {action:data.action, csrf:data.csrf};
        if (data.handoff) body.handoff = data.handoff;
        const commit = () => fetch(data.endpoint, {
            method:'POST', credentials:'same-origin',
            headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
            signal:AbortSignal.timeout(10000)
        }).then(async response => response.ok && (await response.json()).ok === true);
        const operation = (async () => {
            if (!(await commit())) return false;
            // A repeated handoff can only acknowledge a cookie already sent by the browser.
            return data.action !== 'login' || await commit();
        })().catch(() => false);
        requests.set(data.request_id, operation);
    }
    requests.get(data.request_id).then(ok => setStateValue('result', {request_id:data.request_id, ok}));
}
"""


@st.cache_resource
def _component():
    import streamlit.components.v2 as components
    return components.component('maintidoc_session_commit',js=_JS)


def begin_login(path, identities, session, *, require_browser_cookie=False):
    service = browser_sessions(path)
    if require_browser_cookie and not service:
        identities.logout(session)
        raise IdentityError('La connexion du navigateur est indisponible. Actualisez puis réessayez.')
    pending = None
    if service:
        csrf = st.context.cookies.get(service.csrf_name,'')
        try:
            nonce = service.issue(session,csrf)
        except ValueError as exc:
            identities.logout(session)
            raise IdentityError(str(exc)) from None
        pending = {'action':'login','request_id':str(uuid4()),'handoff':nonce,
                   'csrf':csrf,'endpoint':service.endpoint}
    st.session_state.clear()
    st.session_state['auth_session'] = session
    if pending:
        st.session_state['_browser_pending'] = pending


def begin_logout(path, identities, session):
    identities.logout(session)
    if cancel := st.session_state.get('workflow_cancel_event'):
        cancel.set()
    if future := st.session_state.get('workflow_future'):
        future.cancel()
    service = browser_sessions(path)
    csrf = st.context.cookies.get(service.csrf_name,'') if service else ''
    st.session_state.clear()
    if service:
        st.session_state['_browser_pending'] = {'action':'logout','request_id':str(uuid4()),
                                              'csrf':csrf,'endpoint':service.endpoint}


def finish_browser_action(identities):
    pending = st.session_state.get('_browser_pending')
    if not pending:
        return False
    result = _component()(data=pending,key='browser_write_'+pending['request_id'],
                          default={'result':None},on_result_change=lambda:None)
    completed = result.result
    if not completed or completed.get('request_id')!=pending['request_id']:
        st.info('Enregistrement de la connexion…' if pending['action']=='login' else 'Déconnexion…')
        return True
    st.session_state.pop('_browser_pending',None)
    if not completed.get('ok'):
        identities.logout(st.session_state.pop('auth_session',''))
        st.error('La connexion du navigateur n’a pas pu être enregistrée. Actualisez la page puis réessayez.')
        return False
    if pending['action']=='logout':
        st.session_state.clear()
    st.rerun()


def restored_session(path):
    session = st.session_state.get('auth_session','')
    service = browser_sessions(path)
    if not session and service:
        session = st.context.cookies.get(service.cookie_name,'')
    return session
