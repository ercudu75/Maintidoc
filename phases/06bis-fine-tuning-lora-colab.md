# Phase 6 bis — Fine-tuning supervisé du LLM avec PEFT/LoRA

**Statut : laboratoire local MPS préparé.** Les quatre notebooks, le dataset pédagogique de 45 exemples provisoires et les outils d’évaluation et de déploiement sont disponibles dans [notebooks/06bis-fine-tuning](../notebooks/06bis-fine-tuning/README.md). Le nouveau profil Mac et ses protections sont préparés et les résultats réels de l’entraînement restent à mesurer. Ce document complète la [phase 6](06-evaluation-and-reranker-adaptation.md).

## Mise à jour — deux modèles LoRA et QLoRA local

Le notebook `notebooks/06bis-fine-tuning/LoRA-MPS.ipynb` propose deux profils standard FP32 sur MPS : SmolLM2-135M-Instruct (`lora-mps-135m-v1`) et Qwen2.5-1.5B-Instruct (`lora-mps-qwen25-15b-v1`). Le notebook `QLoRA-MLX.ipynb` utilise Qwen2.5-1.5B-Instruct en 4 bits affine à travers MLX-LM sur Apple Silicon (`qlora-mlx-qwen25-15b-v1`). Le checkpoint quantifié communautaire est verrouillé à la révision `8b403126fc14f14cfc99bb4cfa72ecbc129ea677`. Les données MaintiDoc sont identiques et chaque expérience conserve ses propres résultats et adaptateurs. QLoRA adapte q_proj/v_proj avec rang 8, multiplicateur 2, et 30 étapes. Le modèle complet reste à entraîner et évaluer sur le Mac.

## Mise à jour — profil LoRA minimal

Le parcours actif est désormais le notebook unique `notebooks/06bis-fine-tuning/LoRA-MPS.ipynb`. Le profil `lora-mps-135m-v1` utilise SmolLM2-135M-Instruct FP32 sur MPS, LoRA r=4/alpha=8, une époque et un exemple par étape. Il conserve la séparation des données et sauvegarde des checkpoints après chaque étape. La gestion mémoire MPS utilise les paramètres standard de PyTorch, sans plafond personnalisé ni seuil de mémoire disponible. Chaque session est limitée à cinq minutes ou dix étapes et le contrôle thermique reste actif. Le modèle est principalement anglophone ; cette expérience vise la faisabilité technique et ne constitue pas une validation du vérificateur français. Les configurations précédentes sont historiques.

## Mise à jour — exécution locale sur le Mac

Le profil actif est désormais `lora-mps-05b-v1`, exécuté sur un Apple M1 avec 16 Go de mémoire unifiée. Le checkpoint public Qwen2.5-0.5B-Instruct remplace le checkpoint 1.5B pour cette nouvelle expérience. Le dataset et le contrat SupportReview sont conservés. Les quatre notebooks utilisent MPS en FP32, LoRA r=8/alpha=16 sur q_proj/v_proj, deux époques, lot 1, accumulation 4 et longueur 768. Les anciens paramètres Colab ci-dessous documentent le plan précédent.

Plafond MPS de 4,5 Gio et au plus 40 % de la recommandation Metal, contrôle de mémoire disponible (5 Gio au départ, 2 Gio en cours), arrêt en cas d’état thermique sérieux ou critique et budget de dix minutes par session avec checkpoints. Le laboratoire s’exécute dans le noyau Python local `.venv` à la racine du projet ; les notebooks et leurs données sont regroupés sous `notebooks/06bis-fine-tuning`. Les dépendances font partie de l’extra `fine-tuning` du projet. L’entraînement complet et les résultats sur le nouveau checkpoint restent à mesurer. Le [README local](../notebooks/06bis-fine-tuning/README.md) décrit le parcours actif.

## 1. Objectif dans MaintiDoc

Spécialiser un petit LLM dans la classification des affirmations documentaires. Cette tâche correspond à la vérification des preuves et des citations, un besoin déjà identifié dans le projet. Le modèle reçoit une question, une affirmation à contrôler et les extraits récupérés par Qdrant. Il produit un verdict argumenté et des références aux lignes qui justifient ce verdict.

