"""HTTP-only browser sessions on Streamlit's public ASGI extension API.

The UI exchanges a short-lived, browser-bound handoff for an HttpOnly cookie.
JavaScript receives no authentication token. SQLite remains the authority for
expiry and revocation; the short handoff queue is process-local and bounded.
"""
from dataclasses import dataclass
from collections import OrderedDict
from hashlib import sha256
from hmac import compare_digest, digest
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import threading
import time
from types import ModuleType
from urllib.parse import quote

from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .identity import IdentityStore, IdentityError, token_hash, valid_token

# Streamlit can unload watched modules while the ASGI routes are still mounted.
# This process registry has no source file for the watcher to unload.
_registry = sys.modules.setdefault('_maintidoc_browser_registry', ModuleType('_maintidoc_browser_registry'))
_SERVICES = vars(_registry).setdefault('services', {})
TOKEN = re.compile(r'^[A-Za-z0-9_-]{43}$')


@dataclass(repr=False)
class _Handoff:
    session: str | None
    session_hash: str
    csrf_hash: str
    expires: float


@dataclass(repr=False)
class _Artifact:
    session_hash: str
    content: bytes
    filename: str
    mime: str
    expires: float
    check: object


class BrowserSessions:
    def __init__(self, identity_path, *, base_path='', clock=time.monotonic):
        self.path = Path(identity_path).resolve()
        self.base_path = '/'+base_path.strip('/') if base_path.strip('/') else ''
        self.cookie_path = self.base_path+'/'
        self.endpoint = self.base_path+'/_maintidoc/session'
        self.artifact_endpoint = self.base_path+'/_maintidoc/artifact'
        suffix = sha256(str(self.path).encode()).hexdigest()[:12]
        self.cookie_name = 'maintidoc_session_'+suffix
        self.csrf_name = 'maintidoc_csrf_'+suffix
        self.clock = clock
        self._handoffs = {}
        self._lock = threading.Lock()
        self._artifacts = OrderedDict()
        self._artifact_bytes = 0
        self._artifact_key = secrets.token_bytes(32)

    @property
    def routes(self):
        return [Route(self.endpoint,self.exchange,methods=['POST']),
                Route(self.artifact_endpoint+'/{artifact_id}',self.download,methods=['GET'])]

    @property
    def middleware(self):
        return [Middleware(BrowserSessionMiddleware,sessions=self)]

    def issue(self, session, csrf):
        if not TOKEN.fullmatch(csrf or ''):
            raise IdentityError('Actualisez la page pour initialiser la connexion du navigateur.')
        with IdentityStore(self.path,read_only=True) as identities:
            identities.user(session)
        with self._lock:
            self._handoffs = {k:v for k,v in self._handoffs.items() if v.expires>self.clock()}
            if len(self._handoffs)>=100:
                raise IdentityError('Trop de connexions en cours. Réessayez dans une minute.')
            nonce = secrets.token_urlsafe(32)
            self._handoffs[token_hash(nonce)] = _Handoff(session,token_hash(session),token_hash(csrf),self.clock()+30)
        return nonce

    def publish(self, session, content, filename, mime, *, check=None):
        """Keep protected bytes out of Streamlit's shared media registry."""
        content = content.encode('utf-8') if isinstance(content, str) else content
        if len(content) > 20 * 1024 * 1024:
            raise IdentityError('Le fichier dépasse la taille autorisée pour ce téléchargement.')
        with IdentityStore(self.path,read_only=True) as identities:
            identities.user(session)
        fingerprint = token_hash(session)
        identity = f'{fingerprint}:{filename}:{mime}:{sha256(content).hexdigest()}'.encode()
        key = digest(self._artifact_key, identity, 'sha256').hex()
        with self._lock:
            self._prune_artifacts()
            previous = self._artifacts.pop(key, None)
            if previous:
                self._artifact_bytes -= len(previous.content)
            while self._artifacts and (len(self._artifacts) >= 100 or
                                      self._artifact_bytes + len(content) > 64 * 1024 * 1024):
                _, entry = self._artifacts.popitem(last=False)
                self._artifact_bytes -= len(entry.content)
            self._artifacts[key] = _Artifact(fingerprint, content, filename, mime, self.clock()+600, check)
            self._artifact_bytes += len(content)
        return self.artifact_endpoint+'/'+key

    def _prune_artifacts(self):
        now = self.clock()
        while self._artifacts and next(iter(self._artifacts.values())).expires <= now:
            _, entry = self._artifacts.popitem(last=False)
            self._artifact_bytes -= len(entry.content)

    def download(self, request):
        headers = {'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff',
                   'Referrer-Policy':'no-referrer', 'Content-Security-Policy':"sandbox; default-src 'none'"}
        session = request.cookies.get(self.cookie_name, '')
        if not self._local_or_https(request) or not valid_token(session):
            return Response(status_code=401,headers=headers)
        with self._lock:
            self._prune_artifacts()
            entry = self._artifacts.get(request.path_params['artifact_id'])
        try:
            with IdentityStore(self.path,read_only=True) as identities:
                principal = identities.principal(session)
        except IdentityError:
            return Response(status_code=401,headers=headers)
        if not entry or not compare_digest(entry.session_hash, token_hash(session)):
            return Response(status_code=404,headers=headers)
        if entry.check:
            try:
                if not entry.check(principal):
                    return Response(status_code=404,headers=headers)
            except (OSError, RuntimeError, ValueError, sqlite3.Error):
                return Response(status_code=404,headers=headers)
        headers['Content-Disposition'] = "attachment; filename*=UTF-8''"+quote(entry.filename, safe='')
        return Response(entry.content,media_type=entry.mime,headers=headers)

    def _cookie(self, response, request, name, value, *, seconds):
        response.set_cookie(name,value,max_age=seconds,path=self.cookie_path,
                            httponly=True,secure=request.url.scheme=='https',samesite='strict')

    def _delete_cookie(self, response, request):
        response.delete_cookie(self.cookie_name,path=self.cookie_path,
                               httponly=True,secure=request.url.scheme=='https',samesite='strict')

    @staticmethod
    def _local_or_https(request):
        return request.url.scheme=='https' or request.url.hostname in {'127.0.0.1','localhost','::1'}

    async def exchange(self, request):
        headers = {'Cache-Control':'no-store','Referrer-Policy':'no-referrer'}
        origin = f'{request.url.scheme}://{request.url.netloc}'
        if not self._local_or_https(request) or request.headers.get('origin')!=origin:
            return JSONResponse({'ok':False},status_code=403,headers=headers)
        if request.headers.get('content-type','').split(';')[0]!='application/json':
            return JSONResponse({'ok':False},status_code=400,headers=headers)
        # Enforce a small request bound even for chunked input.
        body = b''
        async for chunk in request.stream():
            if len(body)+len(chunk)>2048:
                return JSONResponse({'ok':False},status_code=413,headers=headers)
            body += chunk
        import json
        try:
            payload = json.loads(body)
        except (ValueError,UnicodeError):
            return JSONResponse({'ok':False},status_code=400,headers=headers)
        if not isinstance(payload,dict) or set(payload)-{'action','csrf','handoff'}:
            return JSONResponse({'ok':False},status_code=400,headers=headers)
        csrf = payload.get('csrf','')
        cookie_csrf = request.cookies.get(self.csrf_name,'')
        if not isinstance(csrf,str) or not TOKEN.fullmatch(csrf) or not compare_digest(csrf,cookie_csrf):
            return JSONResponse({'ok':False},status_code=403,headers=headers)
        if payload.get('action')=='logout':
            session = request.cookies.get(self.cookie_name,'')
            if valid_token(session) and self.path.is_file():
                with IdentityStore(self.path) as identities:
                    identities.logout(session)
            response = JSONResponse({'ok':True},headers=headers)
            self._delete_cookie(response,request)
            return response
        nonce = payload.get('handoff','')
        if payload.get('action')!='login' or not isinstance(nonce,str) or not TOKEN.fullmatch(nonce):
            return JSONResponse({'ok':False},status_code=400,headers=headers)
        with self._lock:
            handoff = self._handoffs.get(token_hash(nonce))
            if not handoff or handoff.expires<=self.clock() or handoff.csrf_hash!=token_hash(csrf):
                return JSONResponse({'ok':False},status_code=409,headers=headers)
            session = handoff.session or request.cookies.get(self.cookie_name,'')
            # A retry may acknowledge an already-issued cookie, never issue it to another browser.
            if token_hash(session)!=handoff.session_hash:
                return JSONResponse({'ok':False},status_code=409,headers=headers)
            try:
                with IdentityStore(self.path,read_only=True) as identities:
                    remaining = identities.session_remaining(session)
            except IdentityError:
                return JSONResponse({'ok':False},status_code=401,headers=headers)
            if remaining<=0:
                return JSONResponse({'ok':False},status_code=401,headers=headers)
            response = JSONResponse({'ok':True},headers=headers)
            if handoff.session is not None:
                self._cookie(response,request,self.cookie_name,session,seconds=remaining)
                handoff.session = None
            return response


