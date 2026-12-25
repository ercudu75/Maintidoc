"""French, user-readable projections of an already owner-scoped personal export.

Only allowlisted fields enter downloads. Full identifiers and ISO dates remain
under explicit technical references; the ordinary view uses French labels and
Casablanca local time. HTML output escapes every data value and loads no assets.
"""
from datetime import datetime, timezone
from html import escape
from zoneinfo import ZoneInfo

ROLE_LABELS = {'user':'Demandeur','technician':'Technicien','supervisor':'Superviseur','admin':'Administrateur'}
RIGHT_LABELS = {'access':'Accès à mes données','rectification':'Rectification de mes données',
                'erasure':'Effacement de mes données','restriction':'Limitation du traitement',
                'objection':'Opposition au traitement','portability':'Portabilité de mes données'}
REQUEST_LABELS = {'pending':'En attente d’examen','assessed':'Examinée',
                  'partial':'Actions documentées','completed':'Terminée','refused':'Refusée'}
TICKET_LABELS = {'open':'Ouvert','closed':'Clôturé','draft':'Brouillon','rejected':'Refusé','historical':'Historique'}
EVENT_LABELS = {
    'account_created':'Compte créé','login':'Connexion au compte','work_started':'Traitement d’une demande démarré',
    'invited':'Invitation préparée','account_disabled':'Compte désactivé','account_enabled':'Compte réactivé',
    'access_changed':'Autorisations modifiées','invitation_cancelled':'Invitation annulée',
    'invitation_send_failed':'Envoi d’invitation non confirmé','reset_requested':'Réinitialisation du mot de passe demandée',
    'password_reset':'Mot de passe réinitialisé','privacy_requested':'Demande de confidentialité enregistrée',
    'privacy_assessed':'Demande de confidentialité examinée','profile_rectified':'Informations du profil corrigées',
    'incident_recorded':'Incident de sécurité enregistré',
    'telegram_linked':'Compte Telegram associé','telegram_unlinked':'Accès Telegram révoqué',
}
LOCAL_TIMEZONE = 'Africa/Casablanca'


def _datetime(value):
    if value is None or value=='':
        return None
    if isinstance(value,datetime):
        date = value
    elif isinstance(value,(int,float)) and not isinstance(value,bool):
        date = datetime.fromtimestamp(value,timezone.utc)
    elif isinstance(value,str):
        date = datetime.fromisoformat(value.replace('Z','+00:00'))
    else:
        raise ValueError('Type de date invalide.')
    # Historical maintenance timestamps without an offset are stored as UTC.
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    return date.astimezone(ZoneInfo(LOCAL_TIMEZONE))


def _date(value, *, iso=False):
    try:
        date = _datetime(value)
        if date is None:
            return 'Non renseignée'
        return date.isoformat() if iso else date.strftime('%d/%m/%Y à %H:%M:%S')
    except (ValueError,OverflowError,OSError):
        return 'Date indisponible'


def _records(source,key):
    records = source.get(key,[])
    if not isinstance(records,list) or any(not isinstance(record,dict) for record in records):
        raise ValueError('Section d’export invalide : '+key)
    return records


def build_readable_export(source, *, generated_at=None):
    """Version 2 download schema; never copy unknown fields or authentication data."""
    if not isinstance(source,dict) or not isinstance(source.get('account'),dict):
        raise ValueError('Compte absent ou export invalide.')
    generated_at = generated_at if generated_at is not None else datetime.now(timezone.utc)
    account = source['account']
    events = [{
        'Événement':EVENT_LABELS.get(row.get('event'),'Événement non reconnu'),
        'Date':_date(row.get('at')),
        'Références techniques':{'Code de l’événement':row.get('event'),
                                'Horodatage ISO 8601':_date(row.get('at'),iso=True)},
    } for row in _records(source,'events')]
    requests = [{
        'Type de demande':RIGHT_LABELS.get(row.get('right_name'),'Type de demande non reconnu'),
        'État':REQUEST_LABELS.get(row.get('status'),'État non reconnu'),
        'Reçue le':_date(row.get('received')),
        'Objectif de réponse':_date(row.get('target')),
        'Échéance':_date(row.get('deadline')),
        'Objectif de réponse dépassé':'Oui' if row.get('internal_target_overdue') else 'Non',
        'Réponse':row.get('response') or 'Aucune réponse enregistrée.',
        'Références techniques':{'Identifiant de la demande':row.get('id'),
                                'Identifiant du compte':row.get('user_id'),
                                'Code du type de demande':row.get('right_name'),
                                'Code de l’état':row.get('status'),
                                'Date de réception ISO 8601':_date(row.get('received'),iso=True)},
    } for row in _records(source,'rights_requests')]
    tickets = []
    for row in _records(source,'tickets'):
        messages = [{'Date':_date(message.get('timestamp')),'Message':message.get('text','')}
                    for message in _records(row,'messages')]
        tickets.append({
            'Numéro du ticket':row.get('record_id'), 'Équipement':row.get('equipment_id'),
            'Titre':row.get('title',''), 'Description':row.get('description',''),
            'État':TICKET_LABELS.get(row.get('status'),'État non reconnu'),
            'Créé le':_date(row.get('timestamp')), 'Messages':messages,
            'Références techniques':{'Identifiant du ticket':row.get('record_id'),
                                    'Code de l’état':row.get('status'),
                                    'Date de création ISO 8601':_date(row.get('timestamp'),iso=True)},
        })
    invitations = []
    for row in _records(source,'invitations'):
        if row.get('invalidated') is not None:
            state = 'Lien inutilisable : utilisé, annulé ou remplacé'
        else:
            try:
                expiry = _datetime(row.get('expires'))
                if expiry is None:
                    state = 'Échéance non renseignée'
                else:
                    state = 'Expirée' if expiry<=_datetime(generated_at) else 'En attente d’activation'
            except (ValueError,OverflowError,OSError):
                state = 'Échéance indisponible'
        invitations.append({
            'Adresse e-mail':row.get('email'), 'Rôle proposé':ROLE_LABELS.get(row.get('role'),'Rôle non reconnu'),
            'État du lien':state, 'Valable jusqu’au':_date(row.get('expires')),
            'Lien rendu inutilisable le':_date(row.get('invalidated')),
            'Références techniques':{'Code du rôle':row.get('role')},
        })
    telegram = source.get('telegram_link')
    telegram_fields = {'Compte Telegram associé':telegram['chat_id'], 'Session Telegram valable jusqu’au':_date(telegram['expires'])} if telegram else {}
    return {
        'Informations sur l’export':{
            'Version du format':2, 'Généré le':_date(generated_at), 'Fuseau horaire':LOCAL_TIMEZONE,
            'Portée':source.get('scope','Données structurées locales du compte.'),
            'Limites':'Les textes libres et les copies externes peuvent nécessiter une revue complémentaire. Une demande examinée ne prouve pas un effacement réalisé.',
        },
        'Mon compte':{'Nom':account.get('name'), 'Adresse e-mail':account.get('email'),
                     'Rôle':ROLE_LABELS.get(account.get('role'),'Rôle non reconnu'),
                     **telegram_fields,
                     'Références techniques':{'Identifiant du compte':account.get('id'),'Code du rôle':account.get('role')}},
        'Résumé':{'Nombre d’événements':len(events),'Nombre de demandes de confidentialité':len(requests),
                  'Nombre de tickets':len(tickets),'Nombre d’invitations':len(invitations)},
        'Historique de mon compte':events, 'Mes demandes de confidentialité':requests,
        'Mes tickets':tickets, 'Mes invitations':invitations,
    }


