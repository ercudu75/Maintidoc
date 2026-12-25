"""French adapter for Phase 2 hybrid retrieval and evidence-checked answers."""
from __future__ import annotations
import json
import os
from hashlib import sha256
import streamlit as st
from .cloud_text import CLOUD_KEY_NAMES, OCR_SPACE_KEY, configured_cloud_keys, is_cloud_demo
from .config import DATA_ROOT,MODEL_LOCK,OLLAMA_MODEL,load_manifest
from .contracts import QuestionRequest
from .embeddings import LocalEncoders
from .ranking import RankingModels
from .retrieval import RetrievalEngine
from .answering import answer_request
from .progress import StageProgress, mark_stage
from .progress_ui import STAGE_LABELS, show_stage_progress
from .protected_ui import document_download_check, inline_preview, private_download
from .provider_policy import REVIEWED_TECHNICAL_PHOTO, provider_allowed
from .service import ingest
from .storage import Store
from .voice_ui import render_spoken_answer, render_voice_question
from .gemini_live_ui import LIVE_MODE, render_live_call


@st.cache_resource
def library(data_dir: str):
    from pathlib import Path
    return Store(Path(data_dir))


@st.cache_resource
def encoders():
    return LocalEncoders(MODEL_LOCK)


@st.cache_resource
def ranking_models():
    return RankingModels()


@st.cache_resource
def engine(data_dir: str):
    return RetrievalEngine(library(data_dir),encoders(),ranking_models())


def invalidate_results(state,current_fingerprint):
    """Bind both retrieved evidence and answers to question/photo/model/source scope."""
    if state.get('request_fingerprint')!=current_fingerprint:
        state.pop('prepared',None);state.pop('answer',None)
        state.pop('manual_search_steps', None)
        state.pop('manual_answer_steps', None)
        state.pop('voice_playback', None)
        state['request_fingerprint']=current_fingerprint


def _vision_option(authenticated):
    cloud_option = 'Gemini 3.5 Flash-Lite → Qwen3-VL local'
    inspector = st.radio('Analyse de l’image', ['Qwen3-VL local', cloud_option], key='vision_provider')
    if inspector != cloud_option:
        return False
    if authenticated and not provider_allowed('Gemini', category=REVIEWED_TECHNICAL_PHOTO, organizational=True):
        st.info('L’envoi de photos à Gemini attend l’autorisation du prestataire. Qwen3-VL local sera utilisé.')
        return False
    if authenticated and not configured_cloud_keys().get('GEMINI_API_KEY'):
        st.info('La clé Gemini du serveur manque. Qwen3-VL local sera utilisé.')
        return False
    st.caption('Si l’analyse visuelle est nécessaire, Gemini est essayé en premier. '
               'Qwen3-VL prend le relais si Gemini est indisponible ou atteint son quota.')
    return True


def main():
    st.set_page_config(page_title='MaintiDoc | Recherche SAN',page_icon='🗂️',layout='wide')
    from .auth_boundary import CURRENT_PRINCIPAL, authenticated_user
    from .identity import IdentityError
    principal = CURRENT_PRINCIPAL.get()
    try:
        if principal is None or not authenticated_user(principal):
            raise IdentityError('Connexion requise.')
        if principal.session_id != st.session_state.get('auth_session'):
            raise IdentityError('Connexion requise.')
    except IdentityError:
        st.error('Connexion requise.')
        return
    _render(principal=principal)


