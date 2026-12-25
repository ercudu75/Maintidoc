"""Persistent-cookie boundary tests with real HTTP requests and isolated stores."""
import secrets

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from maintidoc.browser_sessions import BrowserSessions
from maintidoc.identity import IdentityStore, IdentityError, NOTICE_VERSION

PASSWORD='Mot de passe fictif sessions navigateur 2026!'


@pytest.fixture
def browser_store(tmp_path):
    path=tmp_path/'identity.sqlite3'
    with IdentityStore(path) as identities:
        identities.bootstrap('admin@example.com','Admin',PASSWORD)
        admin=identities.login('admin@example.com',PASSWORD)
        users={}
        for name in ('alice','bob'):
            invitation=identities.invite(admin,name+'@example.com',name)
            identities.activate(invitation,PASSWORD,NOTICE_VERSION)
            users[name]=identities.login(name+'@example.com',PASSWORD)
    return path,admin,users


def application(service):
    async def root(request):
        return PlainTextResponse('MaintiDoc')
    return Starlette(routes=[Route(service.cookie_path,root),*service.routes],middleware=service.middleware)


def post(client,service,action,*,handoff=None,csrf=None,origin='http://127.0.0.1:8515'):
    payload={'action':action,'csrf':csrf or client.cookies.get(service.csrf_name)}
    if handoff:
        payload['handoff']=handoff
    return client.post(service.endpoint,json=payload,headers={'Origin':origin})


def claim(client,service,session):
    client.get(service.cookie_path)
    nonce=service.issue(session,client.cookies.get(service.csrf_name))
    response=post(client,service,'login',handoff=nonce)
    assert response.status_code==200
    return response,nonce


def test_cookie_survives_reload_and_service_restart_without_password(browser_store):
    path,_,users=browser_store
    service=BrowserSessions(path)
    with TestClient(application(service),base_url='http://127.0.0.1:8515') as client:
        response,nonce=claim(client,service,users['alice'])
        cookie=response.headers['set-cookie']
        assert 'HttpOnly' in cookie and 'SameSite=strict' in cookie and 'Max-Age=' in cookie
        assert users['alice'] not in response.text and 'no-store' in response.headers['cache-control']
        client.get('/')
        restored=client.cookies.get(service.cookie_name)
        assert restored==users['alice']
        with IdentityStore(path) as identities:
            assert identities.user(restored)['email']=='alice@example.com'
            assert restored not in '\n'.join(identities.db.iterdump())
        restarted=BrowserSessions(path)
        with TestClient(application(restarted),base_url='http://127.0.0.1:8515') as other:
            other.cookies.update(client.cookies)
            other.get('/')
            assert other.cookies.get(restarted.cookie_name)==restored


def test_ui_import_reload_keeps_the_mounted_session_service(browser_store):
    from importlib import reload
    from maintidoc import browser_sessions as sessions_module

    path, _, users = browser_store
    mounted = sessions_module.configure_browser_sessions(path)
    try:
        with TestClient(application(mounted),base_url='http://127.0.0.1:8515') as client:
            reloaded = reload(sessions_module)
            assert reloaded.browser_sessions(path) is mounted
            assert reloaded.configure_browser_sessions(path) is mounted
            _, nonce = claim(client,reloaded.browser_sessions(path),users['alice'])
            assert post(client,mounted,'login',handoff=nonce).status_code==200
            client.get('/')
            assert client.cookies.get(reloaded.browser_sessions(path).cookie_name)==users['alice']
    finally:
        sessions_module._SERVICES.pop(str(path.resolve()),None)


def test_browser_login_does_not_succeed_without_cookie_service(browser_store,monkeypatch):
    from maintidoc import browser_session_ui

    path, _, users = browser_store
    monkeypatch.setattr(browser_session_ui,'browser_sessions',lambda _:None)
    with IdentityStore(path) as identities:
        with pytest.raises(IdentityError,match='navigateur est indisponible'):
            browser_session_ui.begin_login(path,identities,users['alice'],require_browser_cookie=True)
        with pytest.raises(IdentityError):
            identities.user(users['alice'])


def test_protected_download_requires_issuing_session_and_current_scope(browser_store):
    path,_,users=browser_store
    service=BrowserSessions(path)
    allowed = True
    url = service.publish(users['alice'], b'Synthetic export', 'fixture.json','application/json',
                          check=lambda principal: allowed and principal.groups == ['san-demo'])
    with TestClient(application(service),base_url='http://127.0.0.1:8515') as alice, \
         TestClient(application(service),base_url='http://127.0.0.1:8515') as bob:
        assert alice.get(url).status_code == 401
        claim(alice,service,users['alice'])
        claim(bob,service,users['bob'])
        assert bob.get(url).status_code == 404
        result = alice.get(url)
        assert result.content == b'Synthetic export'
        assert 'no-store' in result.headers['cache-control']
        assert result.headers['content-disposition'].startswith('attachment')
        allowed = False
        assert alice.get(url).status_code == 404
        with IdentityStore(path) as identities:
            identities.logout(users['alice'])
        assert alice.get(url).status_code == 401


