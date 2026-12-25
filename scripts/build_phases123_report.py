"""Build the requested French explanation from implemented code and saved checks."""
from pathlib import Path
import json
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Image, KeepTogether
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / 'docs/reports'
NOTEBOOK = json.loads((ROOT / 'data/notebook_explanations/phase-03/phase-03-notebook-results.json').read_text())
NORMAL = json.loads((REPORTS / 'phase-03-real-default.json').read_text())
LAB = json.loads((REPORTS / 'phase-03-real-lab.json').read_text())
SUITE = ET.parse(REPORTS / 'phase-03-tests.xml').getroot().find('testsuite')
BENCHMARK = json.loads((REPORTS / 'phase-02-benchmark.json').read_text())
OUTPUT = REPORTS / 'maintidoc-phases-01-02-03-approche-et-outils.pdf'

# Unicode fonts keep French accents and punctuation readable across PDF viewers.
font_root = Path('/System/Library/Fonts/Supplemental')
pdfmetrics.registerFont(TTFont('Doc', str(font_root / 'Arial.ttf')))
pdfmetrics.registerFont(TTFont('DocBold', str(font_root / 'Arial Bold.ttf')))
pdfmetrics.registerFontFamily('Doc', normal='Doc', bold='DocBold', italic='Doc', boldItalic='DocBold')
NAVY, TEAL, PALE, GOLD = map(colors.HexColor, ['#17334B','#087F8C','#EEF5F7','#FFF2D9'])
styles = getSampleStyleSheet()
for name,size,leading in [('BodyDoc',10,14),('SmallDoc',8.3,11.2),('HeadDoc',18,23),('SubDoc',12,16),('TitleDoc',30,36),('HeaderDoc',8.5,11.5)]:
    styles.add(ParagraphStyle(name=name, fontName='DocBold' if name in {'HeadDoc','SubDoc','TitleDoc','HeaderDoc'} else 'Doc',
        fontSize=size, leading=leading, textColor=colors.white if name=='HeaderDoc' else NAVY,
        spaceAfter=9 if name!='SmallDoc' else 4,
        spaceBefore=9 if name in {'HeadDoc','SubDoc'} else 0))
story=[]

def p(text,style='BodyDoc'):
    story.append(Paragraph(text,styles[style]))
def h(text): p(text,'SubDoc')
def page(kicker,title):
    if story: story.append(PageBreak())
    p(kicker.upper(),'SmallDoc');p(title,'HeadDoc')
def table(rows,widths=(43*mm,129*mm)):
    data=[[Paragraph(escape(str(cell)).replace('\n','<br/>'),styles['HeaderDoc' if i==0 else 'SmallDoc']) for cell in row] for i,row in enumerate(rows)]
    t=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),NAVY),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,PALE]),
        ('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),
        ('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    story.extend([t,Spacer(1,9)])
def callout(title,text):
    content=[Paragraph(title,styles['SubDoc']),Paragraph(text,styles['BodyDoc'])]
    t=Table([[content]],colWidths=[172*mm])
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),GOLD),('LEFTPADDING',(0,0),(-1,-1),11),
                           ('RIGHTPADDING',(0,0),(-1,-1),11),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),3)]))
    story.extend([t,Spacer(1,10)])
def link(label,url): return f'<link href="{escape(url)}" color="#087F8C">{escape(label)}</link>'
def footer(canvas,doc):
    canvas.setStrokeColor(TEAL);canvas.line(19*mm,17*mm,191*mm,17*mm)
    canvas.setFont('Doc',8);canvas.setFillColor(NAVY)
    canvas.drawString(19*mm,12*mm,'MAINTIDOC SAN  |  Phases 1, 2 et 3  |  19 novembre 2026')
    canvas.drawRightString(191*mm,12*mm,str(doc.page))

