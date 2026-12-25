"""Telegram private-chat adapter for the authenticated MaintiDoc workflow."""
from pathlib import Path
import os
import re
import time
from uuid import uuid4

import httpx

from .config import DATA_ROOT, PROJECT_ROOT
from .contracts import QuestionRequest
from .identity import IdentityError, IdentityStore, token_hash
from .auth_boundary import authenticated_user, principal_context
from .maintenance_contracts import TicketDraft, TicketReview
from .maintenance_store import MaintenanceStore, ADMIN_TICKETS_PAGE_SIZE
from .photo_alarm import equipment_key
from .telegram_identity import linked_session, redeem_code, unlink
from .workflow_contracts import ClarificationReply, WorkflowLimits


class TelegramError(RuntimeError):
    pass


class TelegramAPI:
    def __init__(self, token):
        if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token):
            raise TelegramError('TELEGRAM_BOT_TOKEN invalide.')
        self.token = token
        self.client = httpx.Client(timeout=40, trust_env=False)

    def call(self, method, **params):
        try:
            response = self.client.post(f'https://api.telegram.org/bot{self.token}/{method}', json=params)
            response.raise_for_status()
            payload = response.json()
            if not payload.get('ok'):
                raise TelegramError('Telegram a refusé la requête.')
            return payload['result']
        except (httpx.HTTPError, ValueError, KeyError):
            raise TelegramError('Service Telegram indisponible.') from None

    def send(self, chat_id, text, buttons=None):
        # Telegram counts UTF-16 units. 1800 Unicode characters fit even with surrogate pairs.
        chunks = [text[i:i+1800] for i in range(0, len(text), 1800)] or ['Aucune réponse.']
        for index, chunk in enumerate(chunks):
            options = {'reply_markup': {'inline_keyboard': [buttons]}} if buttons and index == len(chunks)-1 else {}
            self.call('sendMessage', chat_id=chat_id, text=chunk, protect_content=True, **options)

    def download(self, file, limit):
        if file.get('file_size', 0) > limit:
            raise ValueError('Fichier trop volumineux.')
        info = self.call('getFile', file_id=file['file_id'])
        path = info['file_path']
        if not re.fullmatch(r'[A-Za-z0-9_./-]+', path) or '..' in path or path.startswith('/'):
            raise TelegramError('Fichier Telegram invalide.')
        if info.get('file_size', 0) > limit:
            raise ValueError('Fichier trop volumineux.')
        data = bytearray()
        try:
            with self.client.stream('GET', f'https://api.telegram.org/file/bot{self.token}/{path}') as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > limit:
                        raise ValueError('Fichier trop volumineux.')
        except httpx.HTTPError:
            raise TelegramError('Téléchargement indisponible.') from None
        return bytes(data)

    def voice(self, chat_id, wav):
        from io import BytesIO
        import av
        output = BytesIO()
        try:
            with av.open(BytesIO(wav), format='wav') as source, av.open(output, mode='w', format='mp3') as target:
                stream = target.add_stream('libmp3lame', rate=24000)
                stream.layout = 'mono'
                for frame in source.decode(audio=0):
                    for packet in stream.encode(frame):
                        target.mux(packet)
                for packet in stream.encode():
                    target.mux(packet)
            response = self.client.post(f'https://api.telegram.org/bot{self.token}/sendVoice',
                data={'chat_id': str(chat_id), 'protect_content': 'true'},
                files={'voice': ('maintidoc.mp3', output.getvalue(), 'audio/mpeg')})
            response.raise_for_status()
            if not response.json().get('ok'):
                raise TelegramError('Réponse audio indisponible.')
        except (httpx.HTTPError, ValueError, av.FFmpegError):
            raise TelegramError('Réponse audio indisponible.') from None


def record_text(record):
    closure = record.closure
    return (f'{record.record_id} · {record.equipment_id} · {record.status}\n{record.title}\n{record.description}'
            + (f'\nClôturé par {closure.closed_by}\nMotif : {closure.reason}' if closure else ''))


