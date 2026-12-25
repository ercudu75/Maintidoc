"""Strict answers with source identity checks and a fallible second support review."""
from __future__ import annotations
from dataclasses import dataclass, field
import hashlib
import json
import re
from .config import ollama_url
from .config import PROJECT_ROOT
from .contracts import Answer, Citation, Claim, PhotoAssessment, ANSWER_FORMAT
from .lexical import exact_codes, normalize
from .retrieval import StaleEvidenceError, code_conflicts
from .ocr import ocr_figure
from .progress import mark_stage
from .verification import (
    EvidenceIssue, EvidenceReview, EvidenceVerificationAgent, InvalidDraftEvidence,
    InvalidSupportReview, validate_grounding,
)
from .photo_alarm import (
    ALARM_CODE, COLOR_REQUEST, equipment_key, matching_alarm_rows, needs_displayed_alarm_code, photo_alarm_intent,
    read_displayed_alarm,
)
from pydantic import ValidationError

PROMPT_ROOT=PROJECT_ROOT/'prompts'

MISSING_PHOTO = re.compile(
    r"\b(?:aucune |pas (?:de |d['’]))(?:photo|image)"
    r"(?: n['’](?:a|est))? (?:ete )?(?:jointe|fournie|transmise|recue|disponible)\b"
)


@dataclass
class AnswerResult:
    answer: Answer
    evidence: list[dict]
    used_images: bool = False
    support_checks: list[dict] = field(default_factory=list)
    versions: dict = field(default_factory=dict)
    error: str | None = None
    verification: dict | None = None


def stale_evidence_result(request, error: StaleEvidenceError, *, used_images=False) -> AnswerResult:
    """Discard stale model text and all source content; ask for a fresh search."""
    return AnswerResult(Answer(request_id=request.request_id, status='error',
        answer='La demande, les sources ou les droits ont changé pendant le traitement. Relancez la recherche puis la réponse.',
        uncertainties=['stale_evidence', error.reason]), evidence=[], used_images=used_images,
        error=f'stale_evidence:{error.reason}')


def _blocked_draft(request, report, versions, error, used_images):
    return AnswerResult(
        Answer(request_id=request.request_id, status='error',
               answer='La réponse du modèle n’a pas passé les contrôles de structure ou de preuve.',
               uncertainties=['citation_failure']),
        [], used_images, versions=versions, error=error, verification=report.model_dump(),
    )


def limited_answer(request,reason,status='needs_clarification'):
    messages={
        'unknown_equipment':("Cet équipement n'est pas confirmé dans le corpus accessible.","Pouvez-vous confirmer le modèle et fournir un manuel autorisé ?"),
        'unknown_code':("Ce code n'est pas présent dans les preuves accessibles.","Pouvez-vous vérifier le code d'alarme et le modèle ?"),
        'conflicting_sources':("Les sources accessibles donnent des significations contradictoires.","Quelle révision du manuel fait autorité pour cet équipement ?"),
        'ambiguous_indicator':("La couleur orange seule ne permet pas d'identifier la cause.","Quel est le code d'alarme et le modèle exact du panneau ?"),
        'photo_requires_vision':("Le modèle sélectionné ne peut pas inspecter la photo.","Pour analyser la photo, sélectionnez Vision dans la barre latérale et lancez une nouvelle demande. Pour poursuivre en mode Texte, retirez la photo et indiquez le code d’alarme s’il est disponible."),
        'photo_not_relevant':("La photo n'est pas reconnue comme une vue ou un schéma SAN exploitable.","Pouvez-vous fournir une photo lisible du panneau et son code d'alarme ?"),
        'photo_alarm_unreadable':('La photo ne permet pas de confirmer cette alarme.', 'Joignez une photo où le modèle et le code affiché sont lisibles. Si vous connaissez le code, demandez sa signification dans le manuel.'),
        'photo_alarm_mismatch':('Le code lu sur la photo ne correspond pas au code demandé.', 'Vérifiez le code affiché et joignez une photo qui correspond à votre demande.'),
        'alarm_row_unavailable':('Aucune ligne unique du manuel autorisé ne permet de définir ce code.', 'Vérifiez le modèle, le code et la révision du manuel.'),
        'alarm_equipment_mismatch':('Le modèle indiqué dans la question diffère de l’équipement sélectionné.', 'Quel est le modèle exact à utiliser ?'),
        'procedure_incomplete':('Les blocs du manuel ne permettent pas de confirmer la fin de la procédure.',
                                  'La fin de la procédure est incertaine. Pouvez-vous fournir la procédure complète ou préciser sa référence ?'),
    }
    message,question=messages.get(reason,("Les preuves accessibles ne permettent pas une réponse sourcée.","Pouvez-vous préciser l'équipement et la question ?"))
    return AnswerResult(Answer(request_id=request.request_id,status=status,answer=message,uncertainties=[reason],clarification_question=question),[])


