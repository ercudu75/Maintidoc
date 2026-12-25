"""Create the Phase 2 handoff PDF from checked execution records."""
from pathlib import Path
import json,xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,Preformatted,PageBreak
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib.units import mm

root=Path(__file__).resolve().parents[1]
reports=root/'docs/reports'
smoke=json.loads((reports/'phase-02-smoke.json').read_text())
benchmark=json.loads((reports/'phase-02-benchmark.json').read_text())
suite=ET.parse(reports/'phase-02-tests.xml').getroot().find('testsuite')
navy=colors.HexColor('#15324B');teal=colors.HexColor('#087E8B');pale=colors.HexColor('#EFF5F8')
styles=getSampleStyleSheet()
styles.add(ParagraphStyle(name='Title2',fontSize=27,leading=32,textColor=navy,spaceAfter=16))
styles.add(ParagraphStyle(name='Body2',fontSize=10,leading=14,textColor=navy,spaceAfter=10))
styles.add(ParagraphStyle(name='PhaseHeading2',fontSize=15,leading=19,textColor=teal,spaceBefore=10,spaceAfter=9))
styles.add(ParagraphStyle(name='Small2',fontSize=8.5,leading=12,textColor=navy))
styles.add(ParagraphStyle(name='Header2',fontSize=9,leading=12,textColor=colors.white))
styles.add(ParagraphStyle(name='Code2',fontName='Courier',fontSize=8,leading=12,spaceAfter=12))
story=[]
def p(s,style='Body2'):story.append(Paragraph(s,styles[style]))
def h(s):p(s,'PhaseHeading2')
def table(rows,widths=(48*mm,122*mm)):
    data=[[Paragraph(escape(str(v)),styles['Header2' if i==0 else 'Small2']) for v in row] for i,row in enumerate(rows)]
    t=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),navy),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,pale]),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
    story.append(t);story.append(Spacer(1,10))
def footer(c,doc):
    c.setStrokeColor(teal);c.line(20*mm,17*mm,190*mm,17*mm)
    c.setFont('Helvetica',8);c.setFillColor(navy);c.drawString(20*mm,12*mm,'MAINTIDOC SAN | Phase 2 | 05 November 2026');c.drawRightString(190*mm,12*mm,str(doc.page))

p('Phase 2: retrieval and<br/>evidence-backed answers','Title2')
p('Implementation report - local prototype, one fictional SAN manual.','PhaseHeading2')
p('The Phase 1 library now supports hybrid keyword, semantic and visual retrieval, multilingual reranking, scanned-page OCR, optional request photos, and claim-linked structured answers. The default answer model remains qwen3:8b; optional vision is a separate bounded photo helper. Phase 3 orchestration has not been started.')
table([['Area','Delivered behavior'],['Input','French question, optional confirmed equipment and bounded in-memory JPEG/PNG/WebP photo. Photos are not indexed as authoritative manuals.'],['Retrieval','BM25 preserves exact alarm codes; BGE-M3 retrieves text; multilingual CLIP text queries and photo vectors search original image vectors.'],['Evidence','Separate branch/final ranks, complete matching table rows and headers, deduplicated bounded text, technical figures instead of cover images.'],['Extraction','Local French/English Tesseract OCR with page/box provenance; vector-page rendering labeled accurately; long-table row chunks.'],['Answer checks','Strict typed responses; exact source identities; claim-to-source links; fallible second support review; stale input/scope rejection.'],['Interface','French Text/Vision modes, photo upload, source previews, clarification/error states and downloadable answer JSON.']])
h('Model profiles and memory policy')
p('The added multilingual CLIP query encoder and mMARCO MiniLM cross-encoder are pinned to exact commits. No reranker training was performed. CPU models load in sequence and release before generation. One image is processed at a time. Retrieval and answer traces record model, prompt and index versions.')
p('The original qwen3-vl:2b profile used a thinking renderer that ignored think=False locally. The project-only maintidoc-qwen3-vl:2b helper alias reuses its installed weights with the instruct renderer/parser. Original user model tags remain intact. Provisioning and the Modelfile are recorded in the operating guide.')

story.append(PageBreak());p('Verification and measured results','Title2')
p(f"Automated checks: <b>{suite.attrib['tests']} tests</b>, {suite.attrib['failures']} failures and {suite.attrib['errors']} errors. Tests include real OCR and vector-page fixtures, exact-code/table handling, permissions before ranking, stale photos/models/scope, malformed answers, wrong citations, contradictions and irrelevant photos.")
h('Development retrieval comparison')
rows=[['Variant','Page found in top 3','Figure found in top 3']]
for key,label in [('semantic_text_baseline','Semantic text'),('multilingual_visual','Multilingual visual'),('hybrid_no_reranker','Hybrid, no reranker'),('hybrid_reranked','Hybrid + reranker')]:
 s=benchmark['summary'][key];a=s['page_recall_at_3'];b=s['figure_recall_at_3']
 rows.append([label,f"{a['numerator']}/{a['denominator']}",f"{b['numerator']}/{b['denominator']}"])
