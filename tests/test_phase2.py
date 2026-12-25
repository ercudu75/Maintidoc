"""Phase 2 boundary checks: real OCR/lexical retrieval and deterministic answer fixtures."""
from copy import deepcopy
import io,json
from types import SimpleNamespace
import pytest
import pymupdf
from PIL import Image, ImageDraw, ImageFont
from maintidoc.contracts import QuestionRequest,Answer
from maintidoc.extraction import extract_pdf
from maintidoc.lexical import bm25,table_context
from maintidoc.retrieval import RetrievalEngine,RetrievalBundle,StaleEvidenceError,code_conflicts
from maintidoc.answering import answer_request,validate_grounding
from maintidoc.ui import invalidate_results


def photo_bytes(text='TEST PHOTO'):
    im=Image.new('RGB',(1200,600),'white')
    font=ImageFont.load_default(size=60)
    ImageDraw.Draw(im).text((50,100),text,fill='black',font=font)
    stream=io.BytesIO();im.save(stream,format='PNG');return stream.getvalue()


def source(**updates):
    return {'id':'doc:1:p5:table1','document_id':'doc','revision':'1','build_id':'build','page':5,'type':'table',
            'text':'Code | État | Signification\nAL-01 | Orange | Chemin FC dégradé\nAL-02 | Orange | Disque en pré-alerte',
            'header':['Code','État','Signification'],'rows':[['Code','État','Signification'],['AL-01','Orange','Chemin FC dégradé'],['AL-02','Orange','Disque en pré-alerte']],**updates}


def test_keyword_codes_and_complete_table_context():
    rows=[source(),source(id='other',text='AL-02 signifie disque dégradé')]
    hits=bm25('Que signifie AL-01 ?',rows)
    assert len(hits)==1 and hits[0]['id']=='doc:1:p5:table1'
    text=table_context(hits[0],'AL-01')
    assert 'Code | État | Signification' in text and 'Chemin FC dégradé' in text and 'AL-02' not in text


def test_photo_validation_and_stale_photo_model_scope():
    with pytest.raises(ValueError):QuestionRequest(question='Photo ?',photo=b'not an image')
    with pytest.raises(ValueError):QuestionRequest(question='Photo ?',photo=b'x'*(5*1024*1024+1))
    with pytest.raises(ValueError):QuestionRequest(question='  ')
    a=QuestionRequest(question='Photo ?',photo=photo_bytes())
    b=QuestionRequest(question='Photo ?',photo=photo_bytes('DIFFERENT'))
    assert a.fingerprint('scope')!=b.fingerprint('scope')
    assert a.fingerprint('scope')!=a.fingerprint('revoked')
    assert a.fingerprint('scope')!=a.model_copy(update={'model':'vision'}).fingerprint('scope')
    state={'request_fingerprint':'old','prepared':'private','answer':'private'}
    invalidate_results(state,'new')
    assert 'prepared' not in state and 'answer' not in state


def test_scanned_page_has_ocr_and_original_provenance(tmp_path):
    path=tmp_path/'scan.pdf'
    with pymupdf.open() as doc:
        page=doc.new_page(width=600,height=300)
        page.insert_image(page.rect,stream=photo_bytes('AL-09 TEST ONLY'))
        page.insert_text((10,15),'Scanned test fixture')
        doc.save(path)
    report=extract_pdf(path,'synthetic-scan','1',tmp_path/'out')
    text=[e for e in report['elements'] if e.get('extraction_method')=='tesseract-ocr']
    assert text and 'AL-09' in ' '.join(e['text'] for e in text)
    assert all(e['page']==1 and e['bbox'] and e['ocr_language']=='fra+eng' for e in text)
    assert any(e['type']=='image' and e['asset'] for e in report['elements'])


def test_vector_content_is_labeled_as_page_render_not_embedded_figure(tmp_path):
    path=tmp_path/'vectors.pdf'
    with pymupdf.open() as doc:
        page=doc.new_page();page.draw_circle((200,200),70,color=(1,0,0))
        page.insert_text((80,350),'FIG-88 : synthetic vector figure')
        doc.save(path)
    report=extract_pdf(path,'synthetic-vector','1',tmp_path/'out')
    images=[e for e in report['elements'] if e['type']=='image']
    assert len(images)==1 and images[0]['extraction_method']=='rendered-page'
    assert images[0]['figure_id'] is None


def test_conflicting_alarm_rows_require_clarification():
    original=source()
    other=source(id='other',document_id='doc2')
    other['rows']=[*other['rows'][:1],['AL-01','Orange','Cause différente']]
    assert code_conflicts('AL-01',[original,other])
    assert not code_conflicts('AL-02',[original,other])


