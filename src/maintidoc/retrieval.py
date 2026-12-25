"""Hybrid, scoped retrieval and bounded evidence selection for the Phase 2 service."""
from __future__ import annotations
from dataclasses import dataclass, field
import hashlib
import io
import re
import threading
from PIL import Image
from .contracts import QuestionRequest
from .lexical import bm25, exact_codes, normalize, table_context, question_reference
from .service import fuse_pages

RETRIEVAL_VERSION='hybrid-multilingual-v1'


class StaleEvidenceError(ValueError):
    """A recoverable freshness failure, distinct from invalid model output."""
    def __init__(self, reason: str):
        self.reason = reason
        messages = {
            'request_changed': 'Question, photo, model, equipment or request identity changed. Search again.',
            'source_scope_changed': 'Source/access scope changed. Search again.',
            'evidence_not_active': 'Evidence no longer belongs to the active authorized library. Search again.',
        }
        super().__init__(messages[reason])


@dataclass
class RetrievalBundle:
    request_fingerprint: str
    scope: str
    request_id: str
    evidence: list[dict] = field(default_factory=list)
    images: list[dict] = field(default_factory=list)
    branches: dict = field(default_factory=dict)
    ranked: list[dict] = field(default_factory=list)
    pages: list[dict] = field(default_factory=list)
    versions: dict = field(default_factory=dict)
    reason: str | None = None


def _equipment_key(value):
    return re.sub(r'[^a-z0-9]','',normalize(value or ''))


def _release(model):
    if hasattr(model,'release'):
        model.release()


def code_conflicts(question, elements):
    """Conservatively flag differing table meanings for the same explicit alarm code."""
    meanings={}
    for e in elements:
        if e['type']!='table':
            continue
        for row in e['rows'][1:]:
            if len(row)>=3 and exact_codes(row[0]) & exact_codes(question):
                code=normalize(row[0]); meanings.setdefault(code,set()).add(normalize(row[2]))
    return any(len(values)>1 for values in meanings.values())


