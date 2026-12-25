"""Reproduce the small source-annotated retrieval comparison without training models."""
from pathlib import Path
import json,time,resource
from maintidoc.config import PROJECT_ROOT,MODEL_LOCK
from maintidoc.storage import Store
from maintidoc.embeddings import LocalEncoders
from maintidoc.ranking import RankingModels
from maintidoc.retrieval import RetrievalEngine
from maintidoc.contracts import QuestionRequest

root=PROJECT_ROOT
source=json.loads((root/'benchmarks/phase2-cases.json').read_text())
cases=source['cases'];questions=[c['question'] for c in cases]
start=time.monotonic()
# Compute query vectors in batches once; comparisons reuse exactly the same encoders.
enc=LocalEncoders(MODEL_LOCK)
text_vectors=enc.encode_texts(questions);enc.release()
rank=RankingModels()
model=rank._load('visual_text')
image_vectors=model.encode(questions,batch_size=8,normalize_embeddings=True,show_progress_bar=False).tolist()
rank.release()
class QueryCache:
    def descriptors(self):return enc.descriptors()
    def query(self,q,modality):return dict(zip(questions,text_vectors))[q]
    def release(self):pass
class RankCache:
    def descriptors(self):return rank.descriptors()
    def visual_query(self,q):return dict(zip(questions,image_vectors))[q]
    def scores(self,q,passages):return rank.scores(q,passages)
    def release(self):pass
results=[]
with Store(root/'data/phase2-validation') as store:
    engine=RetrievalEngine(store,QueryCache(),RankCache())
    for i,case in enumerate(cases,1):
        request=QuestionRequest(question=case['question'],equipment=case['equipment'],document_ids=['SAN-MAN-001'])
        baseline=store.search(text_vectors[i-1],'text',['san-demo'],['SAN-MAN-001'],20)
        variants={'semantic_text_baseline':{'pages':list(dict.fromkeys(h['page'] for h in baseline)),
                                          'evidence':baseline[:16],'reason':None,'visual_hits':[]}}
        for mode,name,rerank in [('visual','multilingual_visual',False),('hybrid','hybrid_no_reranker',False),('hybrid','hybrid_reranked',True)]:
            b=engine.prepare(request,mode=mode,rerank=rerank)
            variants[name]={'pages':[p['page'] for p in b.pages],'evidence':b.evidence,'reason':b.reason,
                            'visual_hits':b.branches.get('visual_text',[])}
        metrics={}
        for name,result in variants.items():
            expected=case['expected_page'];kind=case['expected_type'];figure=case['expected_figure']
            metrics[name]={'page_recall_at_3':int(expected in result['pages'][:3]) if expected else None,
                           'expected_evidence_selected':int(any(e['id'] in case['reference_element_ids'] for e in result['evidence'])) if expected else None,
                           'figure_recall_at_3':int(any(e.get('figure_id')==figure for e in result['visual_hits'][:3])) if figure else None,
                           'reason':result['reason'],'top_pages':result['pages'][:3]}
        results.append({'case':case,'results':metrics})
        print(f"{i}/{len(cases)} {case['id']} {metrics['hybrid_reranked']}",flush=True)
rank.release()
summary={}
for variant in results[0]['results']:
    summary[variant]={}
    for metric in ['page_recall_at_3','expected_evidence_selected','figure_recall_at_3']:
        values=[r['results'][variant][metric] for r in results if r['results'][variant][metric] is not None]
        summary[variant][metric]={'numerator':sum(values),'denominator':len(values),'rate':round(sum(values)/len(values),4) if values else None}
report={'dataset':source,'summary':summary,'cases':results,'elapsed_seconds':round(time.monotonic()-start,2),
        'peak_python_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        'versions':{'base':enc.descriptors(),'ranking':rank.descriptors()},
        'metric_budget':'Semantic baseline retains up to 16 text candidates; enhanced bundles up to 16 deduplicated text candidates within 9000 chars plus two images. Figure access is an intentional modality difference; selected-evidence metrics are descriptive, not a controlled quality effect.',
        'scope':'Development regression set with agent-reviewed references. Independent human review and held-out validation pending. No model training. Batched cached query vectors; timings are not per-request latencies.'}
(root/'docs/reports/phase-02-benchmark.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(summary,indent=2))