class TelegramBot:
    def __init__(self, api, secret, data_root=DATA_ROOT, *, maintenance_path=None, flow_factory=None):
        self.api, self.secret = api, secret
        self.data_root = Path(data_root)
        self.identity_path = self.data_root / 'identity.sqlite3'
        self.maintenance_path = Path(maintenance_path or os.environ.get('MAINTIDOC_MAINTENANCE_DB', self.data_root/'maintenance-demo.sqlite3'))
        self.flow_factory = flow_factory or self._flow
        # Closure confirmations are intentionally invalidated on process restart.
        self.closures = {}

    def _flow(self):
        from .workflow import ControlledWorkflow
        return ControlledWorkflow(self.data_root, self.data_root/'workflow', maintenance_path=self.maintenance_path,
                                  limits=WorkflowLimits(seconds=180))

    def _send(self, chat, principal, text, buttons=None):
        authenticated_user(principal)
        self.api.send(chat, text, buttons)

    def _help(self, role):
        common = '/help — commandes\n/logout — révoquer la session\n/tickets open|closed [équipement] [page]\n/web — interface complète'
        if role == 'admin':
            return common + '\n/equipment — équipements autorisés\nAdministration et confidentialité : /web'
        result = common + '\n/ask question — nouvelle question\n/equipement — choisir un modèle autorisé\n/equipement MODÈLE — sélectionner le modèle\n/detail ÉQUIPEMENT | TICKET\nEnvoyez aussi une photo ou un message vocal.'
        if role == 'user':
            return result + '\n/ticket description — préparer un ticket\nApprouvez ou refusez via les boutons du brouillon. \n/cancel — annuler la demande.'
        result += '\n/reply ÉQUIPEMENT | TICKET | message\n/close ÉQUIPEMENT | TICKET | motif'
        if role == 'supervisor':
            result += '\n/technicians ÉQUIPEMENT\n/assign ÉQUIPEMENT | TICKET | ID technicien'
        return result

    def handle(self, update):
        callback = update.get('callback_query')
        message = callback.get('message', {}) if callback else update.get('message', {})
        sender = callback.get('from', {}) if callback else message.get('from', {})
        chat = message.get('chat', {})
        if chat.get('type') != 'private' or chat.get('id') != sender.get('id') or not isinstance(chat.get('id'), int) or sender.get('is_bot'):
            return
        chat_id = chat['id']
        text = message.get('text', '').strip() if not callback else ''
        command, _, arg = text.partition(' ')
        command = command.lower()
        url = os.environ.get('MAINTIDOC_PUBLIC_URL', os.environ.get('MAINTIDOC_PUBLIC_BASE_URL', 'http://localhost:18501'))
        if command in {'/equipement', '/équipement'}:
            command = '/equipment'
        try:
            if callback:
                self.api.call('answerCallbackQuery', callback_query_id=callback['id'])
            with IdentityStore(self.identity_path) as store:
                if command == '/start' and arg:
                    try:
                        session = redeem_code(store, chat_id, arg.strip(), self.secret)
                    except IdentityError:
                        self.api.send(chat_id, 'Code invalide, expiré ou déjà utilisé. Sur le Mac, ouvrez '+url+
                                      ' → Mon compte → Telegram. Générez un nouveau code et envoyez la commande complète ici sous cinq minutes.')
                        return
                    principal = store.principal(session)
                    user = authenticated_user(principal)
                    self._send(chat_id, principal, 'Compte associé pour une heure.\n'+self._help(user['role']))
                    return
                if command == '/start':
                    self.api.send(chat_id, 'Sur le Mac, ouvrez '+url+' → Mon compte → Telegram, générez un code et envoyez la commande affichée ici sous cinq minutes.')
                    return
                try:
                    session, link = linked_session(store, chat_id, self.secret)
                except IdentityError:
                    if command == '/logout':
                        self.closures.pop(chat_id, None)
                        self.api.send(chat_id, 'Aucune session Telegram active à déconnecter.')
                    else:
                        self.api.send(chat_id, 'Compte inaccessible ou session expirée. Sur le Mac, ouvrez '+url+
                                      ' → Mon compte → Telegram et générez un nouveau code. La session dure une heure.')
                    return
                principal = store.principal(session)
                # Logout remains available even for a privacy-restricted account.
                if command == '/logout':
                    unlink(store, session)
                    self.closures.pop(chat_id, None)
                    self.api.send(chat_id, 'Session Telegram révoquée.')
                    return
                user = authenticated_user(principal)
                role = user['role']
                if callback:
                    self._callback(store, link, principal, role, callback.get('data', ''))
                elif command == '/help':
                    self._send(chat_id, principal, self._help(role))
                elif command == '/web':
                    self._send(chat_id, principal, 'Interface MaintiDoc : '+url+'\nConnectez-vous avec votre compte. Les appels audio/vidéo en direct sont disponibles dans l’interface web.')
                elif command == '/equipment':
                    self._equipment(store, link, principal, role, arg)
                elif command in {'/tickets','/detail','/technicians','/assign','/reply','/close'}:
                    self._maintenance(store, link, principal, role, command, arg)
                elif role == 'admin':
                    self._send(chat_id, principal, 'Utilisez /tickets, /help ou /web pour l’administration.')
                elif command.startswith('/') and command not in {'/ask','/ticket','/newticket','/cancel'}:
                    self._send(chat_id, principal, 'Commande inconnue. Utilisez /help.')
                else:
                    self._question(store, link, principal, role, message, command, arg)
        except IdentityError:
            self.api.send(chat_id, 'Compte inaccessible. Associez à nouveau votre compte depuis MaintiDoc ou consultez Confidentialité.')
        except ValueError:
            self.api.send(chat_id, 'Demande invalide ou non autorisée. Vérifiez les paramètres avec /help.')
        except TelegramError:
            raise
        except Exception:
            # Never log request content, credentials or provider URLs.
            self.api.send(chat_id, 'Traitement indisponible. Réessayez ou consultez MaintiDoc.')

    def _equipment_options(self, principal, role):
        from .storage import Store
        options = set()
        if role != 'admin' and (self.data_root / 'catalog.sqlite3').is_file():
            with principal_context(principal), Store(self.data_root, catalog_only=True) as catalog:
                options.update(build['equipment_family'] for build in catalog.authorized_builds(principal.groups))
        if role == 'admin':
            with MaintenanceStore(self.maintenance_path) as maintenance:
                options.update(maintenance.administration_equipment(principal))
        elif role in {'technician', 'supervisor'}:
            with MaintenanceStore(self.maintenance_path) as maintenance:
                options.update(maintenance.ticket_equipment(principal))
        return sorted(options)

    @staticmethod
    def _equipment_needed(state):
        question = (state.get('response') or {}).get('clarification_question') or ''
        return (state.get('execution') == 'waiting_for_clarification'
                and question.startswith(('Quel est le modèle exact de l’équipement',
                                         'Quel est l’identifiant confirmé de l’équipement')))

    @staticmethod
    def _equipment_buttons(options):
        return [{'text': model, 'callback_data': 'equipment:' + model} for model in options
                if len(('equipment:' + model).encode()) <= 64][:8]

    def _equipment(self, store, link, principal, role, arg):
        chat = link['chat_id']
        options = self._equipment_options(principal, role)
        if not arg.strip() or role == 'admin':
            if role == 'admin':
                return self._send(chat, principal, 'Équipements autorisés :\n' + ('\n'.join(options) or 'Aucun.'))
            text = 'Modèle courant : ' + (link['equipment'] or 'non sélectionné')
            text += '\nChoisissez un modèle ou utilisez /equipement MODÈLE.\n' + ('\n'.join(options) or 'Aucun modèle accessible.')
            return self._send(chat, principal, text, self._equipment_buttons(options))
        selected = next((model for model in options if equipment_key(model) == equipment_key(arg)), None)
        if not selected:
            return self._send(chat, principal, 'Modèle inconnu ou non autorisé. Choisissez un modèle accessible avec /equipement.', self._equipment_buttons(options))
        store.db.execute('UPDATE telegram_links SET equipment=? WHERE chat_id=? AND session_hash=?',
                         (selected, chat, link['session_hash']))
        if link['run_id']:
            with self.flow_factory() as flow:
                try:
                    state = flow.view(link['run_id'], principal)
                except ValueError:
                    state = {}
                if self._equipment_needed(state):
                    state = flow.resume(link['run_id'], principal, ClarificationReply(equipment=selected))
                    return self._result(chat, principal, state)
        return self._send(chat, principal, 'Modèle sélectionné : ' + selected)

    def _maintenance(self, store, link, principal, role, command, arg):
        chat = link['chat_id']
        with MaintenanceStore(self.maintenance_path) as maintenance:
            if command == '/tickets':
                args = arg.split()
                closed = bool(args and args[0] == 'closed')
                if args and args[0] not in {'open','closed'}:
                    raise ValueError('Invalid status')
                if role == 'user':
                    page = int(args[1]) if len(args)>1 else 1
                    if not 1 <= page <= 10000:
                        raise ValueError('Invalid page')
                    result = maintenance.list_own_tickets(principal,closed=closed,offset=(page-1)*8)
                else:
                    equipment = args[1] if len(args)>1 else link['equipment']
                    if not equipment:
                        return self._send(chat, principal, 'Indiquez un équipement avec /equipment puis /tickets open ÉQUIPEMENT.')
                    page = int(args[2]) if len(args)>2 else 1
                    if not 1 <= page <= 10000:
                        raise ValueError('Invalid page')
                    if role == 'admin':
                        result = maintenance.administration_tickets(principal,equipment,closed=closed,offset=(page-1)*ADMIN_TICKETS_PAGE_SIZE)
                    else:
                        result = maintenance.list_records(principal,equipment,'ticket',8,(page-1)*8,str(uuid4()),closed=closed)
                response = '\n\n'.join(record_text(item) for item in result.records) or 'Aucun ticket accessible.'
                if result.next_offset is not None:
                    response += f'\nPage suivante : {page+1}'
                return self._send(chat, principal, response)
            if command == '/technicians':
                people = maintenance.ticket_assignment_technicians(principal,arg)
                return self._send(chat, principal, '\n'.join(f"{p['name']} · {p['id']}" for p in people) or 'Aucun technicien habilité.')
            fields = [value.strip() for value in arg.split('|',2)]
            if command == '/detail' and len(fields)==2:
                detail = maintenance.ticket_detail(principal,*fields)
                ticket = detail['ticket']
                lines = [ticket['title'],ticket['description'],ticket['status']]
                if ticket.get('closure'):
                    lines.extend([ticket['closure']['closed_by'],ticket['closure']['reason']])
                lines.extend(f"{m['timestamp']} · {m['text']}" for m in detail['messages'])
                return self._send(chat,principal,'\n'.join(lines))
            if len(fields)!=3 or not all(fields):
                raise ValueError('Invalid parameters')
            if command == '/assign':
                maintenance.assign_ticket(principal,*fields)
                return self._send(chat,principal,'Ticket affecté.')
            if command == '/reply':
                maintenance.add_message(principal,*fields)
                return self._send(chat,principal,'Réponse enregistrée.')
            if command == '/close':
                equipment, ticket, reason = fields
                detail = maintenance.ticket_detail(principal,equipment,ticket)
                if role not in {'technician','supervisor'} or detail['ticket']['status']!='open' or len(reason)>500:
                    raise ValueError('Invalid closure')
                key = uuid4().hex
                self.closures[chat] = (key, link['session_hash'], equipment, ticket, reason, time.monotonic()+300)
                return self._send(chat,principal,f'Clôturer {ticket} ?\nMotif : {reason}',[
                    {'text':'Confirmer','callback_data':'close:'+key}, {'text':'Annuler','callback_data':'cancelclose:'+key}])
            raise ValueError('Invalid command')

    def _question(self, store, link, principal, role, message, command, arg):
        chat = link['chat_id']
        photo = None
        voice = bool(message.get('voice'))
        question = arg if command in {'/ask','/ticket','/newticket'} else message.get('text','')
        if command in {'/ticket','/newticket'}:
            if role != 'user' or len(arg.strip()) < 3:
                raise ValueError('Invalid ticket request')
            question = 'Créer un brouillon de ticket de maintenance : '+arg
        if message.get('photo'):
            photo = self.api.download(message['photo'][-1],5*1024*1024)
            question = message.get('caption') or 'Que signifie le panneau sur cette photo ?'
        elif voice:
            from .voice import normalize_audio, transcribe_audio, MAX_AUDIO_MB, MAX_AUDIO_SECONDS
            if message['voice'].get('duration',0) > MAX_AUDIO_SECONDS:
                raise ValueError('Audio too long')
            raw = self.api.download(message['voice'],MAX_AUDIO_MB*1024*1024)
            question = transcribe_audio(normalize_audio(raw,'voice.ogg'),self.data_root)
        run_id = link['run_id']
        with self.flow_factory() as flow:
            if command == '/cancel':
                if run_id:
                    flow.cancel(run_id,principal)
                    store.db.execute('UPDATE telegram_links SET run_id=NULL WHERE chat_id=? AND session_hash=?',(chat,link['session_hash']))
                return self._send(chat,principal,'Demande annulée.')
            if run_id and not photo and command not in {'/ask','/ticket','/newticket'}:
                try:
                    previous = flow.view(run_id,principal)
                except ValueError:
                    previous = {}
                if self._equipment_needed(previous):
                    options = self._equipment_options(principal, role)
                    selected = next((model for model in options if equipment_key(model) == equipment_key(question)), None)
                    if not selected:
                        return self._result(chat, principal, previous, voice)
                    store.db.execute('UPDATE telegram_links SET equipment=? WHERE chat_id=? AND session_hash=?',
                                     (selected, chat, link['session_hash']))
                    state = flow.resume(run_id, principal, ClarificationReply(equipment=selected))
                    return self._result(chat, principal, state, voice)
                if previous.get('execution') == 'waiting_for_clarification':
                    state = flow.resume(run_id,principal,ClarificationReply(equipment=link['equipment'],details=question))
                    return self._result(chat,principal,state,voice)
            request = QuestionRequest(question=question, equipment=link['equipment'], groups=principal.groups, photo=photo,
                                      vision_model='maintidoc-qwen3-vl:2b' if photo else None)
            run_id = str(uuid4())
            store.db.execute('UPDATE telegram_links SET run_id=? WHERE chat_id=? AND session_hash=?',(run_id,chat,link['session_hash']))
            state = flow.start(request,principal,run_id=run_id)
            return self._result(chat,principal,state,voice)

    def _result(self, chat, principal, state, voice=False):
        response = state.get('response') or {}
        text = response.get('answer') or response.get('clarification_question') or 'Demande terminée.'
        if response.get('clarification_question') and response['clarification_question'] not in text:
            text += '\n'+response['clarification_question']
        sources = list(dict.fromkeys(f"{c['document_id']} · page {c['page']}" for c in response.get('citations',[])))
        if sources:
            text += '\n\nSources\n'+'\n'.join(sources)
        for page in (state.get('maintenance_records') or {}).values():
            from .maintenance_contracts import MaintenanceRecord
            text += '\n\n'+'\n\n'.join(record_text(MaintenanceRecord.model_validate(r)) for r in page['records'])
        outcome = state.get('ticket_outcome') or {}
        if outcome.get('status') == 'created':
            text += '\nTicket créé : '+outcome['receipt']['record_id']
        elif outcome.get('status') == 'rejected':
            text += '\nBrouillon refusé.'
        buttons = None
        run = state['run_id']
        execution = state.get('execution')
        if self._equipment_needed(state):
            role = authenticated_user(principal)['role']
            options = self._equipment_options(principal, role)
            text = 'Quel est le modèle exact de l’équipement ?\nChoisissez un modèle ou envoyez son nom (ou /equipement MODÈLE).\n' + ('\n'.join(options) or 'Aucun modèle accessible.')
            buttons = self._equipment_buttons(options)
        elif execution == 'waiting_for_approval':
            draft = TicketDraft.model_validate(state['ticket_draft'])
            text += f'\n\nBrouillon · {draft.equipment_id}\n{draft.title}\n{draft.description}'
            if draft.uncertainties:
                text += '\n'+'\n'.join(draft.uncertainties)
            buttons = [{'text':label,'callback_data':f'{action}:{run}:{draft.revision}'} for label,action in [('Approuver','approve'),('Refuser','reject')]]
        elif execution in {'waiting_for_recurrence','waiting_for_ticket_comparison'}:
            kind = 'recur' if execution=='waiting_for_recurrence' else 'distinct'
            buttons = [{'text':label,'callback_data':f'{kind}:{run}:{value}'} for label,value in [('Confirmer','1'),('Annuler','0')]]
        self._send(chat,principal,text,buttons)
        if voice and response.get('answer') and response.get('status')=='answered':
            from .voice import synthesize_answer, VoiceError
            try:
                wav = synthesize_answer(response['answer'],self.data_root)
                authenticated_user(principal)
                self.api.voice(chat,wav)
            except (VoiceError, TelegramError):
                self._send(chat,principal,'Synthèse vocale temporairement indisponible.')

    def _callback(self, store, link, principal, role, data):
        chat = link['chat_id']
        parts = data.split(':')
        if data.startswith('equipment:') and role != 'admin':
            return self._equipment(store, link, principal, role, data.partition(':')[2])
        if len(parts)==2 and parts[0] in {'close','cancelclose'}:
            pending = self.closures.get(chat)
            if not pending or pending[:2]!=(parts[1],link['session_hash']) or pending[-1]<time.monotonic():
                raise ValueError('Expired confirmation')
            self.closures.pop(chat)
            if parts[0]=='cancelclose':
                return self._send(chat,principal,'Clôture annulée.')
            from .maintenance_client import call_maintenance
            _,_,equipment,ticket,reason,_ = pending
            request_id = str(uuid4())
            with MaintenanceStore(self.maintenance_path) as maintenance:
                approval = maintenance.approve_ticket_closure(principal,request_id,equipment,ticket,reason)
            result = call_maintenance(self.maintenance_path,principal,request_id,'close_ticket',
                {'record_id':ticket,'approval_ref':approval},time.monotonic()+8)
            if not result.get('receipt'):
                raise ValueError('Closure unsuccessful')
            return self._send(chat,principal,'Ticket clôturé : '+ticket)
        if role!='user' or len(parts)!=3 or parts[1]!=link['run_id']:
            raise ValueError('Invalid confirmation')
        action,run,value = parts
        with self.flow_factory() as flow:
            if action in {'approve','reject'}:
                state = flow.view(run,principal)
                if state.get('execution')!='waiting_for_approval':
                    raise ValueError('No pending draft')
                draft = TicketDraft.model_validate(state['ticket_draft'])
                if str(draft.revision)!=value:
                    raise ValueError('Stale draft')
                decision = TicketReview(decision=action,revision=draft.revision,digest=draft.digest(),
                                        reason='Refus explicite via Telegram' if action=='reject' else None)
                state = flow.review_ticket(run,principal,decision)
            elif action in {'recur','distinct'} and value in {'0','1'}:
                choice = flow.confirm_recurrence if action=='recur' else flow.confirm_distinct_problem
                state = choice(run,principal,value=='1')
            else:
                raise ValueError('Invalid confirmation')
            self._result(chat,principal,state)