class RetrievalEngine:
    """Serialize heavy CPU model stages on the 16 GB local demo machine."""
    def __init__(self,store,encoders,ranking):
        self.store,self.encoders,self.ranking=store,encoders,ranking
        self._lock=threading.RLock()

    def scope(self,request):
        return self.store.scope_token(request.groups,request.document_ids)

    def prepare(self,request: QuestionRequest, mode='hybrid', rerank=None):
        if mode not in {'text','visual','hybrid'}:
            raise ValueError('Retrieval mode must be text, visual or hybrid.')
        with self._lock:
            return self._prepare(request,mode,request.rerank if rerank is None else rerank)

    def _prepare(self,request,mode,rerank):
        scope=self.scope(request)
        bundle=RetrievalBundle(request.fingerprint(scope),scope,request.request_id)
        allowed=self.store.authorized_builds(request.groups,request.document_ids)
        if request.equipment:
            allowed=[b for b in allowed if _equipment_key(request.equipment) in {_equipment_key(b['equipment_family']),_equipment_key(b['document_id'])}]
            if not allowed:
                bundle.reason='unknown_equipment'
                return bundle
        ids=[b['document_id'] for b in allowed]
        if not ids:
            bundle.reason='no_accessible_sources'
            return bundle
        descriptors=self.encoders.descriptors()
        if any(b['encoders']!=descriptors for b in allowed):
            raise ValueError('Active index uses another encoder profile. Restore its lock or reindex.')
        bundle.versions={'retrieval':RETRIEVAL_VERSION,'encoders':descriptors,'ranking':self.ranking.descriptors(),
                         'indexes':{b['document_id']:b['build_id'] for b in allowed}}
        records=self.store.authorized_elements(request.groups,ids)
        if code_conflicts(request.question,records):
            bundle.reason='conflicting_sources'
        codes=exact_codes(request.question)
        if codes and not any(codes & exact_codes(e.get('text','')) for e in records):
            bundle.reason='unknown_code'
        branches={}
        try:
            if mode!='visual':
                branches['lexical']=bm25(request.question,records,limit=20)
                branches['semantic']=self.store.search(self.encoders.query(request.question,'text'),'text',request.groups,ids,20)
                _release(self.encoders)
            if mode!='text':
                query=self.ranking.visual_query(request.question)
                _release(self.ranking)
                branches['visual_text']=[h for h in self.store.search(query,'image',request.groups,ids,20)
                                         if h.get('figure_id') or h.get('extraction_method')=='rendered-page']
                if request.photo:
                    with Image.open(io.BytesIO(request.photo)) as photo:
                        # CLIP's image encoder shares the multilingual text vector space.
                        vector=self.encoders.encode_photo(photo)
                    _release(self.encoders)
                    branches['visual_photo']=[h for h in self.store.search(vector,'image',request.groups,ids,20)
                                              if h.get('figure_id') or h.get('extraction_method')=='rendered-page']
            for hits in branches.values():
                for rank,hit in enumerate(hits,1):
                    hit['rank']=rank
            bundle.branches=branches
            candidates={}
            for branch,hits in branches.items():
                for rank,hit in enumerate(hits,1):
                    key=(hit['build_id'],hit['id'])
                    candidate=candidates.setdefault(key,{**hit,'rrf':0.,'branch_ranks':{}})
                    candidate['rrf']+=1/(60+rank)
                    candidate['branch_ranks'][branch]=rank
            # Include captions/OCR on selected figure pages as text-reranker candidates.
            visual_pages={(h['build_id'],h['page']) for k,v in branches.items() if k.startswith('visual') for h in v[:5]}
            for e in records:
                if e['type']!='image' and (e['build_id'],e['page']) in visual_pages:
                    candidates.setdefault((e['build_id'],e['id']),{**e,'rrf':0.,'branch_ranks':{'visual_page_context':1}})
            textual=[h for h in sorted(candidates.values(),key=lambda h:-h['rrf'])
                     if h['type']!='image' and (not question_reference(h) or 'questions' in normalize(request.question))][:40]
            if rerank and textual:
                scores=self.ranking.scores(request.question,[table_context(h,request.question) for h in textual])
                for h,score in zip(textual,scores):
                    h['reranker_score']=float(score)
                # Exact codes and table records are inspectable tie-breakers, not confidence.
                textual.sort(key=lambda h:(bool(codes & exact_codes(h.get('text',''))) if codes else False,
                                           h.get('reranker_score',0),h['rrf']),reverse=True)
            else:
                textual.sort(key=lambda h:-h['rrf'])
            bundle.ranked=[{**h,'final_rank':i} for i,h in enumerate(textual,1)]
            bundle.pages=fuse_pages(bundle.ranked,*[v for k,v in branches.items() if k.startswith('visual')])
            self._assemble(request,bundle,candidates)
            if not bundle.evidence and not bundle.reason:
                bundle.reason='no_relevant_evidence'
            # Very low reranker values and no lexical evidence cannot support an answer.
            if textual and rerank and max(h.get('reranker_score',0) for h in textual)<.02 and not branches.get('lexical'):
                bundle.reason='no_relevant_evidence'
        finally:
            _release(self.encoders);_release(self.ranking)
        if self.scope(request)!=scope:
            raise RuntimeError('Source/access scope changed during retrieval. Search again.')
        return bundle

    def _assemble(self,request,bundle,candidates,max_chars=9000,max_images=2):
        remaining=max_chars;seen=set()
        for hit in bundle.ranked[:16]:
            content=table_context(hit,request.question)
            signature=normalize(content)
            if signature in seen or len(content)>remaining:
                continue
            seen.add(signature);remaining-=len(content)
            ref={k:hit[k] for k in ('id','document_id','revision','build_id','page','type')}
            bundle.evidence.append({**ref,'content':content,'extraction_method':hit.get('extraction_method','native'),
                                    'bbox':hit.get('bbox'),'parent_id':hit.get('parent_id')})
        images=[h for h in candidates.values() if h['type']=='image']
        # Source figures on well-ranked text pages get first choice; covers are excluded above.
        page_ranks={(p['build_id'],p['page']):i for i,p in enumerate(bundle.pages)}
        images.sort(key=lambda h:(page_ranks.get((h['build_id'],h['page']),999),-h['rrf']))
        for hit in images[:max_images]:
            ref={k:hit[k] for k in ('id','document_id','revision','build_id','page','type')}
            bundle.evidence.append({**ref,'content':hit.get('text','') or 'Rendu original de la page citée.',
                                    'figure_id':hit.get('figure_id'),'extraction_method':hit.get('extraction_method')})
            image = {**ref, 'bytes': self.store.asset_path(hit['build_id'], hit['asset']).read_bytes()}
            if 'figure_ocr' in hit:
                image['figure_ocr'] = hit['figure_ocr']
            bundle.images.append(image)

    def assert_current(self,request,bundle):
        # Compare inputs against the original scope first, so diagnostics can
        # distinguish a changed question/model from a changed catalog/access state.
        if request.request_id!=bundle.request_id or request.fingerprint(bundle.scope)!=bundle.request_fingerprint:
            raise StaleEvidenceError('request_changed')
        if self.scope(request)!=bundle.scope:
            raise StaleEvidenceError('source_scope_changed')
        current={(e['build_id'],e['id']) for e in self.store.authorized_elements(request.groups,request.document_ids)}
        if any((e['build_id'],e['id']) not in current for e in bundle.evidence):
            raise StaleEvidenceError('evidence_not_active')
