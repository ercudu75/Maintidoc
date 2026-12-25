"""French startup instructions, checked against the project's current CLI/config."""
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak, Preformatted
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'docs/reports/maintidoc-guide-demarrage-initialisation-fr.pdf'
fonts=Path('/System/Library/Fonts/Supplemental')
pdfmetrics.registerFont(TTFont('Start',str(fonts/'Arial.ttf')))
pdfmetrics.registerFont(TTFont('StartBold',str(fonts/'Arial Bold.ttf')))
pdfmetrics.registerFontFamily('Start',normal='Start',bold='StartBold',italic='Start',boldItalic='StartBold')
navy,teal,pale,gold=map(colors.HexColor,['#17334B','#087F8C','#EEF5F7','#FFF2D9'])
styles=getSampleStyleSheet()
for name,size,leading,font in [('BodyS',10,14,'Start'),('SmallS',8.6,11.6,'Start'),('HeadS',22,27,'StartBold'),('SubS',12,16,'StartBold'),('TableS',8.6,11.6,'StartBold')]:
    styles.add(ParagraphStyle(name=name,fontName=font,fontSize=size,leading=leading,textColor=navy,
                             spaceAfter=8,spaceBefore=7 if name=='SubS' else 0))
styles.add(ParagraphStyle(name='CodeS',fontName='Courier',fontSize=8.3,leading=11.5,textColor=navy))
story=[]
def p(text,style='BodyS'):story.append(Paragraph(text,styles[style]))
def h(text):p(text,'SubS')
def page(label,title):
    if story:story.append(PageBreak())
    p(label.upper(),'SmallS');p(title,'HeadS')