def _inspect_visual(client, model, image, versions, on_stage, check_current=None):
    info = client.show(model)
    if 'vision' not in (info.capabilities or []):
        return None
    prompt = (PROMPT_ROOT / 'photo_assessment_v1.txt').read_text().strip()
    versions['photo_prompt_sha256'] = hashlib.sha256(prompt.encode()).hexdigest()
    options = dict(model=model, format=PhotoAssessment.model_json_schema(),
                   options={'num_ctx': 4096, 'num_predict': 256, 'temperature': 0}, keep_alive='0s')
    if 'thinking' in (info.capabilities or []):
        options['think'] = False
    if check_current:
        check_current()
    with mark_stage(on_stage, 'vision'):
        raw = client.chat(messages=[{'role': 'user', 'content': prompt, 'images': [image]}], **options).message.content
        if check_current:
            check_current()
        return PhotoAssessment.model_validate_json(raw)


def _visual_observations(assessment):
    colors = {'green': 'vert', 'orange': 'orange', 'red': 'rouge', 'blue': 'bleu', 'other': 'autre'}
    return ['Observation visuelle non confirmée : ' + assessment.content_kind,
            'Couleurs détectées (à vérifier) : ' + ', '.join(colors[c] for c in assessment.visible_colors)]


def _typed_alarm_row(request, store, lookup):
    """Return one row and its authorized elements, or the result that explains why there is none."""
    code, model_in_question = lookup
    selected_model = equipment_key(request.equipment)
    if model_in_question and equipment_key(model_in_question) != selected_model:
        return None, None, limited_answer(request, 'alarm_equipment_mismatch')
    elements = [element for element in store.authorized_elements(request.groups, request.document_ids)
                if equipment_key(element.get('equipment_family')) == selected_model]
    rows = matching_alarm_rows(elements, request.equipment, code)
    if code_conflicts(code, elements):
        return None, None, limited_answer(request, 'conflicting_sources')
    if len(rows) > 1:
        return None, None, limited_answer(request, 'alarm_row_unavailable')
    if not rows:
        if any(code in exact_codes(element.get('text', '')) for element in elements):
            return None, None, None  # The code may be defined in prose or a differently formatted table.
        return None, None, limited_answer(request, 'unknown_code')
    return rows[0], elements, None


def answer_text_alarm(request, store, lookup):
    """Verify a typed code before answering, or defer to retrieval for prose sources."""
    match, _, unavailable = _typed_alarm_row(request, store, lookup)
    if match is None:
        return unavailable
    return _answer_alarm_row(request, match, [], {'alarm_lookup': 'typed_code_v1'})


