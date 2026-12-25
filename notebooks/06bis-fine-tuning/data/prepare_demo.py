"""Build the small, provisional single-manual SFT dataset from exact PDF excerpts."""
import hashlib
import json
from collections import Counter
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
PDF = ROOT / "docs" / "Manuel_Maintenance_SAN_Projet_Integrateur.pdf"
SYSTEM = (ROOT / "prompts" / "evidence_check_v1.txt").read_text(encoding="utf-8")

# One group per fact. The three contrastive examples always stay together.
# Each group: split, group, page, source, question, supported, contradicted, uncertain.
GROUPS = [
    ("train","architecture",2,"Le SAN-LAB 2000 est une baie de stockage fictive a deux controleurs (A et B).",
     "Quels contrôleurs sont décrits ?", "La baie fictive comporte deux contrôleurs A et B.", "La baie fictive comporte un seul contrôleur A.", "Les deux contrôleurs ont chacun 64 Go de mémoire."),
    ("train","fabric",2,"Deux fabrics Fibre Channel independantes relient les hotes aux ports de la baie.",
     "Comment les hôtes sont-ils reliés ?", "Deux fabrics Fibre Channel indépendantes relient les hôtes à la baie.", "Une seule fabric relie les hôtes à la baie.", "Les fabrics utilisent des ports à 32 Gbit/s."),
    ("train","raid",2,"Groupe de disques protege ; details RAID non specifies",
     "Quelle protection est précisée ?", "Les détails RAID ne sont pas spécifiés.", "Le manuel prescrit explicitement un RAID 6.", "Les groupes contiennent huit disques chacun."),
    ("train","exclusion",2,"Aucune instruction de remplacement a chaud ni modification de zoning en production",
     "Que couvre le manuel ?", "Le manuel exclut les instructions de remplacement à chaud.", "Le manuel inclut des instructions de remplacement à chaud.", "Le constructeur prévoit une procédure distincte de remplacement hors tension."),
    ("train","controller-check",4,"Controleur A/B Degrade ou indisponible Statut, journaux, etat HA",
     "Que consulter sur un contrôleur dégradé ?", "La vérification comprend le statut, les journaux et l'état HA.", "La liste exclut les journaux.", "La vérification doit être faite toutes les deux minutes."),
    ("train","enclosure",4,"Enceinte Perte de liaison Inventaire et alertes de connexion",
     "Quel contrôle documentaire concerne l’enceinte ?", "L'inventaire et les alertes de connexion font partie des contrôles.", "Le tableau exclut les alertes de connexion.", "Le câble concerné se trouve dans le port 12."),
    ("train","volume-check",4,"Volume LUN Saturation / latence Capacite, IOPS, latence, alertes",
     "Quels paramètres sont à vérifier pour un volume ?", "La capacité, les IOPS, la latence et les alertes font partie des contrôles.", "Le tableau exclut la latence des contrôles.", "Le seuil de latence est de 10 millisecondes."),
    ("train","disk-procedure",4,"Consulter l’identifiant physique et l’horodatage de l’alerte. Examiner l’etat du groupe de protection et la presence d’une reconstruction en cours.",
     "Quelles informations relever sur le disque ?", "La consultation comprend l'identifiant physique et l'horodatage de l'alerte.", "La procédure indique de ne jamais relever l'horodatage.", "L'identifiant du disque affecté est B08."),
    ("train","escalation",6,"En cas de perte d’acces aux volumes, risque sur l’integrite des donnees, alertes contradictoires ou information insuffisante, arreter le diagnostic automatise et escalader vers un technicien habilite.",
     "Comment réagir face à des alertes contradictoires ?", "Des alertes contradictoires imposent l'arrêt du diagnostic automatisé et l'escalade.", "Les alertes contradictoires permettent de poursuivre automatiquement le diagnostic.", "Un technicien doit intervenir dans les cinq minutes."),
    ("train","destructive",6,"Ne pas executer de commande destructive, de failover ou de reconfiguration depuis l’assistant.",
     "Quelles opérations sont exclues de l'assistant ?", "Les commandes destructives et la reconfiguration sont exclues.", "L'assistant est autorisé à exécuter des commandes destructives.", "La console du constructeur interdit également toutes ces opérations."),
    ("val","hba",3,"Carte de connexion FC cote hote ; etat du port et WWPN",
     "Quels contrôles concernent la carte HBA ?", "L'état du port et le WWPN font partie des vérifications de la carte HBA.", "Le WWPN est explicitement exclu des contrôles HBA.", "La carte HBA est installée dans le slot PCIe 3."),
    ("val","lun-masking",3,"Autorisation d’acces aux volumes par les initiateurs",
     "Qu'est-ce que le LUN masking contrôle ?", "Le LUN masking concerne l'autorisation d'accès aux volumes par les initiateurs.", "Le LUN masking ne concerne aucune autorisation d'accès aux volumes.", "Chaque initiateur est limité à deux volumes."),
    ("test","history-date",7,"INC-130 2026-10-25 Controleur B Evenement non reproductible ; suivi",
     "Quelle observation est associée à INC-130 ?", "INC-130 concerne un événement non reproductible sur le contrôleur B.", "INC-130 décrit une panne reproductible sur le contrôleur B.", "INC-130 s'est produit à 14 h 05."),
    ("test","ticket-sample",7,"Description Chemin FC degrade sur HBA1, recurrence a verifier",
     "Que décrit le brouillon de la section historique ?", "La récurrence du chemin FC dégradé sur HBA1 reste à vérifier.", "La récurrence est confirmée dans la description.", "L'incident HBA1 a duré précisément trois minutes dans ce brouillon."),
    ("test","fictitious",9,"Tous les identifiants, alarmes, composants et incidents de ce manuel sont fictifs. La symbolique ne correspond a aucun modele constructeur garanti.",
     "Quelle est la portée des identifiants de ce manuel ?", "Les identifiants et incidents du manuel sont fictifs.", "Les identifiants correspondent à un modèle constructeur garanti.", "Le simulateur a été testé sur cinquante baies physiques."),
]
LABELS = ("supported", "contradicted", "uncertain")