table(rows,(74*mm,48*mm,48*mm))
p('The set has 22 scenarios, including 20 source-backed questions and two missing-code/equipment cases. References were authored and checked by the implementation agent; independent human review is pending. This is a development regression set on one nine-page fictional manual, not held-out generalization evidence.')
p('With exact target element IDs, the hybrid bundle retained a target reference in 20/20 cases without reranking and 19/20 with reranking. Their budgets and modality differences are documented; this coverage does not isolate a reranker effect. Reranking regressed page-at-3 coverage from 18/20 to 17/20. The result is retained explicitly, and the reranker is optional/off by default. Further data and evaluation are needed before claiming broad improvement.')
h('Live local model checks')
rows=[['Case','Observed outcome']]
for case in smoke['cases']:
 a=case['answer'];detail=f"{a['status']} - {case.get('elapsed_seconds','?')} seconds"
 if case.get('error'):detail+=' - '+case['error'][:160]
 rows.append([case['case'],detail])
table(rows)
measure=smoke.get('measurements',{})
p('Observed peak Python RSS: '+str(round(measure.get('python_rss_bytes',0)/1024**3,2))+' GiB. Peak reported Ollama model allocation: '+str(round(measure.get('ollama_allocated_model_bytes',0)/1024**3,2))+' GiB. These are separate measures, not a sum of simultaneous physical memory. The system has 16 GB unified memory. Timings include model loading and multiple checks, not p95 latency.','Small2')

story.append(PageBreak());p('Operation and handoff','Title2')
h('Restart the application after the code update')
story.append(Preformatted('cd /path/to/MaintiDoc_SAN\nuv sync --locked\nuv run maintidoc provision --phase2\nuv run maintidoc provision --vision\nuv run streamlit run app.py',styles['Code2']))
p('Stop the previous Streamlit process before starting the updated one. Keep one Qdrant owner per data directory. Ingestion can run from the app sidebar; separate CLI maintenance requires the app to be stopped. The added models and OCR data are already provisioned on this Mac.')
h('What to try')
p('Ask “Que signifie AL-01 ?” in Text mode; inspect the complete alarm row and its page. Ask about an orange indicator without a code; expect clarification. For an optional photo, select Vision mode: the 2B helper classifies the image and reports unconfirmed colors; qwen3:8b generates the source-cited answer. A text-only model receiving a photo asks for a code or vision mode. Unknown equipment, missing codes and conflicting exact-code meanings produce limited answers.')
h('Interpret the checks accurately')
p('Source membership and strict formatting are deterministic checks. The support reviewer is another model: its supported verdict is fallible. It selects source spans; the server copies exact quotes. If no span is selected, the full bounded cited context is labeled instead. An expert still needs to review whether the evidence truly supports the claims. No diagnostic guarantee or production authentication is claimed.')
p('OCR is machine transcription and may miss text. Vector evidence is a full-page rendering where needed, not a fabricated original diagram. Photos are temporary observations; model observations are visibly labeled as unconfirmed. The notebook remains a labeled Phase 1 walkthrough rather than duplicating the maintained Phase 2 interface.')
h('Reproduce and continue')
story.append(Preformatted('uv run maintidoc --data-dir data/phase2-validation ingest\nuv run python scripts/benchmark_phase2.py\nuv run python scripts/check_phase2.py\nuv run pytest -q',styles['Code2']))
p('The main library was owned by a running app during development, so real-model validation used a separate library from the same approved manual. It did not replace the live app database. Read docs/phase-02-retrieval.md, the JSON execution records and phases/03-agent-orchestration.md before assigning the next phase.')
p('Artifacts: phase-02-tests.xml, phase-02-benchmark.json and phase-02-smoke.json under docs/reports. Source/model provenance is in config and the recorded index build metadata. Official model/OCR/renderer references are linked in the operating guide.','Small2')
output=reports/'phase-02-implementation-report.pdf'
SimpleDocTemplate(str(output),pagesize=(210*mm,297*mm),leftMargin=20*mm,rightMargin=20*mm,topMargin=20*mm,bottomMargin=23*mm,title='MaintiDoc SAN - Phase 2 report').build(story,onFirstPage=footer,onLaterPages=footer)
print(output)
