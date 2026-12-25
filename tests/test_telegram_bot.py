"""Telegram transport tests use real local identity/maintenance DBs and a fake API."""
import json
from contextlib import nullcontext
from uuid import uuid4

import pytest

from maintidoc.identity import IdentityError, IdentityStore, NOTICE_VERSION
from maintidoc.maintenance_store import MaintenanceStore
from maintidoc.telegram_identity import issue_code, redeem_code, linked_session, unlink
from maintidoc.telegram_bot import TelegramBot

PASSWORD = 'Password for testing 123!'
SECRET = 'local-test-secret'


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    path = tmp_path/'identity.sqlite3'
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB',str(path))
    with IdentityStore(path) as store:
        store.bootstrap('admin@example.com','Admin',PASSWORD)
        admin = store.login('admin@example.com',PASSWORD)
        sessions = {'admin':admin}
        for name, role in [('alice','user'),('bob','user'),('tech','technician'),('super','supervisor')]:
            email = name+'@example.com'
            invitation = store.invite(admin,email,name,role)
            store.activate(invitation,PASSWORD,NOTICE_VERSION)
            sessions[name] = store.login(email,PASSWORD)
    return sessions


class API:
    def __init__(self):
        self.replies = []
        self.downloads = []
        self.audio = []

    def send(self,chat,text,buttons=None):
        self.replies.append((chat,text,buttons))

    def call(self,*args,**kwargs):
        pass

    def download(self,file,limit):
        self.downloads.append(file)
        return file['data']

    def voice(self,chat,wav):
        self.audio.append((chat,wav))


def msg(chat,text='',**extra):
    return {'message':{'chat':{'id':chat,'type':'private'},'from':{'id':chat},'text':text,**extra}}


def cb(chat,data):
    return {'callback_query':{'id':'test','from':{'id':chat},'message':{'chat':{'id':chat,'type':'private'}},'data':data}}


def connect(bot,root,session,chat):
    with IdentityStore(root/'identity.sqlite3') as store:
        code = issue_code(store,session)
    bot.handle(msg(chat,'/start '+code))
    return code


def test_link_replay_expiry_revocation_and_no_bearer_at_rest(tmp_path,accounts):
    with IdentityStore(tmp_path/'identity.sqlite3') as store:
        code = issue_code(store,accounts['alice'])
        session = redeem_code(store,100,code,SECRET)
        assert linked_session(store,100,SECRET)[0]==session
        assert store.user(session)['role']=='user'
        dump = '\n'.join(store.db.iterdump())
        assert code not in dump and session not in dump
        with pytest.raises(IdentityError):
            redeem_code(store,101,code,SECRET)
        expired = issue_code(store,accounts['bob'])
        store.db.execute('UPDATE telegram_codes SET expires=0')
        with pytest.raises(IdentityError):
            redeem_code(store,101,expired,SECRET)
        unlink(store,accounts['alice'])
        with pytest.raises(IdentityError):
            store.user(session)
        code = issue_code(store,accounts['alice'])
        session = redeem_code(store,100,code,SECRET)
        store.disable(accounts['admin'],store.user(session)['id'])
        with pytest.raises(IdentityError):
            linked_session(store,100,SECRET)


def test_private_chat_and_own_ticket_access(tmp_path,accounts):
    api = API()
    bot = TelegramBot(api,SECRET,tmp_path)
    bot.handle(msg(101,'/tickets'))
    assert 'Compte inaccessible' in api.replies[-1][1]
    group = msg(101,'/tickets')
    group['message']['chat']['type'] = 'group'
    before = len(api.replies)
    bot.handle(group)
    assert len(api.replies)==before
    connect(bot,tmp_path,accounts['alice'],101)
    connect(bot,tmp_path,accounts['bob'],102)
    with IdentityStore(tmp_path/'identity.sqlite3') as store:
        subject = store.user(accounts['alice'])['id']
    with MaintenanceStore(bot.maintenance_path) as maintenance:
        maintenance.db.execute("INSERT INTO records VALUES('TKT-ALICE','SAN-LAB-2000','ticket','2026-12-01','Signalement privé','Texte','open',NULL,?)", (json.dumps({'created_by':subject}),))
    bot.handle(msg(101,'/tickets open'))
    assert 'TKT-ALICE' in api.replies[-1][1]
    bot.handle(msg(102,'/tickets open'))
    assert 'TKT-ALICE' not in api.replies[-1][1]
    bot.handle(msg(102,'/detail SAN-LAB-2000 | TKT-ALICE'))
    assert 'non autorisée' in api.replies[-1][1]
    bot.handle(msg(101,'/assign SAN-LAB-2000 | TKT-ALICE | arbitrary'))
    assert 'non autorisée' in api.replies[-1][1]