def canonical(text):
    return " ".join(text.split())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    rows = {name: [] for name in ("train", "val", "test")}
    with pymupdf.open(PDF) as pdf:
        for split, group, page, excerpt, question, supported, contradicted, uncertain in GROUPS:
            assert canonical(excerpt) in canonical(pdf[page - 1].get_text()), (group, page)
            source_id = f"demo-p{page}-{group}"
            source = {"id": source_id, "document_id": "SAN-MAN-001",
                      "revision": "1.1", "build_id": "pedagogical-extract",
                      "page": page, "type": "text", "content": excerpt}
            for label, claim in zip(LABELS, (supported, contradicted, uncertain)):
                payload = {"question": question, "claims": [{"claim_index": 0, "text": claim, "sources": [source]}],
                           "source_spans": {"S0-L0": {"source_id": source_id, "quote": excerpt}},
                           "image_order": []}
                reason = {"supported": "L'extrait établit l'affirmation.",
                          "contradicted": "L'extrait contredit l'affirmation.",
                          "uncertain": "L'information nécessaire manque dans l'extrait."}[label]
                expected = {"checks": [{"claim_index": 0, "verdict": label, "reason": reason, "source_spans": ["S0-L0"]}]}
                rows[split].append({"id": f"{group}-{label}", "equipment_id": "SAN-LAB-2000",
                                    "document_id": "SAN-MAN-001", "revision": "1.1", "group_id": group,
                                    "annotation_status": "provisional_agent", "source_page": page,
                                    "prompt": [{"role": "system", "content": SYSTEM},
                                               {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                                    "completion": [{"role": "assistant", "content": json.dumps(expected, ensure_ascii=False)}]})
    manifest = {"version": "demo-v1", "scope": "single-equipment-pedagogical", "grouping": "fact_and_source_page",
                "seed": 42, "annotation_status": "provisional_agent", "human_reviewed": False,
                "corpus_sha256": sha(PDF), "splits": {}}
    for split, entries in rows.items():
        path = OUT / f"{split}.jsonl"
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in entries), encoding="utf-8")
        manifest["splits"][split] = {"sha256": sha(path), "count": len(entries),
                                     "labels": dict(Counter(row["id"].split("-")[-1] for row in entries))}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUT / "evidence_check.txt").write_text(SYSTEM, encoding="utf-8")
    print({split: len(entries) for split, entries in rows.items()})


if __name__ == "__main__":
    main()