class Engine:
    def __init__(self):
        import threading
        self._lock=threading.RLock()
    def assert_current(self,request,bundle):
        if request.request_id!=bundle.request_id:raise StaleEvidenceError('request_changed')


class Model:
    def __init__(self,request,malformed=False,wrong_page=False,support='supported'):
        self.request=request;self.calls=[];self.malformed=malformed;self.wrong_page=wrong_page;self.support=support
    def show(self,model):return SimpleNamespace(capabilities=['completion','thinking'],details='fixture')
    def chat(self,**kwargs):
        self.calls.append(kwargs)
        if self.malformed:return SimpleNamespace(message=SimpleNamespace(content='not json'))
        if len(self.calls)==1:
            e=source();citation={k:e[k] for k in ('id','document_id','revision','build_id','page')}
            if self.wrong_page:citation['page']=99
            answer={'request_id':self.request.request_id,'status':'answered','answer':'This uncited extra prose must disappear.',
                    'claims':[{'text':'AL-01 indique un chemin FC dégradé.','citations':[e['id']]}],
                    'citations':[citation],'uncertainties':[],'observations':[],'clarification_question':None}
        else:
            answer={'checks':[{'claim_index':0,'verdict':self.support,'reason':'fixture','quotes':['AL-01 | Orange | Chemin FC dégradé']}]}
        return SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))


def bundle(request,reason=None):
    b=RetrievalBundle('fixture','scope',request.request_id,evidence=[{**source(),'content':source()['text']}],reason=reason)
    return b


def test_strict_answer_has_supported_claims_and_excludes_uncited_prose():
    request=QuestionRequest(question='Que signifie AL-01 ?')
    client=Model(request)
    stages = []
    result=answer_request(Engine(),request,bundle(request),client=client,
                          on_stage=lambda stage, status: stages.append((stage, status)))
    assert result.answer.status=='answered' and not result.error
    assert result.answer.answer=='AL-01 indique un chemin FC dégradé.'
    assert len(client.calls)==2 and result.support_checks[0]['verdict']=='supported'
    assert stages == [('generation', 'running'), ('generation', 'completed'),
                      ('review', 'running'), ('review', 'completed')]


@pytest.mark.parametrize('kwargs',[{'malformed':True},{'wrong_page':True},{'support':'contradicted'}])
def test_invalid_or_unsupported_answer_is_not_displayed_as_verified(kwargs):
    request=QuestionRequest(question='AL-01 ?')
    result=answer_request(Engine(),request,bundle(request),client=Model(request,**kwargs))
    assert result.answer.status=='error' and result.error and not result.answer.claims


@pytest.mark.parametrize('reason',['unknown_equipment','unknown_code','conflicting_sources','no_accessible_sources'])
def test_missing_or_conflicting_evidence_never_calls_model(reason):
    request=QuestionRequest(question='AL-01 ?')
    result=answer_request(Engine(),request,bundle(request,reason),client=object())
    assert result.answer.status=='needs_clarification'


def test_orange_indicator_and_photo_without_vision_are_explicit():
    request=QuestionRequest(question='Que signifie le voyant orange ?')
    assert answer_request(Engine(),request,bundle(request),client=object()).answer.status=='needs_clarification'
    request=QuestionRequest(question='Interpréter cette photo ?',photo=photo_bytes())
    result=answer_request(Engine(),request,bundle(request),client=Model(request))
    assert result.answer.uncertainties==['photo_requires_vision']


def test_request_binding_rejects_changed_request():
    a=QuestionRequest(question='AL-01 ?');b=QuestionRequest(question='AL-02 ?')
    result=answer_request(Engine(),b,bundle(a),client=object())
    assert result.error=='stale_evidence:request_changed'
    assert result.answer.status=='error' and not result.evidence and not result.answer.citations


def test_lexical_scope_is_enforced_before_candidates_and_stale_bundle_rejected(tmp_path):
    from maintidoc.storage import Store
    from maintidoc.service import ingest
    from test_service import FakeEncoders,make_spec
    class Rank:
        def descriptors(self):return {'fixture':'no-download'}
        def visual_query(self,q):return [0,1,0]
        def scores(self,q,passages):return [0.8]*len(passages)
    with Store(tmp_path/'library') as store:
        a=make_spec(tmp_path,document='A',text='Fictional AL-01 documentation for group A.')
        b=make_spec(tmp_path,document='B',text='PRIVATE AL-01 documentation for group B.')
        b['allowed_groups']=['private']
        ingest(store,a,FakeEncoders());ingest(store,b,FakeEncoders())
        engine=RetrievalEngine(store,FakeEncoders(),Rank())
        request=QuestionRequest(question='AL-01 ?',groups=['san-demo'])
        prepared=engine.prepare(request)
        assert all(h['document_id']=='A' for branch in prepared.branches.values() for h in branch)
        assert all(e['document_id']=='A' for e in prepared.evidence)
        engine.assert_current(request,prepared)
        store.set_groups('A',['private'])
        with pytest.raises(ValueError,match='scope changed'):
            engine.assert_current(request,prepared)
        assert engine.prepare(request).reason=='no_accessible_sources'