page('Approche du projet','Comprendre MaintiDoc')
p('De la bibliothèque documentaire<br/>au workflow contrôlé','TitleDoc')
p('Problème, solution, choix des outils et résultats réels des trois premières phases.','SubDoc')
h('Le problème à résoudre')
p('Un technicien doit retrouver une information précise dans des PDF : codes d’alarme, tableaux, procédures et schémas. Une recherche de mots seule peut manquer une formulation équivalente. Une réponse générée sans documents peut inventer une explication. Une photo de voyant peut aussi être ambiguë.')
h('La solution construite')
p('MaintiDoc prépare une bibliothèque traçable, recherche des preuves autorisées, puis produit une réponse en français avec les pages utilisées. L’orchestrateur choisit quand rechercher, demander une précision ou s’arrêter. Il conserve le contexte d’une demande sans lui donner le pouvoir d’intervenir sur un équipement.')
table([['Phase','Question à laquelle elle répond'],
       ['1 - Stockage','Comment conserver les documents, leurs versions, leurs images et leurs vecteurs sans reconstruire tout l’index à chaque lancement ?'],
       ['2 - Recherche et réponse','Comment trouver les bons éléments et relier chaque affirmation à une source réellement récupérée ?'],
       ['3 - Orchestration','Comment enchaîner ces opérations de manière explicite, reprendre après une précision et arrêter un traitement trop long ou invalide ?']])
callout('Exemple fil conducteur','« Que signifie AL-01 ? » conduit au tableau de la page 5 : chemin Fibre Channel dégradé, état orange, références DIAG-FC-01 et FIG-02. « Pourquoi le voyant est orange ? » demande davantage de contexte : la couleur seule ne suffit pas.')
p('Périmètre réel : un manuel pédagogique fictif SAN-LAB 2000, neuf pages, sur un Mac Apple Silicon de 16 Go. Les tickets, MCP, l’authentification complète et le déploiement de production sont des étapes ultérieures.','SmallDoc')

page('Phase 1','Une bibliothèque durable et traçable')
p('Le PDF est extrait en blocs de texte, tableaux et images. Chaque élément conserve son document, sa révision, sa page et son identifiant. Le manuel utilisé fournit 141 blocs textuels, neuf tableaux et six images incorporées, dont cinq figures techniques ; la couverture ne devient pas une figure technique.')
table([['Composant','Problème résolu et choix retenu'],
       ['PyMuPDF','Extraire le texte natif, les cellules des tableaux, les images et leurs positions. Une extraction n’est pas automatiquement une interprétation correcte ; les avertissements et les cellules d’origine restent inspectables.'],
       ['BGE-M3 / CLIP','Transformer textes et images en représentations numériques recherchables. Texte/tableaux : 1024 dimensions. Images : 512 dimensions. Ces espaces restent séparés.'],
       ['SQLite + fichiers','SQLite conserve les documents, builds, droits locaux et pointeurs actifs. Les PDF originaux et images restent des fichiers. Le SHA-256 identifie les octets utilisés.'],
       ['Qdrant + Docker','Conserver et interroger les vecteurs via un service local persistant. Les vecteurs vivent dans un volume Docker ; le catalogue et les originaux restent dans data/.']])
h('Pourquoi Qdrant ?')
p('Le projet a besoin d’une recherche par similarité, de collections séparées et d’un filtrage par builds actifs autorisés. Qdrant fournit cette interface spécialisée [R1]. Le passage au serveur Docker supprime le verrou à propriétaire unique du précédent mode embarqué et permet au notebook, au CLI et à l’interface d’utiliser le même serveur.')
p('Chaque bibliothèque possède un namespace stable enregistré dans son catalogue SQLite. La bibliothèque de l’application, celle des notebooks et les données de validation ne mélangent donc pas leurs collections. Le volume Docker conserve les vecteurs au redémarrage ; il ne sauvegarde pas les PDF et SQLite à leur place.')
h('Pourquoi pas uniquement un index local ou PGVector ?')
p('Un index local reste utile pour les tests isolés ; le service Qdrant répond ici au besoin de partager l’accès aux vecteurs. PGVector serait une alternative valable avec PostgreSQL. Qdrant a été retenu dans cette architecture pour séparer la recherche vectorielle du catalogue local, pas à la suite d’un benchmark prouvant une supériorité universelle.')
p('Les fichiers et vecteurs sont préparés avant l’activation du build. Un import identique réutilise l’index ; une panne conserve l’ancien build actif. Désactivation et rollback gardent l’historique. Une sauvegarde cohérente doit préserver à la fois les vecteurs Qdrant et les fichiers/catalogues locaux.','SmallDoc')