def _html_value(value):
    if isinstance(value,dict):
        return '<dl>'+''.join('<dt>'+escape(str(key))+'</dt><dd>'+_html_value(item)+'</dd>' for key,item in value.items())+'</dl>'
    if isinstance(value,list):
        if not value:
            return '<span class="empty">Aucun élément enregistré.</span>'
        return '<ol>'+''.join('<li>'+_html_value(item)+'</li>' for item in value)+'</ol>'
    if value is None:
        return 'Non renseigné'
    return escape(str(value),quote=True)


def _html_record(record):
    parts = []
    for key,value in record.items():
        if key=='Références techniques':
            parts.append('<details><summary>Références techniques</summary>'+_html_value(value)+'</details>')
        else:
            parts.append('<div class="field"><strong>'+escape(key)+'</strong><div>'+_html_value(value)+'</div></div>')
    return ''.join(parts)


def render_personal_export(document):
    """Standalone readable document: escaped data, local styling, no JavaScript/network."""
    metadata = document['Informations sur l’export']
    empty = {'Historique de mon compte':'Aucun événement enregistré.',
             'Mes demandes de confidentialité':'Aucune demande de confidentialité enregistrée.',
             'Mes tickets':'Aucun ticket enregistré.', 'Mes invitations':'Aucune invitation enregistrée.'}
    sections = []
    for title,value in document.items():
        if title=='Informations sur l’export':
            continue
        if isinstance(value,list):
            body = ''.join('<article>'+_html_record(record)+'</article>' for record in value)
            if not value:
                body = '<p class="empty">'+empty[title]+'</p>'
        else:
            body = '<article>'+_html_record(value)+'</article>'
        sections.append('<section><h2>'+escape(title)+'</h2>'+body+'</section>')
    return '''<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Mes données personnelles — MaintiDoc</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f6f9;color:#19334a;font:16px/1.6 system-ui,sans-serif}
main{max-width:940px;margin:35px auto;padding:30px}h1{font-size:32px;line-height:1.2}h2{font-size:22px;margin-top:30px}
.subtitle,.empty{color:#536a7c}article{background:white;border:1px solid #d6e1e8;border-radius:10px;padding:20px;margin:12px 0}
.field{margin-bottom:12px}.field>strong{color:#38566c}.field div,dd{white-space:pre-wrap;overflow-wrap:anywhere}
details{border-top:1px solid #d6e1e8;padding-top:12px;color:#536a7c}summary{cursor:pointer;font-weight:600}
dt{font-weight:600}dd{margin:0 0 10px}footer{margin-top:30px;padding:18px;background:#e5eef4;border-radius:10px}
@media(max-width:600px){main{margin:0;padding:18px}article{padding:15px}}
@media print{body{background:white}main{max-width:none;margin:0;padding:0}article{break-inside:avoid}details{display:block}}
</style></head><body><main><header><h1>Mes données personnelles</h1><p class="subtitle">MaintiDoc · Export lisible en français</p>
<p>Généré le '''+escape(str(metadata['Généré le']))+' · Fuseau horaire : '+escape(str(metadata['Fuseau horaire']))+'</p></header>'+''.join(sections)+'''<footer><strong>Portée de cet export</strong><p>'''+escape(str(metadata['Portée']))+'</p><p>'+escape(str(metadata['Limites']))+'</p></footer></main></body></html>'
