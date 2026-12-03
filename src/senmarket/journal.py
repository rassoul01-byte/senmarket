"""Configuration du logging : console + fichier logs/pipeline_AAAA-MM-JJ.log."""
from __future__ import annotations

import logging
import os
from pathlib import Path

from senmarket import chemins

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
FORMAT_DATE = "%Y-%m-%d %H:%M:%S"


def configurer_logging(run_date: str, niveau: str | None = None) -> Path:
    """Branche la console et le fichier du jour. Renvoie le chemin du fichier log."""
    niveau = (niveau or os.getenv("SENMARKET_LOG_LEVEL", "INFO")).upper()
    fichier = chemins.fichier_log(run_date)
    fichier.parent.mkdir(parents=True, exist_ok=True)

    racine = logging.getLogger()
    racine.setLevel(niveau)
    for h in list(racine.handlers):  # évite les doublons si appelé deux fois
        racine.removeHandler(h)
        if isinstance(h, logging.FileHandler):
            h.close()  # sinon le fichier du run précédent reste ouvert (ResourceWarning)

    formateur = logging.Formatter(FORMAT, FORMAT_DATE)
    for handler in (logging.StreamHandler(), logging.FileHandler(fichier, encoding="utf-8")):
        handler.setFormatter(formateur)
        racine.addHandler(handler)
    return fichier
