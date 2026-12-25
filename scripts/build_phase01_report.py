"""Render the Phase 1 handoff PDF from the recorded validation evidence."""
from pathlib import Path
import json
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Preformatted

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/reports/phase-01-implementation-report.pdf'
NAVY, TEAL, PALE = colors.HexColor('#14304B'), colors.HexColor('#087E8B'), colors.HexColor('#EFF5F8')
styles = getSampleStyleSheet()
styles.add(ParagraphStyle(name='TitleCustom', fontSize=29, leading=34, textColor=NAVY, spaceAfter=16))
styles.add(ParagraphStyle(name='SubtitleCustom', fontSize=12, leading=18, textColor=TEAL, spaceAfter=12))
styles.add(ParagraphStyle(name='BodyCustom', fontSize=9.5, leading=13.3, textColor=NAVY, spaceAfter=9))
styles.add(ParagraphStyle(name='SmallCustom', fontSize=8, leading=11, textColor=NAVY, spaceAfter=6))
styles.add(ParagraphStyle(name='HeadingCustom', fontSize=15, leading=19, textColor=TEAL, spaceBefore=10, spaceAfter=8))
styles.add(ParagraphStyle(name='CodeCustom', fontName='Courier', fontSize=8, leading=12, backColor=PALE, borderPadding=8, spaceAfter=12))
story=[]
def p(text, style='BodyCustom'):
    story.append(Paragraph(text, styles[style]))