def code(text):
    block=Preformatted(text.strip(),styles['CodeS'])
    t=Table([[block]],colWidths=[172*mm])
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),pale),('LEFTPADDING',(0,0),(-1,-1),10),
                          ('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),9),('BOTTOMPADDING',(0,0),(-1,-1),9)]))
    story.extend([t,Spacer(1,8)])
def table(rows,widths=(51*mm,121*mm)):
    data=[]
    for i,row in enumerate(rows):
        cells=[]
        for value in row:
            style=ParagraphStyle(name='header-local',parent=styles['TableS'],textColor=colors.white) if i==0 else styles['SmallS']
            cells.append(Paragraph(escape(str(value)),style))
        data.append(cells)
    t=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),navy),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,pale]),
                          ('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),
                          ('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    story.extend([t,Spacer(1,9)])
def note(title,text):
    t=Table([[[Paragraph(title,styles['SubS']),Paragraph(text,styles['BodyS'])]]],colWidths=[172*mm])
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),gold),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10),
                          ('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]))
    story.extend([t,Spacer(1,9)])
def footer(c,d):
    c.setStrokeColor(teal);c.line(19*mm,17*mm,191*mm,17*mm)
    c.setFont('Start',8);c.setFillColor(navy)
    c.drawString(19*mm,12*mm,'MAINTIDOC SAN | Démarrage et initialisation | 19 novembre 2026')
    c.drawRightString(191*mm,12*mm,str(d.page))

page('Commencer ici','Relancer le projet déjà préparé')
p('Guide pratique en français pour le projet situé dans <b>/path/to/MaintiDoc_SAN</b>. Si tu déplaces le dossier, adapte le chemin de la première commande.')
note('Sur ton Mac : commence par cette page','uv, Docker, Ollama, Tesseract, les modèles et les bibliothèques ont déjà été préparés. Après un redémarrage, il faut surtout relancer les services. Inutile de tout réinstaller ou de reconstruire les index systématiquement.')
h('1. Ouvrir le bon dossier dans le terminal')
code('cd /path/to/MaintiDoc_SAN')
h('2. Démarrer Docker Desktop et Ollama')
code('open -a Docker\nopen -a Ollama')
p('Attendre que Docker Desktop soit prêt. L’application Ollama fournit le service local des modèles. Si tu utilises plutôt <b>ollama serve</b>, le lancer dans un autre terminal ; ne pas démarrer un second serveur si l’application fonctionne déjà.','SmallS')
h('3. Démarrer Qdrant puis ouvrir MaintiDoc')
code('docker compose up -d --wait qdrant\nuv run streamlit run app.py')
p('Ouvrir <link href="http://127.0.0.1:8501" color="#087F8C">http://127.0.0.1:8501</link>. Garder ce terminal ouvert : Streamlit y reste actif. Si l’environnement a changé depuis la dernière utilisation, exécuter <b>uv sync --locked</b> avant le lancement.')
h('Que faut-il initialiser, et quand ?')
table([['Élément','Fréquence / action'],['Environnement Python','Une fois, puis après modification du projet : uv sync --locked.'],
       ['Poids des modèles et OCR','Une fois, ou si leur cache manque : provision --phase2 et modèle Ollama.'],
       ['Qdrant / Ollama / Streamlit','À relancer après leur arrêt ou le redémarrage du Mac.'],
       ['Corpus et index','Une fois par bibliothèque, puis lors d’une mise à jour des sources/configurations.']])

page('Nouvelle installation - une fois','Préparer Python et les modèles')
p('Cette page concerne un nouveau Mac, un environnement supprimé ou une installation à reconstruire. Elle n’est pas à répéter à chaque lancement.')
h('1. Vérifier les prérequis')
code('uv --version\ndocker compose version\nollama --version\ntesseract --version')
p('Le projet cible Python 3.12, indiqué par .python-version et pyproject.toml. Docker Desktop et Ollama doivent être installés. Tesseract est un programme système ; il n’est pas installé par uv. Sur ce Mac, les quatre commandes sont disponibles.','SmallS')
h('2. Créer ou synchroniser l’environnement du projet')
code('cd /path/to/MaintiDoc_SAN\nuv sync --locked')
p('<b>Résultat :</b> uv prépare .venv et installe les versions de uv.lock, dont Streamlit, Qdrant Client, LangGraph et les outils de notebook. Avec les commandes <b>uv run</b>, il n’est pas nécessaire d’activer .venv à la main.')
h('3. Préparer les encodeurs et les données OCR')
code('uv run maintidoc provision --phase2')
p('<b>Résultat :</b> préparation de BGE-M3, CLIP, de l’encodeur visuel multilingue, du reranker et des données OCR français/anglais. Cette étape peut télécharger des fichiers volumineux ; prévoir du réseau et du stockage. Le reranker reste désactivé par défaut dans l’application.','SmallS')
h('4. Préparer le modèle de réponse')
code('open -a Ollama\nollama list')
p('Si <b>qwen3:8b</b> n’apparaît pas dans la liste, le télécharger une fois :')
code('ollama pull qwen3:8b')
p('Les encodeurs de recherche et le générateur Ollama sont distincts. <b>provision --phase2</b> n’installe pas automatiquement Qwen3:8b. Aucun compte/API cloud ni fichier .env n’est requis pour le profil local par défaut.','SmallS')

page('Données et application','Initialiser le corpus, puis tester')
h('1. Démarrer le serveur vectoriel')
code('docker compose up -d --wait qdrant\ndocker compose ps')
p('Attendre le statut sain de Qdrant. Le projet se connecte automatiquement à <b>http://127.0.0.1:6333</b>. Le tableau de bord est disponible sur <link href="http://127.0.0.1:6333/dashboard" color="#087F8C">http://127.0.0.1:6333/dashboard</link>.')
h('2. Indexer les documents autorisés dans la bibliothèque principale')
code('uv run maintidoc ingest\nuv run maintidoc inventory')
p('Le manifeste <b>config/corpus.json</b> désigne le PDF autorisé dans docs/. Ne pas indexer tout docs/ : les schémas du projet et son cahier des charges ne sont pas des preuves de maintenance. Un import identique est réutilisé ; le premier calcul de vecteurs peut être long.','SmallS')
table([['Créé automatiquement','Où / à quel moment'],['Collections texte et image','Dans Qdrant, pendant l’ingestion ; aucune création manuelle dans le dashboard.'],
       ['Catalogue SQLite et originaux','Sous data/ ; créés par les services de stockage et l’ingestion.'],
       ['Checkpoints de Phase 3','Sous data/workflow/ lors des premières demandes orchestrées. Pas de script SQL à exécuter.']])
h('3. Lancer l’interface et faire un premier essai')
code('uv run streamlit run app.py')
p('Dans l’interface : sélectionner SAN-MAN-001, garder l’équipement confirmé <b>SAN-LAB-2000</b>, puis poser « Que signifie le code AL-01 ? ». Choisir <b>Orchestration contrôlée (phase 3)</b> et lancer la demande. Le parcours manuel de Phase 2 reste disponible séparément.')
note('Résultat attendu et limite connue','Une réponse documentaire complète doit citer la page 5. Le profil Phase 3 est limité à 60 secondes : sur ce Mac, un essai a atteint cette limite et une réponse complète a pris environ 121 secondes dans un profil laboratoire distinct. deadline_exceeded indique un arrêt contrôlé, pas un diagnostic de panne.')
h('Option : activer l’aide visuelle, une fois seulement')
code('ollama pull qwen3-vl:2b\nuv run maintidoc provision --vision')
p('Puis choisir Vision dans l’interface. Le profil maintidoc-qwen3-vl:2b fournit une aide visuelle limitée ; Qwen3:8b conserve le rôle de générateur de la réponse sourcée. Cette préparation est facultative.','SmallS')

page('Parcours pédagogique','Initialiser et ouvrir les notebooks')
p('Un notebook indépendant existe pour chaque phase. Ouvrir le fichier .ipynb dans un éditeur compatible Jupyter. Exécuter les notebooks successivement pour limiter la mémoire et coordonner les traitements.')
h('1. Enregistrer le noyau du projet, une fois')
code(r'''uv run python -m ipykernel install --user \
  --name maintidoc-san \
  --display-name "MaintiDoc SAN (uv Python 3.12)"''')
p('Dans l’éditeur, sélectionner <b>MaintiDoc SAN (uv Python 3.12)</b>, puis <b>Restart Kernel and Run All</b>. Si le dossier ou .venv est déplacé/recréé, réenregistrer le noyau pour corriger son chemin Python.')
h('2. Choisir la phase')
table([['Fichier dans notebooks/','Rôle et données nécessaires'],
       ['01-stockage-documentaire.ipynb','Extraction, provenance, vecteurs, réimport et persistance. Initialise ou réutilise sa bibliothèque pédagogique.'],
       ['02-recherche-et-reponses-sourcees.ipynb','OCR, recherche hybride et réponses sourcées. Prépare ses propres objets et réutilise ou construit le même index pédagogique.'],
       ['03-orchestration-controlee.ipynb','Graphe, clarification/reprise, annulation, cas simulés et un essai réel. Utilise la bibliothèque de validation indiquée ci-dessous.']],(94*mm,78*mm))
h('3. Préparer la bibliothèque réelle de Phase 3 si elle manque')
code('uv run maintidoc --data-dir data/phase2-validation ingest')
p('Cette commande est distincte de <b>uv run maintidoc ingest</b>, qui prépare la bibliothèque principale de l’application. Les deux bibliothèques partagent Qdrant mais possèdent des namespaces différents. Le notebook 3 n’a pas besoin de variables laissées en mémoire par les notebooks 1 ou 2.','SmallS')
h('Quelles initialisations faut-il refaire ?')
table([['Situation','Action'],['Simple réouverture du notebook','Relancer les cellules depuis le début dans le bon noyau.'],
       ['Qdrant / Ollama arrêtés','Démarrer les services ; les index et modèles persistants ne sont pas perdus.'],
       ['Installation ou cache supprimé','Refaire uv sync puis le provisioning ou le téléchargement manquant.'],
       ['Nouvelle demande Phase 3','Les checkpoints sont créés automatiquement. Pour reprendre une clarification, conserver le code de session et l’ID de demande.']])

page('Vérifier et fermer proprement','Contrôles rapides et dépannage')
h('Vérifier les deux services, sans lancer une génération')
code('curl -f http://127.0.0.1:6333/readyz\ncurl -f http://127.0.0.1:11434/api/tags\nuv run maintidoc inventory')
p('La première commande doit confirmer que Qdrant est prêt. La deuxième liste les modèles Ollama. inventory doit montrer le document actif. Ces contrôles n’exécutent pas les tests complets et ne valident pas la justesse d’une réponse.','SmallS')
h('Vérification approfondie facultative')
code('MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:6333 uv run pytest -q')
p('À utiliser après une modification ou pour vérifier l’installation, pas à chaque démarrage. Les tests Docker utilisent des namespaces temporaires. Pour un essai réel distinct avec une limite de 180 secondes, sans modifier le profil normal de l’application :','SmallS')
code(r'''uv run python scripts/check_phase3.py --seconds 180 \
  --output data/phase3-essai-local.json''')
h('Arrêter le projet avant de fermer le Mac')
p('Dans le terminal de Streamlit, utiliser <b>Ctrl+C</b>. Puis, depuis la racine du projet :')
code('docker compose stop qdrant')
p('Le volume Qdrant et data/ sont conservés. Au prochain démarrage, reprendre la page 1. Ne pas utiliser <b>docker compose down -v</b> pour un arrêt ordinaire : cette option supprime le volume vectoriel.','SmallS')
h('Comprendre les problèmes les plus fréquents')
table([['Message / situation','Action utile'],['Cannot connect to Qdrant','Ouvrir Docker Desktop, attendre son démarrage puis relancer docker compose up -d --wait qdrant.'],
       ['Ollama ou modèle indisponible','Ouvrir Ollama, vérifier ollama list et installer qwen3:8b seulement s’il manque.'],
       ['Encodeur / OCR manquant','Relancer provision --phase2 ; vérifier que tesseract --version fonctionne.'],
       ['Aucun document actif','Exécuter ingest dans la bonne bibliothèque, puis inventory.'],
       ['Mauvais noyau / import manquant','Choisir le noyau MaintiDoc SAN, refaire uv sync --locked puis réenregistrer le noyau si nécessaire.'],
       ['deadline_exceeded','Le budget automatique est atteint. Le profil laboratoire est un essai séparé ; il ne change pas automatiquement la limite normale.']])
p('La migration des anciens index embarqués vers Docker a déjà été effectuée sur ce projet. Ne pas la relancer comme une étape quotidienne. Les instructions de migration et de sauvegarde sont dans docs/qdrant-docker.md.','SmallS')

doc=SimpleDocTemplate(str(OUTPUT),pagesize=(210*mm,297*mm),leftMargin=19*mm,rightMargin=19*mm,
                     topMargin=18*mm,bottomMargin=23*mm,title='MaintiDoc - Guide de démarrage et initialisation',author='MaintiDoc SAN')
doc.build(story,onFirstPage=footer,onLaterPages=footer)
print(OUTPUT)
