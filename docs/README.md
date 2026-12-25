# MaintiDoc SAN — project documentation

MaintiDoc is a multimodal documentary assistant project for maintenance technicians. This folder contains source documents, planning material, and implementation reports. Consult each report's validation section to distinguish implemented behavior from future plans.

## Start here

Pour lancer le projet ou préparer une nouvelle installation, commencer par le [guide de démarrage et d’initialisation en français](reports/maintidoc-guide-demarrage-initialisation-fr.pdf).

1. [Project overview](project-overview.md) — purpose, users, current state, intended scope, and boundaries.
2. [Seven-phase roadmap](roadmap-7-phases.md) — work, deliverables, and completion checks for each phase.
3. [Phase 1 storage guide](phase-01-storage.md) — project structure, persistent storage, operating commands, and validation status.

4. [Phase 1 implementation report](reports/phase-01-implementation-report.pdf) — delivered changes, verification, commands and limits.

5. [Phase 2 guide](phase-02-retrieval.md) — enhanced retrieval, OCR, photo helper and execution limits.
6. [Phase 2 implementation report](reports/phase-02-implementation-report.pdf) — checks and measured results.

7. [Notebook Phase 1 — stockage](../notebooks/01-stockage-documentaire.ipynb) — extraction, provenance, vecteurs et persistance.
8. [Notebook Phase 2 — recherche et réponses](../notebooks/02-recherche-et-reponses-sourcees.ipynb) — OCR, recherche hybride, réponses sourcées et contrôles.
9. [Qdrant Docker guide](qdrant-docker.md) — current server connection, migrated libraries, persistence and commands.
10. [Phase 3 guide](phase-03-workflow.md) - controlled graph, durable clarification, cancellation and measured limits.
11. [Notebook Phase 3](../notebooks/03-orchestration-controlee.ipynb) - independent French walkthrough with deterministic scenarios and a real model run.
12. [Rapport des phases 1, 2 et 3](reports/maintidoc-phases-01-02-03-approche-et-outils.pdf) - problème, solution, justification des outils et résultats.

13. [Phase 4 — maintenance et validation humaine](phase-04-mcp.md).
14. [Phase 5 — comptes, sécurité et gouvernance](phase-05-security.md).
15. [Phase 5 bis — audio et Gemini Live](../phases/05bis-audio-video-temps-reel.md).
16. [Phase 6 — évaluation et limites](phase-06-evaluation.md).
17. [Phase 7 — déploiement et restauration sous Kiri](phase-07-deployment.md).
18. [Guide de démonstration](demo-guide.md) et [notebook de phase 7](../notebooks/07-deploiement-kiri-et-restauration.ipynb).

Chaque notebook contient ses propres imports, initialisations et explications en français. Ils s'exécutent successivement dans des noyaux distincts et réutilisent la même bibliothèque pédagogique persistante. Chaque phase suivante doit également avoir son propre notebook documenté lors de son implémentation.

## Source material in this folder

- Project brief — the broader product proposal, kept outside the repository.
- [Fictional SAN-LAB 2000 manual](Manuel_Maintenance_SAN_Projet_Integrateur.pdf) — demonstration corpus, not a real equipment manual.
- [Roadmap diagram](diagrams/feuille-de-route.png) — visual reference for the seven phases.
- [Agent architecture diagram](diagrams/architecture-agentique-rag.png) and [multimodal RAG pipeline](diagrams/pipeline-rag-multimodal.png) — design references.
- [Evolution of multimodal generative models](diagrams/evolution-modeles-generatifs.png) — background illustration.
- [Streamlit entry point](../app.py), [Phase 1 notebook](../notebooks/01-stockage-documentaire.ipynb) and [Phase 2 notebook](../notebooks/02-recherche-et-reponses-sourcees.ipynb) — application and separate French walkthroughs using the same services in an isolated teaching library.

Only sources explicitly listed in the corpus manifest belong in the equipment index. The project brief and architecture images are documentation, not maintenance evidence. Generated indexes and extracted assets belong in runtime storage, outside this source folder.