def answer_alarm_action(request, store, lookup):
    """Copy the documented response to a code, with the steps of the procedure it names."""
    from .procedure import referenced_procedure

    match, elements, unavailable = _typed_alarm_row(request, store, lookup)
    if match is None:
        return unavailable
    table, header, row = match
    if (len(row) < 4 or not all(cell.strip() for cell in row[:4])
            or not normalize(header[3]).strip().startswith('reponse')):
        return None
    code, state, meaning, response = (cell.strip().rstrip('.') for cell in row[:4])
    keys = ('id', 'document_id', 'revision', 'build_id', 'page')
    excerpt = ' | '.join(header) + '\n' + ' | '.join(row)
    evidence = [{**{key: table[key] for key in keys}, 'type': 'table', 'content': excerpt}]
    parts = [(f'{code} : {meaning} (état : {state}). Réponse prévue par le manuel : {response}.', evidence[:])]
    if found := referenced_procedure(elements, table['build_id'], response):
        reference, text, blocks = found
        blocks = [{**{key: block[key] for key in keys}, 'type': 'text', 'content': block['text']} for block in blocks]
        parts.append((f'Procédure {reference} : {text}', blocks))
        evidence += blocks
    if len(parts[0][0]) > 400:
        return None
    claims = [Claim(text=text, citations=[source['id'] for source in sources]) for text, sources in parts]
    answer = Answer(request_id=request.request_id, status='answered', answer=' '.join(text for text, _ in parts),
                    claims=claims, citations=[Citation(**{key: source[key] for key in keys}) for source in evidence])
    validate_grounding(answer, evidence)
    checks = [{'claim_index': index, 'verdict': 'supported',
               'reason': 'Texte reproduit depuis les blocs cités du manuel.',
               'quotes': [source['content'] for source in sources], 'source_spans': []}
              for index, (_, sources) in enumerate(parts)]
    return AnswerResult(answer, evidence, support_checks=checks,
                        versions={'alarm_lookup': 'typed_code_v1', 'support_review_scope': 'alarm_response_v1'})


def answer_photo_alarm(request, store, intent, *, client=None, on_stage=None, include_figure=False, ocr_fallback=None):
    """Answer bounded photo intents from literal readings and a unique source row."""
    action, code = intent
    observations = []
    versions = {'photo_alarm': 'labelled-panel-v1'}
    if action == 'photo':
        if len(set(ALARM_CODE.findall(normalize(request.question)))) > 1:
            return limited_answer(request, 'photo_alarm_unreadable')
        with mark_stage(on_stage, 'vision'):
            code, reason = read_displayed_alarm(request.photo, request.equipment, code, fallback=ocr_fallback)
        if reason:
            return limited_answer(request, reason)
        versions['photo_ocr'] = 'tesseract'
        observations = [f'L’OCR lit le code {code.upper()} et le modèle attendu sur l’image.',
                        'Cette lecture ne confirme pas l’état actuel de l’équipement.']

    elements = store.authorized_elements(request.groups, request.document_ids)
    rows = matching_alarm_rows(elements, request.equipment, code)
    if len(rows) != 1 or not all(rows[0][2][:3]):
        return limited_answer(request, 'alarm_row_unavailable')
    if action == 'document' and request.vision_model and request.question.partition('?')[2].strip():
        if client is None:
            from ollama import Client
            client = Client(host=ollama_url(), timeout=180)
        try:
            assessment = _inspect_visual(client, request.vision_model, request.photo, versions, on_stage)
        except ValidationError:
            assessment = None
        if assessment and assessment.relevant_to_san and assessment.content_kind not in {'unrelated', 'unclear'}:
            observations = _visual_observations(assessment)
            versions['vision_helper'] = request.vision_model
        else:
            observations = ['L’image ne permet pas de relever les couleurs de manière exploitable.']

    figure = None
    if include_figure:
        table, _, row = rows[0]
        figure_ids = set(re.findall(r'\bFIG-\d+\b', row[3].upper())) if len(row) > 3 else set()
        candidates = [element for element in elements if element['type'] == 'image'
                      and element['build_id'] == table['build_id'] and element.get('figure_id') in figure_ids]
        if len(candidates) == 1:
            candidate = candidates[0]
            if store.asset_path(candidate['build_id'], candidate['asset']).is_file():
                figure = candidate
    return _answer_alarm_row(request, rows[0], observations, versions, figure=figure)