class Flow:
    def __init__(self):
        self.requests = []
        self.states = {}
        self.reviews = []

    def start(self,request,principal,*,run_id):
        self.requests.append(request)
        state = {'run_id':run_id,'execution':'finished','response':{'status':'answered','answer':'Pré-alerte','citations':[{'document_id':'SAN-MAN-001','page':5}]}}
        if 'brouillon' in request.question:
            state.update(execution='waiting_for_approval',ticket_draft={
                'draft_id':run_id,'request_id':request.request_id,'revision':1,'equipment_id':'SAN-LAB-2000',
                'created_by':principal.subject,'title':'Alarme AL-02','description':'Disque en pré-alerte',
                'citations':[],'records':[],'uncertainties':[]})
        self.states[run_id] = state
        return state

    def view(self,run_id,principal):
        return self.states[run_id]

    def review_ticket(self,run_id,principal,review):
        self.reviews.append(review)
        result = self.states[run_id]
        result.update(execution='finished',ticket_outcome={'status':'created','receipt':{'record_id':'TKT-NEW'}})
        return result


def test_question_photo_voice_and_explicit_approval(tmp_path,accounts,monkeypatch):
    from io import BytesIO
    from PIL import Image
    from maintidoc import voice
    api, flow = API(), Flow()
    bot = TelegramBot(api,SECRET,tmp_path,flow_factory=lambda:nullcontext(flow))
    connect(bot,tmp_path,accounts['alice'],101)
    connect(bot,tmp_path,accounts['bob'],102)
    bot.handle(msg(101,'/ask Que signifie AL-02 ?'))
    assert 'SAN-MAN-001 · page 5' in api.replies[-1][1]
    raw=BytesIO()
    Image.new('RGB',(64,64)).save(raw,format='PNG')
    bot.handle(msg(101,photo=[{'data':raw.getvalue()}],caption='Que signifie AL-02 ?'))
    assert flow.requests[-1].photo
    assert flow.requests[-1].vision_model == 'maintidoc-qwen3-vl:2b'
    monkeypatch.setattr(voice,'normalize_audio',lambda data,name:b'wav')
    monkeypatch.setattr(voice,'transcribe_audio',lambda wav,root:'Que signifie AL-02 ?')
    monkeypatch.setattr(voice,'synthesize_answer',lambda text,root:b'answer')
    bot.handle(msg(101,voice={'data':b'ogg','duration':4}))
    assert api.audio==[(101,b'answer')]
    bot.handle(msg(101,'/ticket AL-02'))
    buttons=api.replies[-1][2]
    assert buttons and not flow.reviews
    action=buttons[0]['callback_data']
    bot.handle(cb(102,action))
    assert not flow.reviews
    bot.handle(cb(101,action))
    assert len(flow.reviews)==1 and flow.reviews[0].decision=='approve'
    assert 'TKT-NEW' in api.replies[-1][1]
    bot.handle(cb(101,action))
    assert len(flow.reviews)==1


def test_supervisor_assignment_technician_closure_and_export(tmp_path,accounts,monkeypatch):
    from maintidoc import maintenance_client
    from maintidoc.personal_export import build_readable_export
    api = API()
    bot = TelegramBot(api,SECRET,tmp_path)
    for chat,name in [(101,'alice'),(103,'tech'),(104,'super'),(105,'admin')]:
        connect(bot,tmp_path,accounts[name],chat)
    with IdentityStore(tmp_path/'identity.sqlite3') as identities:
        alice = identities.user(accounts['alice'])['id']
        tech = identities.user(accounts['tech'])['id']
        exported=build_readable_export(identities.export_account(accounts['alice']))
        assert exported['Mon compte']['Compte Telegram associé']==101
    with MaintenanceStore(bot.maintenance_path) as maintenance:
        maintenance.db.execute("INSERT INTO records VALUES('TKT-1','SAN-LAB-2000','ticket','2026-12-01','Alarme','AL-02','open',NULL,?)",(json.dumps({'created_by':alice}),))
        maintenance.db.execute("INSERT INTO ticket_security(ticket_id,requester_user_id,approved_by_user_id,executed_by,execution_channel) VALUES(?,?,?,?,?)",('TKT-1',alice,alice,'mcp','mcp-stdio'))
    bot.handle(msg(103,'/tickets open SAN-LAB-2000'))
    assert 'TKT-1' not in api.replies[-1][1]
    bot.handle(msg(104,'/technicians SAN-LAB-2000'))
    assert tech in api.replies[-1][1]
    bot.handle(msg(104,'/assign SAN-LAB-2000 | TKT-1 | '+tech))
    assert 'Ticket affecté' in api.replies[-1][1]
    bot.handle(msg(103,'/tickets open SAN-LAB-2000'))
    assert 'TKT-1' in api.replies[-1][1]
    bot.handle(msg(103,'/close SAN-LAB-2000 | TKT-1 | Disque remplacé'))
    buttons=api.replies[-1][2]
    assert buttons
    with MaintenanceStore(bot.maintenance_path) as maintenance:
        assert maintenance.db.execute("SELECT status FROM records WHERE record_id='TKT-1'").fetchone()[0]=='open'
    def close(path,principal,request_id,operation,arguments,deadline):
        assert operation=='close_ticket'
        with MaintenanceStore(path) as maintenance:
            receipt=maintenance.close_ticket(principal,request_id,arguments['record_id'],arguments['approval_ref'],deadline=deadline)
        return {'receipt':receipt.model_dump()}
    monkeypatch.setattr(maintenance_client,'call_maintenance',close)
    bot.handle(cb(104,buttons[0]['callback_data']))
    assert 'non autorisée' in api.replies[-1][1]
    bot.handle(cb(103,buttons[0]['callback_data']))
    assert 'Ticket clôturé' in api.replies[-1][1]
    bot.handle(msg(105,'/tickets closed SAN-LAB-2000'))
    assert 'Disque remplacé' in api.replies[-1][1]
    bot.handle(msg(101,'/tickets closed'))
    assert 'TKT-1' in api.replies[-1][1]