page('Phase 2','Trouver des preuves avant de répondre')
p('RAG signifie ici : récupérer des éléments documentaires, puis les fournir au générateur. Le modèle ne reçoit pas la totalité du manuel à chaque question. La provenance des éléments retenus permet de revenir à la page exacte.')
table([['Méthode','Ce qu’elle apporte dans MaintiDoc'],
       ['BM25 et codes exacts','Retrouver des mots et identifiants précis, par exemple AL-01, et éviter de confondre des codes voisins. Les en-têtes et la ligne complète d’un tableau sont conservés.'],
       ['BGE-M3','Chercher une proximité de sens entre une question française et un passage documentaire, même si leurs mots diffèrent. Le modèle est multilingue [R2].'],
       ['CLIP multilingue','Relier une question française à des figures dans un espace compatible avec les vecteurs d’images ; une photo peut aussi servir de requête de similarité [R3].'],
       ['Tesseract OCR','Récupérer du texte lorsque la page est scannée. Chaque ligne conserve sa page et sa boîte source. La confiance OCR concerne les caractères, pas la certitude d’un diagnostic.'],
       ['Fusion RRF','Combiner les rangs de plusieurs branches sans comparer directement leurs scores numériques. Le résultat sert au classement, pas à afficher un pourcentage de confiance.'],
       ['Reranker multilingue','Relire ensemble question et passage pour proposer un autre classement. Il reste expérimental, désactivé par défaut : le benchmark initial a montré une régression. Aucun fine-tuning n’a été réalisé.']])
h('Deux modèles, deux rôles')
p('<b>Qwen3:8b</b>, appelé par Ollama, rédige la réponse depuis les textes et tableaux. Il est utilisé comme modèle textuel, avec un format JSON contraint. <b>Qwen3-VL 2B</b>, via le profil local maintidoc-qwen3-vl:2b, est une aide visuelle facultative : catégorie d’image et couleurs visibles, marquées non confirmées. Il ne déduit pas à lui seul une cause de panne.')
h('Pourquoi vérifier après génération ?')
p('Pydantic vérifie le format. Le code vérifie les identifiants de document, révision, build, page et élément. Les affirmations doivent être reliées aux sources fournies. Une seconde passe du modèle examine leur soutien ; les extraits affichés sont recopiés depuis les sources. Cette revue reste faillible et ne remplace pas une vérification humaine.')
p('Le benchmark de développement comporte 22 scénarios sur ce seul manuel. La présence d’une page pertinente n’est pas la justesse d’une réponse finale. Les références attendent une revue humaine indépendante ; elles ne démontrent pas une généralisation à d’autres équipements.','SmallDoc')

page('Phase 3','Un agent qui sait quand poursuivre et s’arrêter')
p('Sans orchestration explicite, une interface peut appeler la recherche puis le modèle sans savoir gérer un équipement manquant, une contradiction, une interruption ou un résultat périmé. LangGraph encode ces décisions en nœuds et transitions inspectables [R4, R5].')
diagram = ROOT / 'data/notebook_explanations/phase-03/phase-03-workflow.png'
story.append(Image(str(diagram), width=172*mm, height=86*mm))
h('La clarification devient une vraie pause')
p('Une demande sans modèle confirmé reçoit une question précise. LangGraph sauvegarde son état dans SQLite et attend. La réponse de l’utilisateur reprend le même ID de demande : les droits sont revérifiés et les preuves sont recherchées à nouveau. Une ancienne réponse n’est pas réutilisée comme si la question n’avait pas changé.')
table([['Contrôle','Solution mise en œuvre'],
       ['Propriétaire et fraîcheur','Sujet et code de session locale liés à un ID explicite ; groupes issus de l’adaptateur, jamais d’une sortie modèle. Recontrôle des sources avant génération, restitution et nouvel affichage.'],
       ['Budgets','60 secondes de travail automatique cumulé, six appels modèle au plus, une seule relance transitoire et trois clarifications au plus. L’attente humaine est exclue, les appels précédents restent comptés.'],
       ['Annulation réelle','Les étapes lourdes sont des sous-processus fixes. Le parent contrôle le temps et termine l’enfant à l’échéance ou sur annulation. Une sortie partielle ne bloque pas la lecture du protocole.'],
       ['Sorties explicites','Réponse validée, clarification, preuves insuffisantes ou erreur typée. Pas de boucle de régénération d’une réponse invalide. Historique et ticket sont déclarés indisponibles.']])