class BrowserSessionMiddleware:
    """Initialize the browser's CSRF cookie and discard revoked credentials on reload."""
    def __init__(self, app, sessions):
        self.app,self.sessions = app,sessions

    async def __call__(self, scope, receive, send):
        if scope['type']!='http' or scope.get('method')!='GET' or scope.get('path')!=self.sessions.cookie_path:
            await self.app(scope,receive,send)
            return
        request = Request(scope)
        changes = JSONResponse({})
        csrf = request.cookies.get(self.sessions.csrf_name,'')
        if not TOKEN.fullmatch(csrf):
            self.sessions._cookie(changes,request,self.sessions.csrf_name,secrets.token_urlsafe(32),seconds=86400)
        session = request.cookies.get(self.sessions.cookie_name)
        if session:
            try:
                if not valid_token(session):
                    raise IdentityError('Session invalide.')
                with IdentityStore(self.sessions.path,read_only=True) as identities:
                    identities.user(session)
            except IdentityError:
                self.sessions._delete_cookie(changes,request)
        extra = [(key,value) for key,value in changes.raw_headers if key==b'set-cookie']

        async def wrapped_send(message):
            if message['type']=='http.response.start':
                message = {**message,'headers':list(message.get('headers',[]))+extra}
            await send(message)
        await self.app(scope,receive,wrapped_send)


def configure_browser_sessions(path, *, base_path=''):
    service = BrowserSessions(path,base_path=base_path)
    existing = _SERVICES.get(str(service.path))
    if existing and existing.base_path == service.base_path:
        return existing
    _SERVICES[str(service.path)] = service
    return service


def browser_sessions(path):
    return _SERVICES.get(str(Path(path).resolve()))