| Classe | Signification |
| --- | --- |
| `supported` | Les extraits cités soutiennent l'affirmation. |
| `uncertain` | Les extraits disponibles sont insuffisants pour établir le résultat. |
| `contradicted` | Les extraits contredisent l'affirmation. |

L'intégration utilisera les contrats existants `SupportCheck` et `SupportReview` de [contracts.py](../src/maintidoc/contracts.py) et les contrôles de [verification.py](../src/maintidoc/verification.py). Les verdicts de haut niveau APPROVED, UNCERTAIN et REJECTED sont calculés par `EvidenceVerificationAgent`. Les contrôles d'identité des citations, de couverture de chaque affirmation, des droits documentaires et de création des tickets sont appliqués par MaintiDoc.

Le périmètre initial concerne les preuves textuelles, y compris les tableaux et les textes OCR déjà validés. Les observations nécessitant une image utilisent le parcours visuel existant.

## 2. Choix des modèles et de la méthode

| Composant | Choix prévu |
| --- | --- |
| Premier LLM à spécialiser | `Qwen/Qwen2.5-1.5B-Instruct`, le modèle du TP, disponible au format Hugging Face |
| LLM de référence du projet | `qwen3:4b` sous Ollama, pour la rédaction et la vérification de référence |
| Méthode | SFT supervisé, avec PEFT et LoRA |
| Variante en cas de limite mémoire | QLoRA 4 bits sur le même checkpoint de base |
| Calcul d'entraînement | GPU NVIDIA du serveur Google Colab connecté depuis PyCharm |
| Inférence et déploiement | Sur le Mac, via Ollama et une API FastAPI de démonstration locale |
| Reranker | CrossEncoder de la phase 6, avec son propre objectif d'adaptation et ses métriques de recherche |

SFT signifie *Supervised Fine-Tuning*. PEFT signifie *Parameter-Efficient Fine-Tuning*. LoRA entraîne de petites matrices d'adaptation sur certaines projections du réseau, en gelant les poids du modèle de base. QLoRA charge en plus les poids de base quantifiés à quatre bits pendant l'entraînement, tout en apprenant l'adaptateur.

Le choix du modèle de 1,5 milliard de paramètres facilite un premier essai avec le GPU disponible sur Colab et un déploiement sur le Mac. Sa qualité et sa vitesse devront être mesurées. Si l'objectif retenu ensuite est d'adapter directement le modèle de génération actuel, le même protocole pourra être rejoué avec le checkpoint `Qwen/Qwen3-4B`, en QLoRA et avec une nouvelle référence avant entraînement. Chaque adaptateur est associé à la révision exacte de sa base et de son tokenizer.

Le checkpoint d'entraînement sera téléchargé depuis Hugging Face en poids compatibles Transformers. Le modèle quantifié actuellement installé dans Ollama sert à l'inférence et au benchmark local. Le GPU Colab exécute un entraînement sur les poids ouverts du modèle choisi. Les identifiants et clés des API Gemini et Groq sont hors des données et de l'environnement requis pour ce TP.