def _answer_alarm_row(request, match, observations, versions, *, figure=None):
    """Copy the answer and supporting excerpt from the same authorized row."""
    element, header, row = match
    if not all(cell.strip() for cell in row[:3]):
        return limited_answer(request, 'alarm_row_unavailable')
    citation = {key: element[key] for key in ('id', 'document_id', 'revision', 'build_id', 'page')}
    content = ' | '.join(header) + '\n' + ' | '.join(row)
    evidence = [{**citation, 'type': 'table', 'content': content}]
    text = f'Dans le manuel, {row[0]} signifie « {row[2]} » (état : {row[1]}).'
    if len(text) > 400:
        return limited_answer(request, 'alarm_row_unavailable')
    citations = [citation]
    claims = [{'text': text, 'citations': [citation['id']]}]
    checks = [{'claim_index': 0, 'verdict': 'supported', 'reason': 'Correspondance exacte avec une ligne unique du tableau.',
               'quotes': [content], 'source_spans': []}]
    if figure:
        figure_citation = {key: figure[key] for key in ('id', 'document_id', 'revision', 'build_id', 'page')}
        figure_label = figure['figure_id']
        evidence.append({**figure_citation, 'type': 'image', 'figure_id': figure_label,
                         'content': figure.get('text') or figure_label})
        citations.append(figure_citation)
        claims.append({'text': f'La ligne du manuel renvoie à la figure {figure_label}.',
                       'citations': [citation['id'], figure_citation['id']]})
        checks.append({'claim_index': 1, 'verdict': 'supported', 'reason': 'Renvoi exact vers la figure indexée.',
                       'quotes': [content], 'source_spans': []})
    answer = Answer.model_validate({
        'request_id': request.request_id, 'status': 'answered', 'answer': text, 'citations': citations,
        'claims': claims, 'observations': observations,
    })
    validate_grounding(answer, evidence)
    answer.answer = ' '.join(claim.text for claim in answer.claims)
    return AnswerResult(answer, evidence, bool(observations), checks,
                        {**versions, 'alarm_code': normalize(row[0]).strip(),
                         'support_review_scope': 'exact_alarm_row_v1'})


