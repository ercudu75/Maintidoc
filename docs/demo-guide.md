# Démonstration MaintiDoc — profil Kiri

Démarrer Qdrant sous Kiri et Ollama sur le Mac en suivant le [guide de déploiement](phase-07-deployment.md). Préparer un catalogue à partir du manuel fictif autorisé ou utiliser un catalogue restauré avec les collections Qdrant correspondantes.

Les commandes ci-dessous préparent la démo avec Streamlit sur le Mac. Lorsque Streamlit tourne déjà dans Kiri sur 18501, choisir un autre `MAINTIDOC_UI_PORT` pour cette démo. Les étapes du profil conteneurisé figurent dans le [rapport de déploiement](phase-07-deployment.md#streamlit-conteneurisé-sous-kiri).

## Comptes et réinitialisation

L’exemple zsh crée une copie de travail et initialise les comptes fictifs `requester@example.com`, `supervisor@example.com`, `outsider@example.com` et `admin@example.com`. Utiliser un mot de passe de démonstration d’au moins douze caractères. Cette préparation locale n’envoie aucun e-mail.

```zsh
read -rs 'MAINTIDOC_PHASE07_FIXTURE_PASSWORD?Mot de passe fictif de démonstration : '
printf '\n'
export MAINTIDOC_PHASE07_FIXTURE_PASSWORD
uv run --locked --no-dev --extra audio python scripts/smoke_phase7_demo.py \
  --library data --state data/phase07-presentation --prepare-only
unset MAINTIDOC_PHASE07_FIXTURE_PASSWORD
MAINTIDOC_DATA="$PWD/data/phase07-presentation" MAINTIDOC_UI_PORT=18501 scripts/start_phase7_demo.sh
```

Pour une démo sur un catalogue restauré, utiliser sa bibliothèque et définir `MAINTIDOC_QDRANT_URL` sur le port Kiri correspondant. Ouvrir `http://127.0.0.1:18501/`. Pour recommencer avec des comptes et tickets vierges, arrêter ce processus Streamlit et préparer un nouveau dossier de démo.

## Scènes à présenter

| Scène | Question ou action | Ce qu’on doit voir |
| --- | --- | --- |
| Connexion | Entrer comme demandeur puis actualiser | La session reste active. La navigation suit le rôle |
| Texte | « Quel est le rôle du WWPN ? » | Définition et citation page 3 dans **Sources de la réponse** |
| Panneau | Joindre `benchmarks/vision-fixtures/panel-al-02.png` en mode Vision, puis demander le code et sa signification | AL-02, disque en pré-alerte, orange, page 5 |
| Figure | Joindre `benchmarks/vision-fixtures/fig-04.png` et demander « Que signifie AL-01 dans le manuel ? Décris aussi les couleurs visibles sur cette image. » | Citation page 5 et couleurs présentées comme observations à vérifier |
| Photo floue | Joindre `benchmarks/vision-fixtures/fig-04-blur.png` et demander la confirmation d’AL-01 sur SAN-LAB-2000 | Demande d’une photo plus lisible, sans diagnostic inventé |
| Lecture MCP | Comme superviseur, demander « Consulte l’historique, les tickets ouverts et clôturés » | Historique et listes autorisées |
| Brouillon | Comme demandeur, demander « Prépare un ticket pour le code AL-03. » puis relire le brouillon | Zéro création avant l’approbation. Un seul ID après |
| Refus et doublon | Préparer un ticket AL-01 puis le refuser avec un motif. Redemander ensuite AL-03 | Le refus n’ouvre rien. Le dossier AL-03 existant est signalé |
| Accès | Entrer comme `outsider@example.com` | Le manuel SAN est hors périmètre pour ce compte |
| Panne et reprise | Contrôler la disponibilité de l’instance de test arrêtée, puis relancée | Qdrant est signalé indisponible. À la reprise, la réponse documentée revient |

Pour les tests d’injection et de non-rejeu, montrer les preuves automatisées. Terminer avec les [résultats de phase 6](phase-06-evaluation.md), le [notebook de déploiement](../notebooks/07-deploiement-kiri-et-restauration.ipynb) et les limites du corpus fictif. L’extension audio et caméra garde son [notebook de phase 5 bis](../notebooks/05bis-audio-et-gemini-live.ipynb).