def test_unknown_equipment_and_codes_do_not_become_supported_answers(tmp_path):
    from maintidoc.storage import Store
    from maintidoc.service import ingest
    from test_service import FakeEncoders,make_spec
    class Rank:
        def descriptors(self):return {'fixture':'no-download'}
        def visual_query(self,q):return [0,1,0]
        def scores(self,q,passages):return [0.8]*len(passages)
    with Store(tmp_path/'library') as store:
        ingest(store,make_spec(tmp_path),FakeEncoders())
        engine=RetrievalEngine(store,FakeEncoders(),Rank())
        assert engine.prepare(QuestionRequest(question='AL-01 ?',equipment='POMPE-X')).reason=='unknown_equipment'
        request=QuestionRequest(question='AL-99 ?')
        b=engine.prepare(request)
        assert b.reason=='unknown_code'
        assert answer_request(engine,request,b,client=object()).answer.status=='needs_clarification'


@pytest.mark.parametrize('relevant',[False,True])
def test_irrelevant_photo_is_rejected_before_answer_generation(relevant):
    class IrrelevantVision:
        def __init__(self):self.calls=0
        def show(self,model):return SimpleNamespace(capabilities=['completion','vision'],details='synthetic-vision-fixture')
        def chat(self,**kwargs):
            self.calls+=1
            return SimpleNamespace(message=SimpleNamespace(content=json.dumps({'relevant_to_san':relevant,'content_kind':'unrelated','visible_colors':[]})))
    request=QuestionRequest(question='Que montre cette photo ?',photo=photo_bytes('NOT EQUIPMENT'),model='vision-fixture')
    client=IrrelevantVision()
    result=answer_request(Engine(),request,bundle(request),client=client)
    assert result.answer.status=='needs_clarification' and client.calls==1
    assert not result.answer.claims


def test_support_reviewer_cannot_invent_a_source_quote():
    class BadQuote(Model):
        def chat(self,**kwargs):
            value=super().chat(**kwargs)
            if len(self.calls)==2:
                data=json.loads(value.message.content);data['checks'][0]['source_spans']=['invented-source-span']
                value.message.content=json.dumps(data)
            return value
    request=QuestionRequest(question='AL-01 ?')
    result=answer_request(Engine(),request,bundle(request),client=BadQuote(request))
    assert result.answer.status=='error' and 'does not belong' in result.error


def test_support_reviewer_cannot_approve_without_a_text_excerpt():
    class MissingExcerpt(Model):
        def chat(self,**kwargs):
            value=super().chat(**kwargs)
            if len(self.calls)==2:
                value.message.content = json.dumps({
                    'checks': [{'claim_index': 0, 'verdict': 'supported', 'reason': 'Citation générale'}],
                })
            return value

    request = QuestionRequest(question='AL-01 ?')
    client = MissingExcerpt(request)
    result = answer_request(Engine(),request,bundle(request),client=client)
    assert len(client.calls) == 2
    assert result.verification['verdict'] == 'UNCERTAIN'
    assert result.verification['issues_found'][0]['claim_index'] == 0
    assert not result.answer.claims and not result.evidence


def test_generic_alarm_excerpt_cannot_support_a_disk_specific_diagnosis():
    class GeneralCitation(Model):
        def chat(self,**kwargs):
            value = super().chat(**kwargs)
            data = json.loads(value.message.content)
            if len(self.calls) == 1:
                data['claims'][0]['text'] = 'Le voyant orange confirme que B03 est en panne.'
            else:
                data['checks'][0]['source_spans'] = ['S0-L0']
            value.message.content = json.dumps(data)
            return value

    request = QuestionRequest(question='Que signifie AL-01 ?')
    client = GeneralCitation(request)
    result = answer_request(Engine(),request,bundle(request),client=client)
    assert len(client.calls) == 2
    assert result.verification['verdict'] == 'UNCERTAIN'
    assert 'identifiant' in result.verification['issues_found'][0]['reason']
    assert not result.answer.claims