def h(text): p(text,'HeadingCustom')
def table(rows, widths):
    header_style=ParagraphStyle('TableHeader',parent=styles['SmallCustom'],textColor=colors.white)
    wrapped=[[Paragraph(escape(str(cell)), header_style if i == 0 else styles['SmallCustom']) for cell in row] for i,row in enumerate(rows)]
    t=Table(wrapped,colWidths=widths,repeatRows=1,hAlign='LEFT')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),NAVY),('TEXTCOLOR',(0,0),(-1,0),colors.white),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,PALE]),('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6),('LINEBELOW',(0,0),(-1,0),1,TEAL)]))
    story.append(t);story.append(Spacer(1,10))
def newpage(): story.append(PageBreak())
def footer(c,doc):
    c.saveState();c.setStrokeColor(TEAL);c.line(20*mm,17*mm,190*mm,17*mm)
    c.setFont('Helvetica',8);c.setFillColor(NAVY);c.drawString(20*mm,12*mm,'MAINTIDOC SAN | Phase 1 | 05 November 2026');c.drawRightString(190*mm,12*mm,str(doc.page));c.restoreState()

validation=json.loads((ROOT/'docs/reports/phase-01-validation.json').read_text())
models=json.loads((ROOT/'config/model-lock.json').read_text())
xml=ET.parse(ROOT/'docs/reports/phase-01-tests.xml').getroot()
suite=xml.find('testsuite') if xml.tag=='testsuites' else xml
count=suite.attrib['tests']; failed=int(suite.attrib.get('failures',0))+int(suite.attrib.get('errors',0))

p('PHASE 01 / IMPLEMENTATION REPORT','SubtitleCustom')
p('A persistent document<br/>library for MaintiDoc','TitleCustom')
p('Project organization, source ingestion, versioned storage and retrieval','SubtitleCustom')
p('Prepared for the project owner. Scope: Phase 1 only. The implementation uses the existing Python 3.12 / uv project on an Apple Silicon Mac with 16 GB RAM.')
h('Delivered outcome')
p('The original single-file demo has been organized into reusable services. An explicit corpus manifest controls ingestion. Native PDF text, structured tables and original embedded images are preserved with document, revision, page and element identities. Text and image vectors are saved in local Qdrant; SQLite owns the active document version. Restarting the application reopens the same library.')
table([['Evidence','Recorded result'],['Automated verification',f'{count} tests; {failed} failures/errors. Real Qdrant with isolated fixtures, service lifecycle and Streamlit AppTest.'],['Source extraction','9 PDF pages; 141 native text blocks/chunks; 9 tables; 6 embedded images (cover + five figures).'],['Real encoder validation',validation['summary']],['Duplicate import',validation['reuse_summary']]], [46*mm,124*mm])
h('Work intentionally limited to Phase 1')
p('No OCR, new reranker, LangGraph workflow, MCP maintenance service, authentication, ticket creation or deployment platform was added. The previous optional Ollama generation path is retained, but a generation model was neither selected nor evaluated. Structural citation checking does not establish factual correctness.')
h('How the code is documented')
p('Modules explain their responsibility; public service methods describe inputs, behavior and failure boundaries. Comments explain decisions such as atomic activation and separate embedding spaces. Detailed operator instructions and lifecycle limitations are in docs/phase-01-storage.md.')

newpage();p('Architecture and project structure','TitleCustom')
table([['Location','Responsibility'],['app.py','Small Streamlit launcher.'],['src/maintidoc/config.py','Portable configuration and explicit corpus validation.'],['src/maintidoc/extraction.py','Native PDF text, tables, original images and warnings.'],['src/maintidoc/embeddings.py','Explicitly provisioned, revision-pinned CPU encoders; sequential loading.'],['src/maintidoc/storage.py','Qdrant vectors, SQLite catalog, publication, access filters and lifecycle.'],['src/maintidoc/service.py','Ingestion orchestration, persistent search, page fusion and evidence.'],['src/maintidoc/cli.py, ui.py','Administration commands and the French interface.'],['src/maintidoc/generation.py','Retained optional generation adapter from the original prototype.'],['config/, tests/, notebooks/','Corpus/model definitions, regression tests and preserved teaching notebook.'],['data/, docs/, phases/','Ignored generated library, documentation/reports and phase assignments.']], [65*mm,105*mm])
h('Storage choice and lifecycle')
p('Embedded Qdrant was selected for a small local library without a separate database server. SQLite records immutable source revisions, extraction/index builds and the active build pointer. Original PDFs and image bytes are stored under each build. A future shared service can migrate these boundaries to server Qdrant, PostgreSQL and object storage.')
p('Ingestion copies a frozen source, computes its SHA-256 and a configuration fingerprint, then extracts and embeds it. Identical active content/configuration is reused. New files and vectors are staged before a SQLite transaction activates them. A failed update leaves the previous build searchable. A conflicting revision or permission change rejects a stale publish.')
p('Deactivation removes a document from normal retrieval while retaining history. Rollback reactivates a complete historical build with current access groups. Explicit cleanup removes failed/interrupted staging artifacts; published history is retained. Closing a process does not delete the library.')
p('Search filters active, permitted build IDs before vector ranking. Page fusion includes document, revision and build identity. Encoder-profile checks prevent incompatible vector spaces from being mixed. Scope fingerprints clear stale UI results when source version, permissions or request parameters change.')

newpage();p('Verification and source inspection','TitleCustom')
table([['Check','Evidence and result'],['Persistence and ownership','A subprocess reopens the same library. A second simultaneous owner gets an actionable lock error.'],['Lifecycle failures','Injected vector-write and embedding failures preserve the prior active build. Successful updates switch retrieval to the new revision.'],['Identity and profiles','Two documents with identical page numbers remain distinct. Invalid dimensions, incompatible profiles and changed source bytes under the same revision are rejected.'],['Permissions and caching','Group changes alter the scope token, remove unauthorized results and invalidate stale retrieval. A mid-search scope change rejects mixed results.'],['UI behavior','Empty and indexed libraries render without downloading/loading models; source identity and inventory are visible.'],['Manual inspection','The five original diagrams on pages 2-6 were compared with their extracted images. Tables on pages 3 and 5 were visually checked against native cell extraction.']], [43*mm,127*mm])
h('Real encoder and restart run')
p(escape(validation['details']))
p('The first text result was a question-list page and the first image was the cover photo. The combined ranking found the alarm page first. These baseline ranking weaknesses are documented for Phase 2; persistence success is not a retrieval-quality claim.')
p('Text encoder: '+escape(models['text']['name'])+'; '+str(models['text']['dimensions'])+' dimensions.<br/>Pinned revision: '+models['text']['revision'],'SmallCustom')
p('Image encoder: '+escape(models['image']['name'])+'; '+str(models['image']['dimensions'])+' dimensions.<br/>Pinned revision: '+models['image']['revision'],'SmallCustom')
h('Source quality findings')
p('The manual cover states revision 1.1, while its appendix includes an indexing example with revision 1.0. The manifest uses 1.1 and preserves the original bytes and hash. This conflict is documented rather than silently changing the source.')
p('Native cell extraction preserved alarm identifiers such as AL-01 where the table detector changed spacing/order. Both native cell rows and raw detector rows are retained. Pages 7 and 9 contain vector drawings, potentially table lines; they are flagged for inspection rather than claimed as recovered diagrams. OCR and rendered vector-diagram recovery remain Phase 2 work.')
p('The test suite uses explicit synthetic encoders for deterministic lifecycle tests. The separate real-model run is a functionality check on one fictional manual, not a retrieval-quality benchmark or proof of diagnostic accuracy. PyMuPDF emitted deprecation warnings; the checks passed. uv reported a missing optional Hugging Face extra from an upstream dependency; package consistency and the actual embedding path were checked.')

newpage();p('Operation, limits and handoff','TitleCustom')
h('Run from the project folder')
story.append(Preformatted('uv sync --locked\nuv run maintidoc provision\nuv run maintidoc ingest\nuv run maintidoc inventory\nuv run maintidoc search "Que signifie AL-01 ?"\nuv run streamlit run app.py', styles['CodeCustom']))
p('Model provisioning is explicit and records exact commits. The validated library already exists locally; repeating ingest reuses its active build. Stop Streamlit before running CLI operations against the same data directory. Embedded Qdrant allows one owning process; never delete a live lock to bypass that restriction.')
h('Administrative operations')
story.append(Preformatted('uv run maintidoc ingest --force\nuv run maintidoc groups SAN-MAN-001 san-demo\nuv run maintidoc deactivate SAN-MAN-001\nuv run maintidoc rollback SAN-MAN-001 <build-id>\nuv run maintidoc cleanup\nuv run pytest -q', styles['CodeCustom']))
p('Update a source by changing its revision in config/corpus.json. Reindex unchanged source content with --force when needed. Group administration is trusted local configuration, not authenticated authorization. Do not expose this demonstration as a multi-user service.')
h('Practical limitations')
p('The corpus is one fictional nine-page manual. The UI uses the fixed san-demo group. Historical source access and administration are local trusted operations; complete authentication and secure cross-service access belong to Phase 5. The notebook is a preserved teaching reference, not the maintained production pipeline. Full notebook execution and Ollama answer generation were not tested as Phase 1 acceptance gates.')
p('Text and image encoders run on CPU and load sequentially to limit memory pressure. Their model weights live in the Hugging Face cache, outside source control. The original English-oriented CLIP visual query remains optional. Better multilingual visual retrieval, OCR, reranking and generation quality evaluation belong to Phase 2.')
h('Files to use for the next assignment')
p('Start with phases/02-retrieval-and-evidence.md and docs/phase-01-storage.md. The machine-readable execution evidence is docs/reports/phase-01-validation.json. Library metadata, vectors, originals and image assets are under data/. Reusable entry points are ingest(), search(), Store and LocalEncoders.')
p('Implementation references: official Qdrant Python client documentation (github.com/qdrant/qdrant-client), Qdrant filtering documentation (qdrant.tech/documentation/search/filtering/), and the supplied Phase 1 brief. No later phase has been implemented.','SmallCustom')
OUT.parent.mkdir(parents=True, exist_ok=True)
SimpleDocTemplate(str(OUT),pagesize=(210*mm,297*mm),leftMargin=20*mm,rightMargin=20*mm,topMargin=20*mm,bottomMargin=23*mm,title='MaintiDoc SAN - Phase 1 implementation report',author='MaintiDoc project').build(story,onFirstPage=footer,onLaterPages=footer)
print(OUT)
