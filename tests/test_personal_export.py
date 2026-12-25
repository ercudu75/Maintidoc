"""Personal downloads must be understandable, safe to open and owner-scoped."""
from datetime import datetime, timezone
import json

from streamlit.testing.v1 import AppTest

from maintidoc.personal_export import build_readable_export, render_personal_export
from maintidoc.governance import Governance
from maintidoc.identity import IdentityStore
from maintidoc.maintenance_store import MaintenanceStore
from test_identity import setup_accounts
from test_phase5_access import create_ticket

CREATED=1796146535.4642088
GENERATED=datetime(2026,12,1,17,0,tzinfo=timezone.utc)


def example():
    return {
        'account':{'id':'user:fictional-uuid','name':'Alice fictive','email':'alice@example.com','role':'user'},
        'events':[{'event':'account_created','at':CREATED},{'event':'login','at':'2026-12-01T16:48:02Z'}],
        'rights_requests':[{'id':'request-fictional-uuid','user_id':'user:fictional-uuid','right_name':'access',
                            'received':CREATED,'target':1797961704.904577,'deadline':'2027-01-01T17:48:24+00:00',
                            'status':'assessed','response':'Copie locale disponible.','internal_target_overdue':False}],
        'tickets':[],
        'invitations':[{'email':'alice@example.com','role':'user','expires':1796232889.223656,'invalidated':CREATED}],
        'scope':'Données structurées locales ; revue des textes libres à compléter.',
    }


def test_french_export_has_readable_dates_labels_and_full_identifiers():
    document=build_readable_export(example(),generated_at=GENERATED)
    assert document['Mon compte']['Rôle']=='Demandeur'
    assert document['Mon compte']['Références techniques']['Identifiant du compte']=='user:fictional-uuid'
    assert document['Historique de mon compte'][0]['Événement']=='Compte créé'
    assert document['Historique de mon compte'][0]['Date']=='01/12/2026 à 17:35:35'
    case=document['Mes demandes de confidentialité'][0]
    assert case['Type de demande']=='Accès à mes données'
    assert case['État']=='Examinée' and case['Réponse']=='Copie locale disponible.'
    assert case['Références techniques']['Identifiant de la demande']=='request-fictional-uuid'
    assert document['Informations sur l’export']['Fuseau horaire']=='Africa/Casablanca'
    text=json.dumps(document,ensure_ascii=False)
    assert str(CREATED) not in text and 'internal_target_overdue' not in text
    assert document['Mes tickets']==[]
    assert document['Résumé']['Nombre de tickets']==0


def test_export_respects_casablanca_seasonal_offset_and_missing_dates():
    raw=example()
    raw['events']=[{'event':'login','at':'2026-02-20T12:00:00+00:00'},
                   {'event':'login','at':'2026-07-20T12:00:00+00:00'},
                   {'event':'login','at':'2026-12-01T12:00:00+00:00'},
                   {'event':'login','at':None}]
    document=build_readable_export(raw,generated_at=GENERATED)
    events=document['Historique de mon compte']
    assert events[0]['Date']=='20/02/2026 à 12:00:00'
    assert events[1]['Date']=='20/07/2026 à 13:00:00'
    assert events[2]['Date']=='01/12/2026 à 12:00:00'
    assert events[3]['Date']=='Non renseignée'


def test_unknown_codes_are_explained_and_retained_only_as_technical_references():
    raw=example()
    raw['events']=[{'event':'future_event','at':'bad-date'}]
    document=build_readable_export(raw,generated_at=GENERATED)
    event=document['Historique de mon compte'][0]
    assert event['Événement']=='Événement non reconnu'
    assert event['Date']=='Date indisponible'
    assert event['Références techniques']['Code de l’événement']=='future_event'


def test_readable_downloads_exclude_unexpected_secrets_and_escape_html():
    raw=example()
    malicious='<script>alert("test")</script><img src="https://example.invalid/track">'
    raw['account']['name']=malicious
    raw['account']['password_hash']='SECRET-HASH-MARKER'
    raw['sessions']=[{'session_id':'SECRET-SESSION-MARKER'}]
    raw['events'][0]['token']='SECRET-TOKEN-MARKER'
    document=build_readable_export(raw,generated_at=GENERATED)
    html=render_personal_export(document)
    assert document['Mon compte']['Nom']==malicious
    assert '<script' not in html and '<img' not in html
    assert '&lt;script&gt;' in html
    assert 'Content-Security-Policy' in html
    assert all(value not in html+json.dumps(document) for value in ('SECRET-HASH-MARKER','SECRET-SESSION-MARKER','SECRET-TOKEN-MARKER'))
    assert 'Aucun ticket enregistré.' in html


def test_export_downloads_contain_only_owner_tickets_and_public_messages(tmp_path,monkeypatch):
    path=tmp_path/'identity.sqlite3'
    _,alice,bob=setup_accounts(path)
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB',str(path))
    with IdentityStore(path) as identities:
        a,b=identities.principal(alice),identities.principal(bob)
    maintenance_path=tmp_path/'maintenance.sqlite3'
    ticket_a=create_ticket(maintenance_path,a,'AL-07')
    ticket_b=create_ticket(maintenance_path,b,'AL-08')
    with IdentityStore(path) as identities,MaintenanceStore(maintenance_path) as maintenance:
        maintenance.db.execute('INSERT INTO ticket_messages(ticket_id,author,timestamp,text,internal) VALUES(?,?,?,?,?)',
                               (ticket_a,'technician-test','2026-12-01T16:00:00Z','Note interne confidentielle',1))
        maintenance.db.execute('INSERT INTO ticket_messages(ticket_id,author,timestamp,text,internal) VALUES(?,?,?,?,?)',
                               (ticket_a,'technician-test','2026-12-01T16:00:00Z','Réponse visible par Alice',0))
        document=build_readable_export(Governance(identities).export(alice,maintenance),generated_at=GENERATED)
    text=json.dumps(document,ensure_ascii=False)
    assert ticket_a in text and ticket_b not in text
    assert 'Réponse visible par Alice' in text and 'Note interne confidentielle' not in text
    assert 'Ouvert'==document['Mes tickets'][0]['État']
    assert document['Mes tickets'][0]['Messages'][0]['Date']=='01/12/2026 à 16:00:00'


def test_streamlit_offers_readable_and_french_json_downloads(tmp_path,monkeypatch):
    from maintidoc import access_ui
    path=tmp_path/'identity.sqlite3'
    _,alice,_=setup_accounts(path)
    monkeypatch.setattr(access_ui,'DATA_ROOT',tmp_path)
    monkeypatch.setattr(access_ui,'PROJECT_ROOT',tmp_path)
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB',str(path))
    monkeypatch.setenv('MAINTIDOC_MAINTENANCE_DB',str(tmp_path/'maintenance.sqlite3'))
    app=AppTest.from_string('from maintidoc.access_ui import main\nmain()',default_timeout=20)
    app.session_state['auth_session']=alice
    app.run()
    app.sidebar.radio[0].set_value('Confidentialité').run()
    assert not app.exception
    labels=[element.proto.label for element in app.get('link_button')]
    assert 'Télécharger la version lisible (HTML)' in labels
    assert 'Télécharger mes données (JSON en français)' in labels
