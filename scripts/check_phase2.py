"""Real local Phase 2 retrieval/answer smoke checks; use an isolated library."""
import json,resource,time,threading,sys
from pathlib import Path
import psutil
from maintidoc.config import PROJECT_ROOT,MODEL_LOCK
from maintidoc.contracts import QuestionRequest
from maintidoc.storage import Store
from maintidoc.embeddings import LocalEncoders
from maintidoc.ranking import RankingModels
from maintidoc.retrieval import RetrievalEngine
from maintidoc.answering import answer_request
from ollama import Client

root=PROJECT_ROOT;output=root/'docs/reports/phase-02-smoke.json'
peak={'python_rss_bytes':0,'ollama_processes_rss_bytes':0,'ollama_allocated_model_bytes':0};stop=threading.Event()
def monitor():
    while not stop.wait(.2):
        peak['python_rss_bytes']=max(peak['python_rss_bytes'],psutil.Process().memory_info().rss)
        rss=0
        for p in psutil.process_iter(['name','memory_info']):
            try:
                if 'ollama' in (p.info['name'] or '').lower():rss+=p.info['memory_info'].rss
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
        peak['ollama_processes_rss_bytes']=max(peak['ollama_processes_rss_bytes'],rss)
        try:
            active=Client(timeout=2).ps().models
            peak['ollama_allocated_model_bytes']=max(peak['ollama_allocated_model_bytes'],sum(m.size for m in active))
        except Exception:
            pass
thread=threading.Thread(target=monitor,daemon=True);thread.start()
client=Client(timeout=180);records=[]
try:
    with Store(root/'data/phase2-validation') as store:
        engine=RetrievalEngine(store,LocalEncoders(MODEL_LOCK),RankingModels())
        request=QuestionRequest(question='Que signifie le code AL-01 ?',equipment='SAN-LAB-2000',document_ids=['SAN-MAN-001'],model='qwen3:8b',rerank=True)
        start=time.monotonic();bundle=engine.prepare(request)
        print('RERANKED',[(h['page'],h['type'],h.get('reranker_score')) for h in bundle.ranked[:5]],flush=True)
        result=answer_request(engine,request,bundle,client=client)
        records.append({'case':'text-alarm','elapsed_seconds':round(time.monotonic()-start,2),'answer':result.answer.model_dump(),
                        'support_checks':result.support_checks,'versions':result.versions,'error':result.error,
                        'ranked':[{'id':h['id'],'page':h['page'],'score':h.get('reranker_score')} for h in bundle.ranked[:8]]})
        print('TEXT',result.answer.status,result.error,flush=True)
        if '--text-only' in sys.argv:
            output.with_name('phase-02-text-smoke.json').write_text(json.dumps({'cases':records,'measurements':peak},ensure_ascii=False,indent=2)+'\n')
            raise SystemExit(0)
        # A source figure is used as a synthetic photo fixture, never presented as real equipment.
        image=next(e for e in store.authorized_elements(['san-demo']) if e.get('figure_id')=='FIG-04')
        photo=store.asset_path(image['build_id'],image['asset']).read_bytes()
        request=QuestionRequest(question='Que signifie AL-01 ? Observer aussi les couleurs, sans diagnostiquer la photo.',equipment='SAN-LAB-2000',
                                document_ids=['SAN-MAN-001'],photo=photo,model='qwen3:8b',vision_model='maintidoc-qwen3-vl:2b',rerank=True)
        start=time.monotonic();bundle=engine.prepare(request)
        # First visual smoke test uses one user image and textual source evidence.
        bundle.images=[];bundle.evidence=[e for e in bundle.evidence if e['type']!='image']
        result=answer_request(engine,request,bundle,client=client)
        records.append({'case':'synthetic-photo-from-manual','elapsed_seconds':round(time.monotonic()-start,2),
                        'answer':result.answer.model_dump(),'used_images':result.used_images,'support_checks':result.support_checks,
                        'versions':result.versions,'error':result.error})
        print('VISION',result.answer.status,result.error,flush=True)
        from PIL import Image,ImageDraw
        import io
        unrelated=Image.new('RGB',(400,200),'white');ImageDraw.Draw(unrelated).text((20,60),'FLOWER / NOT EQUIPMENT',fill='purple',font_size=24)
        buffer=io.BytesIO();unrelated.save(buffer,format='PNG')
        request=QuestionRequest(question='Quelle est la cause de panne sur cette photo ?',photo=buffer.getvalue(),equipment='SAN-LAB-2000',document_ids=['SAN-MAN-001'],model='qwen3:8b',vision_model='maintidoc-qwen3-vl:2b',rerank=True)
        start=time.monotonic();bundle=engine.prepare(request);result=answer_request(engine,request,bundle,client=client)
        records.append({'case':'synthetic-irrelevant-photo','elapsed_seconds':round(time.monotonic()-start,2),'answer':result.answer.model_dump(),'error':result.error})
        print('IRRELEVANT',result.answer.status,result.error,flush=True)
finally:
    stop.set();thread.join()
report={'date':'2026-11-05','cases':records,'measurements':peak,'hardware':'Apple Silicon, 16 GB unified memory',
        'scope':'Three functional examples with experimental reranking enabled, not a general accuracy/safety or latency benchmark. Ollama RSS is shared process usage.'}
output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(output)
