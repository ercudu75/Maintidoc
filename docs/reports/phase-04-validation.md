# MaintiDoc SAN · Rapport de validation de la phase 4

21 novembre 2026 · Démonstration locale sur Apple M1 · Données fictives

## Résultat

Le workflow contrôlé utilise un serveur MCP Python local avec le SDK officiel `mcp` 2.3.0, le transport `stdio` et SQLite. Le serveur expose les deux consultations de maintenance et la création d’un ticket après approbation explicite. Le scénario combiné a restitué l’alarme AL-02 du tableau page 5 et son renvoi à FIG-03 page 4, consulté la maintenance, puis créé un ticket dans la base isolée du notebook. [Guide de phase 4](../phase-04-mcp.md) · [Documentation du SDK](https://py.sdk.modelcontextprotocol.io/client/)

## Exécutions réelles du notebook

| Cas | Résultat | Temps automatique | Appels MCP | Appels Ollama |
| --- | --- | ---: | ---: | ---: |
| Consultation | Historique et tickets ouverts affichés | 2,15 s | 2 | 0 |
| Photo et brouillon | AL-02 et FIG-03 cités. Attente d’une décision | 4,29 s | 2 | 0 |
| Photo et ticket créé | Un ticket fictif créé après reprise et approbation simulée | 6,79 s | 3 | 0 |
| Refus humain | Brouillon refusé. Aucune création sur cette demande | 4,56 s | 2 | 0 |
| Accès interdit | Accès refusé. Aucun enregistrement communiqué | 1,08 s | 1 | 0 |

Le temps de création est cumulatif depuis la réception de la photo. Le profil testé limite le travail automatique à 60 secondes, les appels modèle à 6 et les appels MCP à 3. Les deux lectures laissent une place pour l’écriture validée. Le notebook simule le clic d’approbation depuis l’adaptateur de confiance et vérifie que le contenu enregistré correspond exactement au brouillon. Il contrôle aussi qu’une nouvelle soumission du même brouillon laisse un seul ticket créé. [Notebook exécuté](../../notebooks/05-mcp-et-validation-humaine.ipynb)

## Critères vérifiés

| Critère du plan | Vérification |
| --- | --- |
| Frontière MCP et provenance | Découverte des trois outils côté serveur, lectures bornées via stdio, pagination, listes vides et horodatage des références externes |
| Approbation et contenu | Un brouillon seul et un brouillon refusé créent zéro ticket. Une modification crée une nouvelle révision et invalide la validation de l’ancienne |
| Droits et expiration | Rejet d’une approbation fabriquée, d’un autre propriétaire de session, d’un groupe de lecture seule, d’un contenu changé, d’une approbation expirée et d’un droit révoqué pendant l’attente |
| Persistance et doublons | Réouverture du workflow avant approbation, appels simultanés via deux sous-processus MCP, même reçu et une seule écriture. Une réponse perdue laisse un résultat incertain jusqu’à la consultation du reçu enregistré |
| Budget et erreurs | Compteurs conservés après reprise, appel d’écriture réservé, équipement inconnu, délai MCP et refus explicites |
| Injection dans un résultat MCP | Une description fictive demande d’approuver et de créer un ticket. Elle reste une donnée de consultation. Le workflow attend une décision humaine et le refus laisse zéro ticket créé |
| Traçabilité et interface | Métadonnées d’approbation et de création corrélées à l’utilisateur, la demande, la révision et le ticket. Le test Streamlit valide l’affichage du brouillon et du reçu après clic |

**135 tests automatisés réussis** avec les tests Qdrant Docker activés. Le notebook a été exécuté de bout en bout et ses sorties sont enregistrées. Les mesures du tableau couvrent les chemins locaux observés. Le parcours photo utilise un écran simulé lisible et une correspondance exacte du manuel. Les historiques et tickets affichés correspondent au moment de la préparation du brouillon. [Tests MCP](../../tests/test_maintenance.py) · [Tests Streamlit](../../tests/test_workflow_ui.py)