p('L’agent ne choisit pas une fonction arbitraire et n’exécute aucun code produit par un modèle. Une contradiction non résolue reste une contradiction ; une précision utilisateur ne modifie pas l’autorité des documents.','SmallDoc')

page('Les outils et leur utilité','Pourquoi ces briques d’ingénierie ?')
table([['Outil','Problème concret résolu / limite du choix'],
       ['uv + Python 3.12','Installer un environnement cohérent avec pyproject.toml et uv.lock. Les poids des modèles sont provisionnés séparément pour éviter des téléchargements cachés pendant une recherche.'],
       ['Sentence Transformers / PyTorch','Charger localement les encodeurs BGE/CLIP et le cross-encoder. Le chargement successif sur CPU limite la pression mémoire ; les modèles sont libérés avant la génération.'],
       ['Hugging Face Hub','Préparer les fichiers des encodeurs à des révisions enregistrées. Ce téléchargement explicite sert à reproduire les profils vectoriels utilisés.'],
       ['Ollama','Servir les modèles Qwen installés via une API locale. Le projet utilise les capacités et le schéma JSON du client [R6], sans nécessiter une clé d’API cloud pour ces inférences.'],
       ['Pydantic','Valider questions, photos, réponses et clarifications ; refuser les champs de groupes ou de commandes dans une réponse de clarification. La forme valide ne prouve pas le sens.'],
       ['LangGraph','Définir le graphe, ses pauses et ses checkpoints. Le workflow réutilise les services de Phase 2 plutôt que reconstruire toute la recherche autour d’un nouveau framework.'],
       ['LangChain Core','Fondation de composants et de types utilisée par LangGraph. Le client Ollama existant est conservé ; aucun changement de wrapper LLM n’est imposé pour uniformiser les noms.'],
       ['Streamlit','Fournir l’interface : question, photo, état, précisions, annulation, preuves et téléchargement du résultat. La tâche lourde fonctionne en arrière-plan, une à la fois sur ce Mac.'],
       ['Jupyter / nbformat / nbclient','Un notebook distinct par phase, avec explications, code, résultats sauvegardés et exécution dans un noyau neuf. Il appelle les vrais services et étiquette les simulations.'],
       ['pytest','Vérifier les branches et protections reproductibles, avec doubles déterministes et sous-processus réels. Les tests ne remplacent pas un jeu d’évaluation humain élargi.']])
h('Bibliothèques de support et composants historiques')
p('Pillow valide et normalise les photos ; NumPy manipule les tableaux de vecteurs ; pandas présente les tableaux pédagogiques ; Matplotlib produit les schémas ; ReportLab génère ce PDF. SQLite sert à la fois au catalogue documentaire et, dans une base séparée, aux checkpoints du workflow.')
p('LlamaIndex reste une dépendance historique déclarée. Dans le chemin actuel, les services de recherche utilisent directement Sentence Transformers et Qdrant ; ce rapport ne lui attribue pas une étape du graphe qu’il n’exécute pas. FastAPI, PostgreSQL, MinIO et MLflow figuraient dans le périmètre plus large : ils ne sont pas présentés comme déployés ici.','SmallDoc')