def test_equipment_clarification_in_telegram(tmp_path, accounts, monkeypatch):
    from maintidoc.workflow_contracts import ClarificationReply

    class ClarifyingFlow(Flow):
        def start(self, request, principal, *, run_id):
            state = super().start(request, principal, run_id=run_id)
            if request.equipment is None:
                state.update(execution='waiting_for_clarification', response={
                    'status':'needs_clarification', 'answer':'Une précision est nécessaire.',
                    'clarification_question':'Quel est le modèle exact de l’équipement ? Utilisez le champ équipement confirmé.'})
            return state

        def resume(self, run_id, principal, reply):
            assert reply == ClarificationReply(equipment='SAN-LAB-2000')
            state = self.states[run_id]
            state.update(execution='finished', response={'status':'answered', 'answer':'Disque en pré-alerte',
                         'citations':[{'document_id':'SAN-MAN-001','page':5}]})
            return state

    api, flow = API(), ClarifyingFlow()
    bot = TelegramBot(api, SECRET, tmp_path, flow_factory=lambda: nullcontext(flow))
    monkeypatch.setattr(bot, '_equipment_options', lambda principal, role: ['SAN-LAB-2000'])
    connect(bot, tmp_path, accounts['alice'], 101)
    connect(bot, tmp_path, accounts['bob'], 102)
    bot.handle(msg(101, 'Que signifie AL-02 ?'))
    assert 'champ équipement confirmé' not in api.replies[-1][1]
    assert 'SAN-LAB-2000' in api.replies[-1][1]
    choice = api.replies[-1][2][0]['callback_data']
    bot.handle(msg(101, '/equipement'))
    assert 'SAN-LAB-2000' in api.replies[-1][1]
    bot.handle(msg(101, '/equipement SAN-LAB-2099'))
    assert 'non autorisé' in api.replies[-1][1]
    bot.handle(cb(101, choice))
    assert 'SAN-MAN-001 · page 5' in api.replies[-1][1]
    assert len(flow.requests) == 1
    bot.handle(msg(101, '/ask Que signifie AL-02 ?'))
    assert flow.requests[-1].equipment == 'SAN-LAB-2000'
    bot.handle(msg(102, 'Que signifie AL-02 ?'))
    bot.handle(msg(102, 'SAN-LAB-2000'))
    assert 'SAN-MAN-001 · page 5' in api.replies[-1][1]


def test_expired_link_and_new_code_on_correct_instance(tmp_path, accounts, monkeypatch):
    monkeypatch.setenv('MAINTIDOC_PUBLIC_URL', 'http://localhost:18501')
    api = API()
    bot = TelegramBot(api, SECRET, tmp_path)
    used = connect(bot, tmp_path, accounts['alice'], 101)
    with IdentityStore(tmp_path/'identity.sqlite3') as store:
        store.db.execute('UPDATE sessions SET expires=0 WHERE hash IN (SELECT session_hash FROM telegram_links)')
    bot.handle(msg(101, '/help'))
    assert 'session expirée' in api.replies[-1][1] and '18501' in api.replies[-1][1]
    bot.handle(msg(101, '/logout'))
    assert 'Aucune session' in api.replies[-1][1]
    bot.handle(msg(101, '/start '+used))
    assert 'Code invalide' in api.replies[-1][1] and '18501' in api.replies[-1][1]
    connect(bot, tmp_path, accounts['alice'], 101)
    assert 'Compte associé' in api.replies[-1][1]
    bot.handle(msg(101, '/logout'))
    assert 'révoquée' in api.replies[-1][1]