def answer_request(engine,request,bundle,*,client=None,vision_client=None,verify_support=True,on_stage=None):
    """Use current evidence and delegate image inspection to a separate client when supplied."""
    with engine._lock:
        try:
            engine.assert_current(request,bundle)
        except StaleEvidenceError as exc:
            return stale_evidence_result(request, exc)
        if request.photo and (intent := photo_alarm_intent(request.question)):
            result = answer_photo_alarm(request, engine.store, intent, client=vision_client or client, on_stage=on_stage)
            try:
                engine.assert_current(request, bundle)
            except StaleEvidenceError as exc:
                return stale_evidence_result(request, exc)
            return result
        if needs_displayed_alarm_code(request.question):
            return limited_answer(request,'ambiguous_indicator')
        if bundle.reason:
            return limited_answer(request,bundle.reason)
        if client is None:
            from ollama import Client
            client=Client(host=ollama_url(),timeout=180)
        generation_model=request.model
        info=client.show(generation_model)
        if 'RENDERER qwen3-vl-thinking' in getattr(info,'modelfile',''):
            result=limited_answer(request,'vision_profile_requires_instruct','error')
            result.answer.answer='Utilisez le profil local maintidoc-qwen3-vl:2b, préparé avec `uv run maintidoc provision --vision`.'
            return result
        vision='vision' in (info.capabilities or [])
        if request.photo and not vision and not request.vision_model:
            return limited_answer(request,'photo_requires_vision')
        # Start within a one-image local inference budget: a user photo OR one source figure.
        supplied_images=bundle.images[:1] if vision and not request.photo else []
        image_ids={i['id'] for i in supplied_images}
        supplied=[e for e in bundle.evidence if e['type']!='image' or e['id'] in image_ids]
        figure_ocr_origin = None
        # Only the indexed manual figure can supply documentary text. The uploaded
        # image remains an observation, even when it helped retrieve the figure.
        if request.vision_model and bundle.images and not supplied_images:
            source_image = bundle.images[0]
            source = next((e for e in bundle.evidence if e['type'] == 'image'
                           and e['id'] == source_image['id'] and e['build_id'] == source_image['build_id']), None)
            if source:
                if 'figure_ocr' in source_image:
                    transcription = source_image['figure_ocr']
                    figure_ocr_origin = 'indexed'
                else:
                    # Older builds can still answer before they are reindexed.
                    transcription = ocr_figure(source_image['bytes'])
                    figure_ocr_origin = 'legacy_runtime'
                if transcription:
                    supplied.append({**source, 'content': transcription, 'extraction_method': 'figure-ocr'})
        if not supplied:
            return limited_answer(request,'no_relevant_evidence','insufficient_evidence')
        helper_image = request.photo or (bundle.images[0]['bytes'] if request.vision_model and bundle.images else None)
        instruction=(PROMPT_ROOT/'answer_v2.txt').read_text()
        answer_schema = ANSWER_FORMAT.json_schema()
        if not vision:
            instruction += '\nTu rédiges le volet documentaire en mode texte. Retourne observations=[].'
            if helper_image:
                instruction += (' Une analyse visuelle a fourni des observations que MaintiDoc affiche séparément. '
                                'Réponds au volet documentaire avec les sources. '
                                'Ne reprends pas les observations de la photo dans answer ou claims. '
                                'Réserve uncertainties aux limites documentaires et ne signale pas une absence d’image.')
            else:
                instruction += ' Le modèle de rédaction ne reçoit pas d’image.'
            for variant in answer_schema['$defs'].values():
                if 'observations' in variant.get('properties', {}):
                    variant['properties']['observations']['maxItems'] = 0
        inputs={'request_id':request.request_id,'question':request.question,'equipment':request.equipment,
                'evidence':supplied,'image_order':([{'kind':'user_observation'}] if request.photo and vision else [])+
                [{'kind':'source','id':i['id']} for i in supplied_images]}
        user={'role':'user','content':json.dumps(inputs,ensure_ascii=False)}
        image_bytes=([request.photo] if request.photo and vision else [])+[i['bytes'] for i in supplied_images]
        if image_bytes:
            user['images']=image_bytes
        kwargs={'model':generation_model,'format':answer_schema,
                'options':{'num_ctx':8192,'num_predict':1400,'temperature':0},'keep_alive':'1m'}
        if 'thinking' in (info.capabilities or []):
            kwargs['think']=False
        versions={**bundle.versions,'model':request.model,'model_details':str(info.details),
                  'prompt_sha256':hashlib.sha256(instruction.encode()).hexdigest(),'prompt':'answer_v2'}
        if figure_ocr_origin:
            versions['figure_ocr'] = figure_ocr_origin
        if hasattr(client,'list'):
            versions['model_digest']=next((m.digest for m in client.list().models if m.model==request.model),None)
        try:
            helper_observations=[]
            if helper_image:
                helper=request.vision_model or request.model
                assessment = _inspect_visual(vision_client or client, helper, helper_image, versions, on_stage,
                                             lambda: engine.assert_current(request, bundle))
                if assessment is None:
                    return limited_answer(request,'photo_requires_vision')
                if not assessment.relevant_to_san or assessment.content_kind in {'unrelated','unclear'}:
                    result=limited_answer(request,'photo_not_relevant')
                    result.versions=versions
                    return result
                helper_observations = _visual_observations(assessment)
                versions['vision_helper']=helper
                documentary_question, _, photo_clause = request.question.partition('?')
                if request.photo and documentary_question.strip() and COLOR_REQUEST.fullmatch(normalize(photo_clause).strip()):
                    inputs['question'] = documentary_question + '?'
                inputs['photo_analysis'] = 'observations_displayed_separately'
                user['content']=json.dumps(inputs,ensure_ascii=False)
            engine.assert_current(request,bundle)
            with mark_stage(on_stage, 'generation'):
                raw=client.chat(messages=[{'role':'system','content':instruction},user],**kwargs).message.content
                engine.assert_current(request,bundle)
                answer=Answer.model_validate_json(raw)
                if answer.request_id!=request.request_id:
                    raise InvalidDraftEvidence('Le brouillon ne correspond pas à la demande.')
                if answer.observations and not vision:
                    raise ValueError('Text-only model invented visual observations.')
                if helper_observations:
                    answer.observations=helper_observations
                    if request.photo:
                        # The visual stage owns the status of an uploaded photo.
                        answer.uncertainties = [
                            item for item in answer.uncertainties if not MISSING_PHOTO.search(normalize(item))
                        ]
                        visible_text = [claim.text for claim in answer.claims] if answer.claims else [answer.answer]
                        if answer.clarification_question:
                            visible_text.append(answer.clarification_question)
                        if any(MISSING_PHOTO.search(normalize(item)) for item in visible_text):
                            raise InvalidDraftEvidence('Le brouillon contredit l’analyse de la photo.')
            validate_grounding(answer, supplied)
            reviews = []
            verification = None
            if answer.status == 'answered' and verify_support:
                verifier = EvidenceVerificationAgent()
                try:
                    with mark_stage(on_stage, 'review'):
                        reviews = verifier.review_support(
                            answer, supplied, question=inputs['question'], source_images=supplied_images,
                            user_photo=request.photo if vision else None,
                            photo_reviewed_separately=bool(helper_observations), client=client,
                            model_options=kwargs, check_current=lambda: engine.assert_current(request, bundle),
                            versions=versions,
                        )
                except InvalidSupportReview as exc:
                    review_error = str(exc)
                else:
                    review_error = None
                report = verifier.audit(answer, supplied, reviews, request.request_id)
                verification = report.model_dump()
                if report.verdict != 'APPROVED':
                    engine.assert_current(request, bundle)
                    error = review_error or ('Claim support is uncertain' if report.verdict == 'UNCERTAIN'
                                             else 'Claim support is contradicted')
                    return _blocked_draft(request, report, versions, error, bool(image_bytes or helper_observations))
            engine.assert_current(request, bundle)
            if answer.status == 'answered':
                # Publish only the claim text that entered the verification process.
                answer.answer = ' '.join(claim.text for claim in answer.claims)
            return AnswerResult(answer, supplied, bool(image_bytes or helper_observations), reviews,
                                versions, verification=verification)
        except StaleEvidenceError as exc:
            return stale_evidence_result(request, exc, used_images=bool(image_bytes) or bool(helper_observations))
        except InvalidDraftEvidence as exc:
            try:
                engine.assert_current(request, bundle)
            except StaleEvidenceError as stale:
                return stale_evidence_result(request, stale, used_images=bool(image_bytes or helper_observations))
            report = EvidenceReview(verdict='REJECTED', issues_found=[EvidenceIssue(reason=str(exc))])
            return _blocked_draft(request, report, versions, 'citation_failure', bool(image_bytes or helper_observations))
        except Exception as exc:
            # Do not expose raw malformed/unsupported model text as a validated answer.
            try:
                engine.assert_current(request,bundle)
            except StaleEvidenceError as stale:
                return stale_evidence_result(request, stale, used_images=bool(image_bytes) or bool(helper_observations))
            return AnswerResult(Answer(request_id=request.request_id,status='error',answer='La réponse du modèle n’a pas passé les contrôles de structure ou de preuve.',uncertainties=[str(exc)[:180]]),supplied,bool(image_bytes),versions=versions,error=str(exc))
        finally:
            # Retain weights between answer/review calls, then free GPU memory for retrieval.
            if hasattr(client,'generate'):
                try:
                    client.generate(model=generation_model,keep_alive='0s')
                except Exception:
                    pass  # A cleanup failure must not turn a validated answer into a false failure.