page('Vérification','Ce qui a été réellement observé')
tests=int(SUITE.attrib['tests']); skipped=int(SUITE.attrib.get('skipped',0)); failures=int(SUITE.attrib['failures']); errors=int(SUITE.attrib['errors'])
p(f'La suite enregistrée contient <b>{tests} tests</b> : {tests-skipped-failures-errors} réussis, {skipped} ignorés, {failures} échecs et {errors} erreurs. Les résultats ci-dessous séparent les fixtures de contrôle des inférences réelles.')
table([['Type de preuve','Observation et portée'],
       ['Tests du workflow','Réponse directe, contexte manquant, reprise dans un autre processus, session étrangère, droits modifiés, contradiction, absence de preuve, modèle indisponible et réponse/citation invalide.'],
       ['Limites et interface','Fin d’un vrai sous-processus lent ; lecture partielle non bloquante ; annulation, attente humaine exclue, compteur d’appels, TTL, demande dupliquée et changement de question dans Streamlit.'],
       ['Notebook Phase 3','12 cellules de code exécutées. Cas négatifs simulés étiquetés et essai réel du profil normal. Le cas réel de ce notebook a renvoyé : '+str(NOTEBOOK['real']['error'])+'.'],
       ['Anciennes phases','Les tests d’extraction, de stockage, de génération et d’intégration Qdrant sont conservés dans la même suite. Les anciennes mesures de recherche restent des références historiques.']])
rows=[['Essai réel Qwen3:8b','Résultat','Travail / appels'],
      ['Profil normal - 60 s', NORMAL['response']['status']+' / '+str(NORMAL['error']),f"{NORMAL['elapsed']:.2f} s / {NORMAL['calls']}"],
      ['Profil laboratoire explicite - 180 s',LAB['response']['status']+' / '+str(LAB['error'] or 'aucune erreur'),f"{LAB['elapsed']:.2f} s / {LAB['calls']}"]]
table(rows,(72*mm,64*mm,36*mm))
callout('Limite importante à retenir','Le parcours complet a répondu en environ 121 secondes dans le profil laboratoire. Le profil normal reste à 60 secondes et s’est arrêté sans afficher d’affirmation partielle. Une réponse complète avec revue en moins de 60 secondes n’est donc pas démontrée sur cette machine.')
h('Réponse réelle obtenue dans le profil laboratoire')
p(escape(LAB['response']['answer']))
p('Les citations enregistrées pointent vers SAN-MAN-001, révision 1.1, page 5, tableau et texte. La revue automatique a soutenu les affirmations. Ce seul exemple n’établit ni une précision générale, ni une latence p95, ni une validation humaine indépendante. La branche photo de Phase 2 n’a pas été réévaluée en réel dans cette phase.','SmallDoc')

page('Exploitation et suite','Comment utiliser et comprendre les limites')
h('Démarrage')
table([['Étape','Commande / action'],
       ['Environnement','uv sync --locked'],
       ['Base vectorielle','docker compose up -d --wait qdrant'],
       ['Modèles et OCR','uv run maintidoc provision --phase2 ; Ollama démarré avec qwen3:8b installé. Préparation vision seulement si souhaitée.'],
       ['Interface','uv run streamlit run app.py ; choisir Orchestration contrôlée (phase 3).'],
       ['Notebook','Ouvrir 03-orchestration-controlee.ipynb, choisir le noyau MaintiDoc SAN et exécuter toutes les cellules. Bibliothèque réelle : data/phase2-validation.'],
       ['Reprise','Conserver le code de session locale et l’ID de demande. Après redémarrage, charger cet ID et fournir la précision. Aucun accès par « dernière conversation globale ».']])