def _render(*, principal=None, offline_demo=False):
    """Internal renderer. Offline UI fixtures call it without a web principal."""
    if principal is None and (not offline_demo or os.environ.get('MAINTIDOC_IDENTITY_DB')):
        st.error('Connexion requise.')
        return
    st.title('MaintiDoc · Assistant documentaire SAN')
    from .auth_boundary import authenticated_user
    user = authenticated_user(principal) if principal else None
    st.caption('Recherche documentaire et signalement de problèmes · corpus fictif'
               if not user or user['role'] == 'user' else 'Consultation du manuel de maintenance · corpus fictif')
    groups = principal.groups if principal else ['san-demo']
    authenticated = principal is not None
    if authenticated:
        if not all(provider_allowed(provider) for provider in ('Groq','Gemini','OCR.space')):
            st.caption('Les prestataires sans décision de mise en service sont bloqués. Le traitement utilise alors les modèles locaux.')
    try:
        store=library(str(DATA_ROOT));manifest=load_manifest()
    except Exception:
        st.error('Bibliothèque indisponible.')
        return
    with st.sidebar:
        st.header('Bibliothèque locale')
        st.caption('Apple Silicon · 16 Go · un traitement lourd à la fois')
        st.info('Préparer les modèles/OCR : uv run maintidoc provision --phase2')
        if st.button('Indexer le corpus autorisé', disabled=authenticated) and not authenticated:
            try:
                with st.spinner('Ingestion versionnée et OCR si nécessaire…'):
                    results=[ingest(store,spec,encoders()) for spec in manifest]
                encoders().release()
                st.success('Corpus indexé. Les imports identiques sont réutilisés.')
                st.json(results)
            except Exception as exc:
                st.error(str(exc))
        mode=st.radio('Mode de réponse',['Texte','Vision'])
        selected_model=OLLAMA_MODEL
        model=st.text_input('Modèle de réponse Ollama',selected_model,key=f'model_{mode}',
                            help='Ce modèle rédige et vérifie la réponse en local. Il sert aussi de secours au mode cloud.')
        if mode == 'Vision':
            st.caption('La photo est inspectée séparément. Tesseract lit les codes affichés sur les panneaux.')
            if model.strip() == 'maintidoc-qwen3-vl:2b':
                st.warning('Choisissez un modèle texte pour rédiger la réponse. Le modèle Vision sera appelé automatiquement pour la photo.')
        else:
            st.caption(f'Modèle par défaut pour les réponses documentaires : {OLLAMA_MODEL}.')
        rerank=st.checkbox('Activer le reranker expérimental',value=False)
        st.caption('Désactivé par défaut : le premier benchmark a relevé une régression de classement.')
    active = store.authorized_inventory(groups)
    if not active:
        st.info('Aucun document actif accessible. Préparez les modèles puis indexez le corpus autorisé.')
        return
    choice=st.selectbox('Document indexé',active,format_func=lambda row:f"{row['document_id']} · révision {row['revision']}")
    document_id,build_id=choice['document_id'],choice['build_id']
    st.caption(f"Index : {build_id} · SHA-256 : {choice['source_hash'][:16]}")
    scope = store.scope_token(groups,[document_id])
    download_check = document_download_check(DATA_ROOT, [document_id], scope)
    with st.expander('Inventaire et provenance'):
        st.json(choice.get('extraction_report',{}))
        st.dataframe([{'id':e['id'],'page':e['page'],'type':e['type'],'méthode':e.get('extraction_method')}
                      for e in store.elements(build_id)],hide_index=True)
        private_download('Télécharger le PDF original',store.asset_path(build_id,'original.pdf').read_bytes(),
                         f'{document_id}.pdf','application/pdf',identity_path=DATA_ROOT/'identity.sqlite3',
                         check=download_check)
    input_modes = ['Texte', 'Message vocal']
    if authenticated:
        input_modes.append(LIVE_MODE)
    input_mode = st.radio('Saisie de la question', input_modes, horizontal=True)
    voice_mode = input_mode != 'Texte'
    if input_mode != 'Message vocal':
        for key in ('voice_recording', 'voice_transcript', 'voice_confirmed'):
            st.session_state.pop(key, None)
    if input_mode == LIVE_MODE:
        if is_cloud_demo(choice):
            render_live_call(DATA_ROOT)
        else:
            st.info('Choisissez le manuel SAN de démonstration pour démarrer un appel audio.')
        return
    if voice_mode:
        question = render_voice_question(DATA_ROOT)
    else:
        question = st.text_area('Question','Que signifie le code AL-01 ?')
    equipment=st.text_input('Équipement confirmé (facultatif)','SAN-LAB-2000')
    upload=st.file_uploader('Photo facultative (PNG/JPEG/WebP, 5 Mo maximum)',type=['png','jpg','jpeg','webp'],max_upload_size=5)
    st.caption('Les photos sont des observations temporaires ; elles ne sont pas ajoutées au corpus.')
    if upload and mode == 'Texte':
        st.info('Pour analyser la photo, sélectionnez Vision dans la barre latérale avant de lancer la demande.')
    controlled_mode = 'Orchestration contrôlée'
    workflow_mode = controlled_mode if voice_mode else st.radio(
        'Parcours', [controlled_mode, 'Recherche manuelle (phase 2)'], horizontal=True)
    if question is None:
        invalidate_results(st.session_state, 'voice-transcript-pending')
        return
    cloud_text, cloud_vision, cloud_ocr, cloud_keys = False, False, False, {}
    if not voice_mode and workflow_mode == controlled_mode and (mode == 'Vision' or not upload) and is_cloud_demo(choice):
        with st.sidebar:
            if mode == 'Vision':
                cloud_vision = _vision_option(authenticated)
                if not authenticated:
                    cloud_ocr = st.toggle('OCR.space si la lecture locale est incomplète', key='cloud_ocr')
                    if cloud_ocr:
                        st.caption('Pour lire un code affiché, Tesseract traite d’abord la photo sur ce Mac. '
                                   'OCR.space reçoit la photo si des informations manquent après cette lecture.')
            cloud_text = st.toggle('Essayer Groq → Gemini → Ollama', key='cloud_text')
            if cloud_text:
                st.caption('La question et les extraits sélectionnés du manuel fictif peuvent être envoyés à Groq ou à Gemini.')
                if mode == 'Vision':
                    st.caption('MaintiDoc affiche les observations visuelles non confirmées à part de la réponse documentaire.')
                st.caption('Essayez « Que signifie HBA ? » pour mesurer la rédaction et la vérification.')
            if cloud_text or cloud_vision or cloud_ocr:
                configured_keys = configured_cloud_keys()
                providers = dict(zip(CLOUD_KEY_NAMES, ('Groq', 'Gemini'), strict=True)) if cloud_text else {}
                if cloud_vision and not authenticated:
                    providers['GEMINI_API_KEY'] = 'Gemini'
                if cloud_ocr:
                    providers[OCR_SPACE_KEY] = 'OCR.space'
                for name, provider in providers.items():
                    if name in configured_keys:
                        st.caption(f'Clé {provider} chargée automatiquement.')
                    else:
                        value = st.text_input(f'Clé API {provider}', type='password', key=f'trial_{name}', max_chars=512)
                        if value.strip():
                            cloud_keys[name] = value.strip()
                if cloud_vision and not authenticated and 'GEMINI_API_KEY' not in (cloud_keys | configured_keys):
                    st.info('Ajoutez la clé Gemini au fichier .env ou saisissez-la pour cette session. Qwen3-VL est utilisé en attendant.')
                elif cloud_text and not any(name in (cloud_keys | configured_keys) for name in CLOUD_KEY_NAMES):
                    st.info('Ajoutez une clé au fichier .env du projet ou saisissez-la pour cette session. Ollama est utilisé en attendant.')
                if cloud_ocr and OCR_SPACE_KEY not in (cloud_keys | configured_keys):
                    st.info('Ajoutez OCR_SPACE_API_KEY au fichier .env ou saisissez la clé pour cette session.')
    try:
        request=QuestionRequest(question=question,equipment=equipment.strip() or None,document_ids=[document_id],groups=groups,
                                photo=upload.getvalue() if upload else None,model=model.strip(),
                                vision_model='maintidoc-qwen3-vl:2b' if mode=='Vision' else None,rerank=rerank,
                                cloud_text=cloud_text,cloud_vision=cloud_vision,cloud_ocr=cloud_ocr)
    except Exception as exc:
        invalidate_results(st.session_state,'invalid-request')
        st.warning(str(exc));return
    if upload:
        inline_preview(request.photo,caption='Observation utilisateur non confirmée',width=400)
    if authenticated and cloud_vision and request.photo:
        digest = sha256(request.photo).hexdigest()
        if st.checkbox('Je confirme l’envoi de cette photo technique à Gemini. '
                       'Elle ne contient aucune donnée personnelle ou confidentielle.',
                       key=f'gemini_photo_review_{digest}'):
            request = request.model_copy(update={'cloud_vision_review': digest})
        else:
            request = request.model_copy(update={'cloud_vision': False})
            st.caption('Sans confirmation, cette photo est analysée localement.')
    fingerprint=request.fingerprint(scope)
    invalidate_results(st.session_state,fingerprint)
    if workflow_mode == controlled_mode:
        from .workflow_ui import render_workflow
        render_workflow(request, fingerprint, groups, cloud_keys=cloud_keys, offline_demo=not authenticated)
        return
    if st.button('Rechercher les preuves',type='primary'):
        timer = StageProgress()
        st.session_state.pop('manual_answer_steps', None)
        try:
            with st.spinner('Recherche des sources…', show_time=True), mark_stage(timer.event, 'retrieval'):
                retrieval=engine(str(DATA_ROOT)).prepare(request)
            st.session_state['prepared']=(request,retrieval)
            st.session_state.pop('answer',None)
        except Exception as exc:
            st.error(f'Recherche indisponible : {exc}')
        finally:
            st.session_state['manual_search_steps'] = timer.steps
    saved=st.session_state.get('prepared')
    if not saved:
        show_stage_progress({'steps': st.session_state.get('manual_search_steps', [])})
        return
    original_request,retrieval=saved
    # Scope checking also protects displayed previews after an administrative update.
    try:
        engine(str(DATA_ROOT)).assert_current(original_request,retrieval)
    except Exception as exc:
        st.session_state.pop('prepared',None);st.session_state.pop('answer',None)
        st.warning(str(exc));return
    if retrieval.reason:
        st.warning('Preuves insuffisantes ou ambiguës : '+retrieval.reason)
    answer_slot = st.container()
    st.subheader('Preuves retrouvées')
    if not retrieval.evidence:
        st.info('Aucune preuve pertinente. Précisez l’équipement ou fournissez une source autorisée.')
    for evidence in retrieval.evidence:
        with st.expander(f"{evidence['id']} · page {evidence['page']}"):
            st.text(evidence['content'])
            st.caption(f"{evidence['document_id']} / révision {evidence['revision']} / {evidence.get('extraction_method')}")
    for image in retrieval.images:
        inline_preview(image['bytes'],caption=f"Source : {image['id']} · page {image['page']}",width=650)
    with st.expander('Détails de classement (pas un niveau de confiance)'):
        st.dataframe([{'id':h['id'],'page':h['page'],'rangs initiaux':str(h['branch_ranks']),
                       'rang final':h['final_rank'],'score reranker':h.get('reranker_score')} for h in retrieval.ranked],hide_index=True)
    if st.button('Répondre à partir des preuves'):
        timer = StageProgress()
        status = st.status('Préparation de la réponse…', expanded=False)

        def on_stage(stage, state):
            timer.event(stage, state)
            if state == 'running':
                status.update(label=f'{STAGE_LABELS[stage]}…')

        try:
            timer.event('answer_setup', 'running')
            result = answer_request(engine(str(DATA_ROOT)), original_request, retrieval, on_stage=on_stage)
            st.session_state['answer'] = result
            timer.finish('interrupted' if result.answer.status == 'error' else 'completed')
            if result.answer.status == 'error':
                status.update(label='Réponse indisponible', state='error')
            else:
                status.update(label='Traitement terminé', state='complete')
        except Exception as exc:
            timer.finish('interrupted')
            status.update(label='Réponse indisponible', state='error')
            st.error(f'Réponse indisponible : {exc}')
        finally:
            st.session_state['manual_answer_steps'] = timer.steps
    timings = st.session_state.get('manual_search_steps', []) + st.session_state.get('manual_answer_steps', [])
    if 'answer' in st.session_state:
        result=st.session_state['answer'];answer=result.answer
        with answer_slot, st.container(border=True):
            st.subheader('Réponse')
            st.write(answer.answer)
            render_spoken_answer(answer.model_dump(), DATA_ROOT)
            if answer.clarification_question:
                st.info(answer.clarification_question)
            if answer.observations or answer.uncertainties:
                with st.expander('Observations et limites'):
                    for observation in answer.observations:
                        st.text(observation)
                    for uncertainty in answer.uncertainties:
                        st.text(uncertainty)
            if answer.citations:
                with st.expander('Sources de la réponse'):
                    for citation in answer.citations:
                        st.caption(f'{citation.document_id} · page {citation.page} · révision {citation.revision}')
                    if result.support_checks:
                        st.caption('Contrôle automatique des affirmations')
                        st.json(result.support_checks, expanded=False)
            private_download('Télécharger la réponse JSON',json.dumps({'answer':answer.model_dump(),'support_checks':result.support_checks,
                                 'versions':result.versions,'error':result.error,'progress':{'steps':timings}},
                                ensure_ascii=False,indent=2),'maintidoc-reponse.json','application/json',
                                identity_path=DATA_ROOT/'identity.sqlite3',check=download_check)
    if timings:
        with st.expander('Temps de traitement'):
            show_stage_progress({'steps': timings})