@pytest.mark.parametrize('selected_span', ['S0-L1', 'S1-L0'])
def test_support_review_receives_only_cited_text_and_images(selected_span):
    request = QuestionRequest(question='Que signifie AL-01 ?')
    retrieved = bundle(request)
    extra = {**retrieved.evidence[0], 'id': 'uncited-text', 'type': 'text', 'content': 'Passage non cité'}
    image = {**extra, 'id': 'uncited-image', 'type': 'image'}
    retrieved.evidence.extend([extra, image])
    retrieved.images.append({**image, 'bytes': b'source image fixture'})

    class ReviewModel(Model):
        def show(self, model):
            return SimpleNamespace(capabilities=['vision'], details='fixture')

        def chat(self, **kwargs):
            message = kwargs['messages'][-1]
            value = super().chat(**kwargs)
            payload = json.loads(message['content'])
            if len(self.calls) == 1:
                assert 'Passage non cité' in message['content']
                assert message['images'] == [b'source image fixture']
                return value
            assert 'Passage non cité' not in message['content']
            assert payload['image_order'] == [] and 'images' not in message
            assert payload['source_spans']['S0-L0']['quote'] == 'Code | État | Signification'
            assert 'S1-L0' not in payload['source_spans']
            schema = kwargs['format']['$defs']['SupportCheck']['properties']['source_spans']
            assert schema['items']['enum'] == list(payload['source_spans'])
            content = {'checks': [{'claim_index': 0, 'verdict': 'supported', 'reason': 'fixture',
                                   'source_spans': [selected_span]}]}
            return SimpleNamespace(message=SimpleNamespace(content=json.dumps(content)))

    result = answer_request(Engine(), request, retrieved, client=ReviewModel(request))
    if selected_span == 'S0-L1':
        assert result.answer.status == 'answered'
        assert result.support_checks[0]['quotes'] == ['AL-01 | Orange | Chemin FC dégradé']
    else:
        assert result.answer.status == 'error' and not result.answer.claims
        assert 'does not belong' in result.error


@pytest.mark.parametrize('indexed', [True, False])
def test_vision_can_cite_indexed_figure_transcription(monkeypatch, indexed):
    request = QuestionRequest(question='Décris ce panneau.', photo=photo_bytes(),
                              vision_model='helper')
    retrieved = bundle(request)
    figure = {**retrieved.evidence[0], 'id': 'figure-fixture', 'type': 'image'}
    retrieved.evidence.append(figure)
    retrieved.images.append({**figure, 'bytes': b'indexed figure'})
    transcript = 'Vert    Orange\nNominal    Avertissement'
    if indexed:
        retrieved.images[0]['figure_ocr'] = transcript
    ocr_inputs = []

    def transcribe(image):
        ocr_inputs.append(image)
        return transcript

    monkeypatch.setattr('maintidoc.answering.ocr_figure', transcribe)

    class FigureModel:
        def show(self, model):
            return SimpleNamespace(capabilities=['vision'] if model == 'helper' else [], details='fixture')

        def chat(self, **kwargs):
            message = kwargs['messages'][-1]
            if kwargs['model'] == 'helper':
                assert message['images'] == [request.photo]
                data = {'relevant_to_san': True, 'content_kind': 'technical_diagram', 'visible_colors': ['green']}
            else:
                assert 'images' not in message
                payload = json.loads(message['content'])
                if 'evidence' in payload:
                    assert payload['evidence'][-1]['content'] == transcript
                    citation = {k: figure[k] for k in ('id', 'document_id', 'revision', 'build_id', 'page')}
                    claim = 'Le vert indique un état nominal.'
                    data = {'request_id': request.request_id, 'status': 'answered', 'answer': claim,
                            'citations': [citation], 'claims': [{'text': claim, 'citations': [figure['id']]}]}
                else:
                    spans = [key for key, span in payload['source_spans'].items() if span['source_id'] == figure['id']]
                    data = {'checks': [{'claim_index': 0, 'verdict': 'supported',
                                        'reason': 'Légende alignée', 'source_spans': spans}]}
            return SimpleNamespace(message=SimpleNamespace(content=json.dumps(data)))

    stages = []
    result = answer_request(Engine(), request, retrieved, client=FigureModel(),
                            on_stage=lambda stage, status: stages.append((stage, status)))
    assert ocr_inputs == ([] if indexed else [b'indexed figure'])
    assert result.versions['figure_ocr'] == ('indexed' if indexed else 'legacy_runtime')
    assert result.answer.status == 'answered'
    assert result.answer.citations[0].id == figure['id']
    assert result.support_checks[0]['quotes'] == transcript.splitlines()
    assert stages[:2] == [('vision', 'running'), ('vision', 'completed')]