def test_two_browsers_keep_distinct_users_and_cannot_exchange_handoffs(browser_store):
    path,_,users=browser_store
    service=BrowserSessions(path)
    app=application(service)
    with TestClient(app,base_url='http://127.0.0.1:8515') as alice, TestClient(app,base_url='http://127.0.0.1:8515') as bob:
        alice.get('/')
        bob.get('/')
        nonce=service.issue(users['alice'],alice.cookies.get(service.csrf_name))
        assert post(bob,service,'login',handoff=nonce).status_code==409
        assert post(alice,service,'login',handoff=nonce).status_code==200
        claim(bob,service,users['bob'])
        alice.get('/')
        bob.get('/')
        assert alice.cookies.get(service.cookie_name)==users['alice']
        assert bob.cookies.get(service.cookie_name)==users['bob']
        assert post(bob,service,'login',handoff=nonce).status_code==409


def test_same_browser_retry_is_idempotent_but_not_a_second_credential_issue(browser_store):
    path,_,users=browser_store
    service=BrowserSessions(path)
    with TestClient(application(service),base_url='http://127.0.0.1:8515') as client:
        _,nonce=claim(client,service,users['alice'])
        replay=post(client,service,'login',handoff=nonce)
        assert replay.status_code==200 and 'set-cookie' not in replay.headers
        client.cookies.delete(service.cookie_name)
        assert post(client,service,'login',handoff=nonce).status_code==409


def test_cross_origin_missing_csrf_and_get_requests_cannot_set_authentication(browser_store):
    path,_,users=browser_store
    service=BrowserSessions(path)
    with TestClient(application(service),base_url='http://127.0.0.1:8515') as client:
        client.get('/')
        nonce=service.issue(users['alice'],client.cookies.get(service.csrf_name))
        assert post(client,service,'login',handoff=nonce,origin='https://evil.example').status_code==403
        assert post(client,service,'login',handoff=nonce,csrf=secrets.token_urlsafe(32)).status_code==403
        assert client.post(service.endpoint,json={}).status_code==403
        assert client.get(service.endpoint).status_code==405
        assert not client.cookies.get(service.cookie_name)
        assert post(client,service,'login',handoff=nonce).status_code==200


def test_logout_removes_browser_cookie_and_revokes_server_session(browser_store):
    path,_,users=browser_store
    service=BrowserSessions(path)
    with TestClient(application(service),base_url='http://127.0.0.1:8515') as client:
        claim(client,service,users['alice'])
        assert post(client,service,'logout').status_code==200
        assert not client.cookies.get(service.cookie_name)
        client.get('/')
        assert not client.cookies.get(service.cookie_name)
        with IdentityStore(path) as identities:
            with pytest.raises(IdentityError):
                identities.user(users['alice'])
            assert identities.user(users['bob'])


def test_disabling_and_expiry_remove_cookie_on_reload(browser_store):
    path,admin,users=browser_store
    service=BrowserSessions(path)
    with TestClient(application(service),base_url='http://127.0.0.1:8515') as client:
        claim(client,service,users['alice'])
        with IdentityStore(path) as identities:
            identities.disable(admin,identities.user(users['alice'])['id'])
        client.get('/')
        assert not client.cookies.get(service.cookie_name)
        claim(client,service,users['bob'])
        with IdentityStore(path) as identities:
            identities.db.execute('UPDATE sessions SET expires=0 WHERE user_id=?',(identities.user(users['bob'])['id'],))
        client.get('/')
        assert not client.cookies.get(service.cookie_name)


def test_handoff_expires_and_shared_http_cannot_issue_cookie(browser_store):
    path,_,users=browser_store
    now=[0.]
    service=BrowserSessions(path,clock=lambda:now[0])
    app=application(service)
    with TestClient(app,base_url='http://127.0.0.1:8515') as client:
        client.get('/')
        nonce=service.issue(users['alice'],client.cookies.get(service.csrf_name))
        now[0]=31
        assert post(client,service,'login',handoff=nonce).status_code==409
    with TestClient(app,base_url='http://public.example') as client:
        client.get('/')
        assert post(client,service,'logout',origin='http://public.example').status_code==403


def test_https_uses_secure_cookie_and_subpath_and_payload_limits(browser_store):
    path,_,users=browser_store
    service=BrowserSessions(path,base_path='demo')
    with TestClient(application(service),base_url='https://maintidoc.example') as client:
        client.get('/demo/')
        nonce=service.issue(users['alice'],client.cookies.get(service.csrf_name))
        response=post(client,service,'login',handoff=nonce,origin='https://maintidoc.example')
        assert response.status_code==200
        assert 'Secure' in response.headers['set-cookie'] and 'Path=/demo/' in response.headers['set-cookie']
        response=client.post(service.endpoint,content=b'x'*2049,headers={'Origin':'https://maintidoc.example','Content-Type':'application/json'})
        assert response.status_code==413