h('Données locales et durée de conservation')
p('Le catalogue documentaire et les originaux restent dans data/. Les checkpoints et les photos temporaires de l’application résident sous data/workflow/. Les traces ne contiennent pas les photos, les questions brutes ni les prompts complets ; les checkpoints de reprise contiennent toutefois la question et les extraits nécessaires, sans chiffrement applicatif.')
p('L’accès à une demande expirée est refusé après 24 heures. L’effacement intervient au prochain nettoyage ou à la prochaine ouverture du service. Les photos sont également supprimées à la fin ou à l’annulation. Un code de session locale permet l’isolation de démonstration ; l’authentification complète et les autorisations de production restent à construire.')
h('Ce que les phases suivantes doivent apporter')
table([['Phase','Travail futur'],['4','Outils MCP de démonstration, historique et tickets avec approbation explicite du contenu exact.'],
       ['5','Identités et autorisations réellement appliquées, gestion des secrets et protection renforcée des données.'],
       ['6','Évaluation plus large, références revues par des humains et adaptation du reranker seulement si elle apporte un gain mesuré.'],
       ['7','Déploiement reproductible de l’ensemble, observabilité et documentation produit. Docker Qdrant seul ne constitue pas cette phase finale.']])
p('Le besoin immédiat issu des mesures est de réduire ou mieux dimensionner le coût de génération et de revue, puis de réévaluer la qualité. Supprimer des contrôles ou augmenter silencieusement la limite ne résoudrait pas ce problème.','SmallDoc')

page('Sources et preuves','Où retrouver les explications et résultats')
h('Livrables du projet')
table([['Document / fichier','Utilité'],
       ['notebooks/01-stockage-documentaire.ipynb','Parcours de stockage : extraction, provenance, vecteurs, réimport et persistance.'],
       ['notebooks/02-recherche-et-reponses-sourcees.ipynb','Recherche hybride, OCR, modèles, citations et résultats enregistrés.'],
       ['notebooks/03-orchestration-controlee.ipynb','Graphe, état, fixtures, reprise, limites et essai réel de Phase 3.'],
       ['docs/phase-03-workflow.md','Contrats, erreurs, annulation, reprise, TTL, interface et procédure de reproduction.'],
       ['docs/reports/phase-03-tests.xml','Résultats exacts de la suite de tests ayant servi à ce rapport.'],
       ['phase-03-real-default.json / phase-03-real-lab.json','Traces des deux profils réels, limites, versions, réponses et temps observés.'],
       ['docs/reports/phase-02-benchmark.json','Benchmark de développement historique de la recherche, à distinguer de la validation de Phase 3.']],(82*mm,90*mm))
h('Références techniques primaires consultées le 19 novembre 2026')
references=[('R1 - Qdrant : recherche vectorielle, collections et filtrage','https://qdrant.tech/documentation/overview/'),
            ('R2 - BGE-M3 : fiche du modèle','https://huggingface.co/BAAI/bge-m3'),
            ('R3 - CLIP multilingue : fiche du modèle','https://huggingface.co/sentence-transformers/clip-ViT-B-32-multilingual-v1'),
            ('R4 - LangGraph : interruptions et reprise','https://docs.langchain.com/oss/python/langgraph/interrupts'),
            ('R5 - LangGraph : Graph API et SqliteSaver','https://docs.langchain.com/oss/python/langgraph/graph-api'),
            ('R5 complément - SqliteSaver','https://reference.langchain.com/python/langgraph.checkpoint.sqlite/SqliteSaver'),
            ('R6 - Ollama : API de conversation et sorties structurées','https://docs.ollama.com/api/chat')]
for label,url in references: p(link(label,url),'SmallDoc')
h('Comment lire ce rapport')
p('Les choix sont justifiés par les besoins du prototype et par le code livré. Les résultats viennent des fichiers d’exécution indiqués, pas des performances annoncées par les éditeurs. Le cahier des charges initial décrit une cible plus large ; les composants futurs ne sont pas assimilés à des fonctionnalités déjà terminées.','SmallDoc')

doc=SimpleDocTemplate(str(OUTPUT),pagesize=(210*mm,297*mm),leftMargin=19*mm,rightMargin=19*mm,
                     topMargin=18*mm,bottomMargin=23*mm,title='MaintiDoc - Phases 1, 2 et 3 : approche et outils',author='MaintiDoc SAN')
doc.build(story,onFirstPage=footer,onLaterPages=footer)
print(OUTPUT)
