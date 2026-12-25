# MaintiDoc · LoRA léger sur Mac MPS

Le parcours LoRA standard est regroupé dans [`LoRA-MPS.ipynb`](LoRA-MPS.ipynb), avec deux modèles sélectionnables. Le parcours QLoRA se trouve dans [`QLoRA-MLX.ipynb`](QLoRA-MLX.ipynb). Il utilise SmolLM2-135M-Instruct en FP32 et PEFT/LoRA (rang 4, alpha 8, q_proj/v_proj) sur les données fictives MaintiDoc. Il s’agit d’une expérience de faisabilité ; le modèle est principalement anglophone et n’est pas validé comme vérificateur français.

## Exécution

Depuis MaintiDoc_SAN : `uv sync --extra fine-tuning --extra audio --locked`. Choisir le noyau local `.venv/bin/python`. Le chemin `.venv` pointe vers `~/.local/share/maintidoc-san/.venv`, hors du Bureau synchronisé par iCloud, afin que Python puisse lire les bibliothèques sans téléchargement à la demande. Exécuter les sept cellules dans l’ordre. La cellule 5 expose la boucle d’entraînement et peut être relancée après une pause. Après la cellule 7, redémarrer le noyau pour reprendre depuis le dernier checkpoint. L’adaptateur est exporté dans `models/adaptateur/lora-mps-135m-v1/` après les 30 exemples et le calcul de la perte de validation.

| Protection | Configuration |
| --- | --- |
| Mémoire MPS | Gestion standard de PyTorch, sans plafond personnalisé |
| Température | Arrêt si sérieux ou critique |
| Session LoRA | Époque complète par défaut ; option courte de 5 minutes / 10 étapes |
| Checkpoints | Après chaque étape terminée, les deux derniers conservés |

La longueur des exemples est vérifiée sans troncature. Les tests réservés sont conservés pour une future évaluation. La mémoire disponible est affichée à titre informatif ; le contrôle thermique reste actif. Les anciens notebooks du TP sont archivés dans `tmp/previous-fine-tuning-notebooks/`.

## Modèles et QLoRA

- `LoRA-MPS.ipynb` : sélection `MODEL_PROFILE = 'smol'` pour la reprise SmolLM2-135M, ou `'qwen'` pour Qwen2.5-1.5B-Instruct en FP32. Les identifiants d’expérience sont distincts.
- `QLoRA-MLX.ipynb` : Qwen2.5-1.5B-Instruct déjà quantifié en 4 bits, via MLX-LM et Metal sur Apple Silicon. Le checkpoint MLX est verrouillé à la révision `8b403126fc14f14cfc99bb4cfa72ecbc129ea677`. Le dataset est le même que LoRA ; l’expérience utilise le rang 8, les projections q/v et 30 étapes. Le résultat est un adaptateur MLX, distinct des adaptateurs PEFT. Le premier téléchargement récupère environ 869 Mo de poids.

Les deux notebooks utilisent le même `.venv` du projet. Pour installer les dépendances QLoRA : `uv sync --locked --extra fine-tuning --extra audio --extra qlora`. Redémarrer le noyau lorsque le modèle change et terminer la session LoRA avant d’exécuter QLoRA. Aucun plafond mémoire personnalisé.