def main():
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT/'.env',override=False)
    token = os.environ.get('TELEGRAM_BOT_TOKEN','')
    if not token:
        raise SystemExit('Configurez TELEGRAM_BOT_TOKEN avant le démarrage.')
    os.environ['MAINTIDOC_IDENTITY_DB'] = str(DATA_ROOT/'identity.sqlite3')
    api = TelegramAPI(token)
    bot = TelegramBot(api,token)
    bot_hash = token_hash(token)
    with IdentityStore(bot.identity_path) as identities:
        row = identities.db.execute('SELECT next_update FROM telegram_poll_cursor WHERE bot_hash=?',(bot_hash,)).fetchone()
    offset = row[0] if row else 0
    print('MaintiDoc Telegram prêt (conversations privées).',flush=True)
    try:
        while True:
            try:
                for update in api.call('getUpdates',offset=offset,timeout=25,allowed_updates=['message','callback_query']):
                    # Claim before handling so a restart cannot replay a user mutation.
                    with IdentityStore(bot.identity_path) as identities, identities.transaction():
                        row = identities.db.execute('SELECT next_update FROM telegram_poll_cursor WHERE bot_hash=?',(bot_hash,)).fetchone()
                        offset = max(update['update_id']+1, row[0] if row else 0)
                        if row and update['update_id'] < row[0]:
                            continue
                        identities.db.execute('INSERT OR REPLACE INTO telegram_poll_cursor VALUES(?,?)',(bot_hash,offset))
                    bot.handle(update)
            except TelegramError:
                print('Telegram indisponible, nouvelle tentative dans cinq secondes.',flush=True)
                time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        api.client.close()


if __name__ == '__main__':
    main()
