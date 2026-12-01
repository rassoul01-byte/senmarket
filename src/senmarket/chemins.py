"""Seul endroit qui construit les chemins du projet.

Aucun autre module ne construit un chemin à la main :
data/raw/date=..., data/processed/date=..., data/rejected/date=..., logs/.
"""
from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

RACINE = Path(__file__).resolve().parents[2]
load_dotenv(RACINE / ".env")

TABLES = (
    "clients", "vendeurs", "produits", "commandes",
    "lignes_commande", "paiements", "avis", "navigation",
)
_MOTIF_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _resoudre(valeur: str) -> Path:
    chemin = Path(valeur)
    return chemin if chemin.is_absolute() else RACINE / chemin


def valider_date(run_date: str) -> str:
    """Vérifie le format AAAA-MM-JJ et renvoie la date telle quelle."""
    if not _MOTIF_DATE.match(run_date):
        raise ValueError(f"run-date invalide : {run_date!r} (attendu AAAA-MM-JJ)")
    date.fromisoformat(run_date)  # lève ValueError si la date n'existe pas
    return run_date


def dossier_donnees() -> Path:
    return _resoudre(os.getenv("SENMARKET_DATA_DIR", "data"))


def dossier_logs() -> Path:
    return _resoudre(os.getenv("SENMARKET_LOG_DIR", "logs"))


def graine() -> int:
    return int(os.getenv("SENMARKET_SEED", "42"))


def partition_raw(run_date: str) -> Path:
    return dossier_donnees() / "raw" / f"date={valider_date(run_date)}"


def partition_processed(run_date: str) -> Path:
    return dossier_donnees() / "processed" / f"date={valider_date(run_date)}"


def partition_rejected(run_date: str) -> Path:
    return dossier_donnees() / "rejected" / f"date={valider_date(run_date)}"


def fichier_log(run_date: str) -> Path:
    return dossier_logs() / f"pipeline_{valider_date(run_date)}.log"


def dossier_rapports() -> Path:
    """reports/ (figures, rapport shell, résumé d'analyse). Surchargeable par SENMARKET_REPORTS_DIR (tests)."""
    return _resoudre(os.getenv("SENMARKET_REPORTS_DIR", "reports"))


def dossier_figures() -> Path:
    return dossier_rapports() / "figures"


def dossier_analyse(run_date: str) -> Path:
    return dossier_rapports() / "analyse" / f"date={valider_date(run_date)}"