Références techniques : [Qwen2.5-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct), [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B), [PEFT et quantification](https://huggingface.co/docs/peft/developer_guides/quantization), [SFTTrainer](https://huggingface.co/docs/trl/main/sft_trainer).

## 3. Structure du sous-projet à créer

Le dossier dédié permet de verrouiller les dépendances CUDA de l'entraînement et les dépendances locales de l'application séparément. Il se trouvera dans la racine du projet MaintiDoc.

```text
MaintiDoc_SAN/
├── phases/
│   └── 06bis-fine-tuning-lora-colab.md
└── fine_tuning/
    ├── pyproject.toml
    ├── uv.lock
    ├── .python-version
    ├── requirements-colab.txt
    ├── README.md
    ├── data/
    │   ├── train.jsonl
    │   ├── val.jsonl
    │   ├── test.jsonl
    │   ├── annotations.md
    │   └── manifest.json
    ├── notebooks/
    │   ├── 01_introduction_lora.ipynb
    │   ├── 02_finetuning_classification.ipynb
    │   ├── 03_evaluation.ipynb
    │   └── 04_merge_deployment.ipynb
    ├── models/
    │   ├── adaptateur/
    │   └── modele_fusionne/
    ├── results/
    │   ├── metrics.json
    │   ├── experiments.csv
    │   └── failures.jsonl
    └── app/
        └── main.py
```

Les répertoires de poids et les fichiers volumineux de résultats seront gérés comme artefacts locaux. Le README indiquera comment télécharger une base verrouillée, transférer les données de démonstration et récupérer précisément les fichiers produits par Colab.

## 4. Préparer le dataset JSONL

Les scripts existants de la phase 6 fournissent le point de départ pour les partitions, l'échantillonnage et la fusion des annotations. Voir `scripts/split_phase6_dataset.py`, `scripts/export_phase6_annotation.py` et `scripts/merge_phase6_annotations.py`.

Le corpus actuel dispose de 22 cas documentaires, dont 20 éligibles au découpage par équipement, et de 17 paires préparées pour la relecture. Les 17 paires mesurent la pertinence question-passage. Le nouveau dataset doit annoter le soutien d'une affirmation précise par ses sources. Les labels de pertinence constituent une piste pour construire des exemples, avec une validation spécifique de chaque verdict et de ses preuves.

### Format prévu

Une ligne JSONL contient un exemple supervisé. Les métadonnées sont utiles pour le découpage et la provenance. Le modèle apprend à produire le JSON du champ `completion` à partir des messages de `prompt`.

Exemple pédagogique fictif (les identifiants de lignes seront reconstruits à partir des sources de la vraie requête lors de l'intégration).

```json
{"id":"support-demo-001","equipment_id":"SAN-LAB-2000","document_id":"SAN-MAN-001","revision":"1.1","group_id":"SAN-AL02","prompt":[{"role":"system","content":"Vérifie les affirmations à partir des sources fournies. Réponds avec le schéma SupportReview."},{"role":"user","content":"Affirmation 0 : AL-02 indique une pré-alerte disque. Source S0-L0 : AL-02 : Disque en pré-alerte."}],"completion":[{"role":"assistant","content":"{\"checks\":[{\"claim_index\":0,\"verdict\":\"supported\",\"reason\":\"La source indique une pré-alerte disque.\",\"source_spans\":[\"S0-L0\"],\"quotes\":[]}]}"}]}
```

Dans les vrais exemples, construire le message utilisateur avec le format de `review_support`, qui comporte la question, les affirmations numérotées, leurs sources et le dictionnaire des lignes disponibles. Enregistrer séparément les éléments d'origine (document, révision, page et identifiant d'extrait), la provenance des annotations, le relecteur et le résultat de l'arbitrage. Les exemples produisant plusieurs contrôles doivent couvrir chaque affirmation exactement une fois.

### Progression des données

| Niveau | Proposition |
| --- | --- |
| Essai de fonctionnement | 30 à 60 exemples fictifs revus, couvrant les trois classes et des exemples distincts de validation |
| Expérience exploratoire | 300 à 600 exemples annotés, avec des classes suffisamment représentées |
| Adaptation évaluée sérieusement | Constituer plusieurs groupes d'équipements et de documents distincts, avec couverture des cas difficiles et relecture humaine |

Ces tailles sont des cibles de travail à ajuster après inventaire. Le premier essai peut être réalisé sur des données du manuel fictif actuel. Il démontrera le fonctionnement technique de l'entraînement. La généralisation à des équipements inconnus sera mesurée quand suffisamment de groupes distincts seront disponibles. La cible de 800 à 1 500 triplets reste celle de l'expérience de reranking prévue en phase 6.

Prévoir des exemples français de preuves exactes, de sources trop générales, d'alarmes semblables mais différentes, d'identifiants contradictoires, de sources manquantes, de négations, de révisions incompatibles et de demandes ambiguës. Les exemples proposés par une IA reçoivent une correction humaine avant d'être utilisés comme labels de référence. Conserver les cas des benchmarks existants prévus pour l'évaluation finale.

### Découpage train/val/test

Viser une répartition approximative de 70/15/15 par groupe, avec une graine fixe. Regrouper les versions d'un document, ses équipements associés et les familles de paraphrases. Contrôler les intersections entre les trois partitions et les doublons textuels ou quasi-doublons. Les ensembles de validation et de test comporteront des exemples de chaque classe. Documenter les effectifs et la répartition obtenue, qui dépendra des groupes réels.

Pour obtenir trois partitions disjointes par équipement, il faut au minimum trois groupes indépendants et une couverture de classes utilisable dans chaque ensemble. Le split final de généralisation attend ces données. Pour l'essai de fonctionnement mono-équipement, documenter sa portée et utiliser des exemples distincts des cas du benchmark réservé.

Le fichier `manifest.json` enregistrera la version, la graine, les empreintes SHA-256 des fichiers, les effectifs par classe et équipement, la provenance et le contrôle des chevauchements.

## 5. Workflow PyCharm et Google Colab

1. Ouvrir le notebook depuis PyCharm. Choisir Google Colab dans les serveurs Jupyter et se connecter avec le compte Google. Si l'option est absente sur une version récente de PyCharm, vérifier la disponibilité du plugin Google Colab compatible dans JetBrains Marketplace. Le notebook peut également être ouvert directement dans Colab.
2. Choisir une session avec GPU, puis vérifier le type de GPU, la VRAM et la disponibilité de CUDA. Enregistrer ces paramètres à chaque expérience.
3. Transférer le dataset fictif autorisé, le manifeste et les fichiers strictement nécessaires à l'entraînement. Utiliser un dossier de travail explicite sous `/content/`, ou le transfert de fichiers proposé par PyCharm. Le Mac et le noyau Colab possèdent leurs propres systèmes de fichiers.
4. Exécuter au début de chaque notebook une cellule d'installation des dépendances du serveur distant. Le sous-projet aura son propre verrou uv et un fichier de dépendances Colab testé, exporté pour le profil GPU. Préserver le PyTorch CUDA du runtime s'il est compatible.

Exemple de cellule à prévoir, dont les versions seront fixées et validées lors de la préparation des notebooks.

```python
# À exécuter dans le noyau distant Google Colab.
%pip install -r /content/maintidoc-fine-tuning/requirements-colab.txt

import torch
assert torch.cuda.is_available(), "Sélectionner un runtime GPU dans Colab"
print(torch.cuda.get_device_name(0))
```

Les dépendances comprennent PyTorch, Transformers, PEFT, TRL, Datasets, Accelerate, Safetensors et scikit-learn, ainsi que bitsandbytes pour le profil QLoRA. MLflow servira à enregistrer les expériences, avec des métriques et des empreintes. Le choix des versions, le test d'import, les éventuels redémarrages du noyau et la vérification du fichier de dépendances font partie du notebook 01.

5. Télécharger la base verrouillée depuis Hugging Face. Sauvegarder régulièrement les checkpoints et récupérer l'adaptateur, les résultats et le manifeste vers le Mac. La sauvegarde sur Drive peut être activée par l'utilisateur si nécessaire, avec un accès privé aux seuls artefacts du TP.

Le palier gratuit de Colab dépend de la disponibilité du GPU et des limites de session. Le projet vise une expérience courte, reprenable à partir d'un checkpoint. Les données de ce laboratoire sont fictives ou relues et autorisées pour ce traitement. Les bases SQLite métier, les identités, les conversations réelles, les photos personnelles et les fichiers de secrets restent dans l'environnement MaintiDoc local.

Références : [connexion Google Colab dans PyCharm](https://blog.jetbrains.com/pycharm/2026/01/google-colab-support-is-now-available-in-pycharm-2025-3-2/), [évolution du plugin Colab à partir de PyCharm 2026.2](https://blog.jetbrains.com/pycharm/2026/08/unbundling-and-deprecating-low-usage-plugins-in-pycharm/), [FAQ Google Colab](https://research.google.com/colaboratory/faq.html).

## 6. Contenu des quatre notebooks

Chaque notebook comporte des cellules Markdown expliquant les objectifs, les entrées, les paramètres, les résultats attendus et les erreurs fréquentes. Le premier bloc installe et vérifie l'environnement distant. Les cellules de données et d'entraînement contrôlent les chemins et permettent un rejeu explicite avec les fichiers attendus.

### Notebook 01 — Introduction à LoRA et préparation du benchmark

- Installer les dépendances, vérifier CUDA et enregistrer les versions.
- Charger Qwen2.5-1.5B-Instruct avec sa révision exacte, son tokenizer et son template de conversation.
- Montrer le nombre de paramètres gelés et entraînables du modèle LoRA, le rôle du rang `r` et l'effet sur la mémoire à mesurer.
- Valider le schéma JSONL, la répartition des labels, les contrôles de fuite entre splits et les limites de longueur.
- Exécuter le modèle initial sur la validation pour établir la référence avant entraînement. Enregistrer les sorties brutes, les échecs JSON et les métriques, puis sauvegarder le manifeste.

### Notebook 02 — Fine-tuning de la classification par SFT + PEFT/LoRA

- Charger le dataset d'entraînement et la validation séparément.
- Utiliser le modèle causal avec `LoraConfig(task_type="CAUSAL_LM")` et `SFTTrainer`. Construire le prompt et la complétion selon le template du modèle. Calculer la perte sur les tokens de la réponse JSON supervisée.
- Examiner les modules disponibles, configurer les projections cibles et enregistrer le nombre de paramètres réellement entraînés. Vérifier que les poids de base sont gelés.
- Tester un lot court avant l'entraînement afin de mesurer la VRAM, les tokens et le temps. Ajuster la taille du lot et la longueur de séquence aux ressources disponibles. En cas de contexte trop long, remonter le cas pour traitement explicite et conserver la preuve requise.
- Entraîner, suivre la perte d'entraînement et de validation, sauver le meilleur adaptateur et les checkpoints. Choisir les paramètres sur la validation.

Configurations à mesurer, inspirées du TP de fine-tuning du professeur et adaptées aux preuves du projet :

| Paramètre | Profil `tp` (par défaut) | Profil `light` |
| --- | --- | --- |
| Identifiant | `lora-tp-v1` (+ `-qlora` si quantifié) | `lora-demo-v1` (+ `-qlora` si quantifié) |
| Rang LoRA `r` | 16 | 8 |
| `lora_alpha` | 32 | 16 |
| `lora_dropout` | 0,05 | 0,05 |
| Modules cibles | `all-linear` | `q_proj`, `v_proj` |
| Learning rate | 2e-4 | 2e-4 |
| Époques | 5 | 2 |
| Lot par GPU | 1 | 1 |
| Accumulation des gradients | 8 | 8 |
| Longueur | 1024 tokens | 1024 tokens |
| Précision | FP32 sur T4, BF16 si le GPU le prend en charge nativement | Identique |
| Graine | 42 | 42 |

Le profil `tp` reprend `SFTTrainer` avec `peft_config`, comme dans le TP. Une longueur de 1024 tokens préserve les données documentaires, dont certaines dépassent 512 tokens. Le préflight contrôle la finitude de la perte et des gradients. Les expériences disposent de dossiers distincts et utilisent la validation pour sélectionner le meilleur checkpoint.

Le notebook sélectionne automatiquement QLoRA NF4 sur T4 si bitsandbytes est disponible, avec les calculs FP32 et un identifiant d’expérience distinct. `SFTTrainer` prépare la base quantifiée avec PEFT. Avant chaque chargement, le contrôle de la VRAM évite les tentatives impossibles ; le cache complet du checkpoint est réutilisé sans téléchargement supplémentaire. Sauvegarder `adapter_config.json`, `adapter_model.safetensors`, les paramètres, la révision de la base et le tokenizer associé.

### Notebook 03 — Évaluation avant/après

- Recharger le même modèle de base et l'adaptateur sélectionné. Appliquer le même prompt, la même stratégie de décodage et les mêmes données à chaque variante comparable. Utiliser le test réservé une fois la configuration choisie sur validation.
- Comparer Qwen2.5 initial, Qwen2.5-LoRA et le vérificateur actuel Qwen3:4b, sur le même ensemble de référence.
- Utiliser les contrats MaintiDoc pour évaluer les sorties. Conserver les sorties JSON invalides et les abstentions dans le bilan.
- Produire la matrice de confusion, la précision, le rappel et F1 par classe, les cas en échec et les mesures de temps et de mémoire.
- Vérifier les régressions sur les cas documentaires existants, puis décider si le candidat progresse suffisamment pour être proposé à l'intégration.

| Indicateur | Ce qui sera mesuré |
| --- | --- |
| Accuracy | Proportion de verdicts corrects |
| Macro-F1 | Moyenne du F1 des trois classes, avec une attention aux classes minoritaires |
| Exact Match | Correspondance exacte des champs attendus après normalisation du JSON, avec règles explicites pour la justification |
| Conformité JSON | Part des réponses validées par le schéma `SupportReview` |
| Exactitude des références | Part des références valides appartenant aux sources de chaque affirmation |
| Faux soutiens | Part des affirmations incertaines ou contredites prédites `supported` |
| Performance | Temps d'inférence p50/p95, VRAM/RAM et taille de l'adaptateur |

Le score de classification, la couverture des citations et le taux de faux soutiens constituent des métriques distinctes. Les paramètres, empreintes, versions et mesures seront exportés dans `results/metrics.json`, `experiments.csv` et `failures.jsonl`, ainsi que dans MLflow.

### Notebook 04 — Fusion, export et déploiement local

- Charger le checkpoint d'origine à une précision adaptée à la fusion, puis charger l'adaptateur LoRA. Fusionner avec `merge_and_unload()` et exporter le modèle et le tokenizer en Safetensors.
- Comparer des prédictions du modèle avec adaptateur et du modèle fusionné. En cas de quantification GGUF pour Ollama, refaire ces vérifications sur le format distribué et mesurer la perte éventuelle de qualité.
- Récupérer les artefacts sur le Mac. Créer une nouvelle entrée Ollama, par exemple `maintidoc-verifier-lora:1.5b`, à partir des poids fusionnés ou du GGUF compatible, avec son Modelfile.
- Créer l'API FastAPI prévue dans `app/main.py` pour servir localement le modèle fusionné ou son entrée Ollama. Elle exposera un contrôle de santé et une route de prédiction à entrées/sorties Pydantic. La démonstration de l'API utilisera des requêtes fictives.
- Raccorder le modèle candidat au vérificateur de MaintiDoc par le client Ollama existant. Utiliser un réglage explicite du modèle de vérification et l'activation expérimentale, après les tests de photo et texte, d'accès, de citations et d'approbation. Les réponses visuelles ou les échecs de revue candidate sont dirigés vers le parcours existant.
- Mesurer le temps de réponse réel depuis Streamlit dans Kiri, via l'Ollama du Mac. Documenter la configuration retenue, les résultats d'acceptation et la commande de retour à la référence Qwen3:4b.

Références : [fusion et export PEFT](https://huggingface.co/docs/peft/developer_guides/checkpoint), [import de modèles dans Ollama](https://docs.ollama.com/import).

Le modèle fusionné est également rechargé depuis le dossier Safetensors sauvegardé, évalué sur le même test et ajouté au comparatif base/LoRA/fusion.

## 7. Conditions de validation et livrables

Les gains du fine-tuning seront établis par des mesures sur les données réservées. Fixer les seuils avant le test final, notamment la conformité du JSON, les citations soutenues, l'absence observée de faux soutiens sur les cas critiques et les régressions d'accès ou d'approbation. L'activation du modèle candidat dépendra de ces critères. Quand les ressources le permettent, rejouer plusieurs graines et documenter les écarts.

- [ ] Les quatre notebooks s'exécutent de manière ordonnée dans Colab avec les cellules d'installation et de vérification GPU.
- [ ] Les données de formation, validation et test sont versionnées et leurs limites de représentation sont documentées.
- [ ] L'adaptateur LoRA est sauvegardé et rechargeable avec sa base exacte.
- [ ] Les résultats avant/après, la matrice de confusion et les sorties en échec sont disponibles.
- [ ] Le modèle fusionné ou le GGUF a passé les essais de cohérence et fonctionne en local.
- [ ] Le vérificateur candidat est testé dans le workflow MaintiDoc, avec un réglage permettant de reprendre la référence.
- [ ] Un rapport de phase présente les mesures réellement obtenues, les limites, les choix et les raisons de la décision finale.

**Organisation du travail humain.** L'agent prépare les notebooks et les outils de préparation et d'évaluation. Le porteur du projet relit les exemples, sélectionne le checkpoint et le profil d'expérience, exécute les notebooks sur son serveur Colab, conserve les sorties, puis interprète les résultats avec le rapport. L'intégration se fait après examen du benchmark final. Cette répartition sera documentée dans les notebooks et le rapport pour la traçabilité LLMography.
