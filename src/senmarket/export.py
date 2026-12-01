"""Export JSON Lines (une ligne JSON par enregistrement) des tables nettoyées."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


def exporter_jsonl(df: pd.DataFrame, chemin: Path, table: str) -> None:
    """Écrit `df` en JSON Lines UTF-8. Dates en texte ISO, valeurs absentes en null."""
    sortie = df.copy()
    fmt = "%Y-%m-%d %H:%M:%S" if table == "navigation" else "%Y-%m-%d"
    for col in sortie.columns:
        if pd.api.types.is_datetime64_any_dtype(sortie[col]):
            sortie[col] = sortie[col].dt.strftime(fmt)
    sortie.to_json(chemin, orient="records", lines=True, force_ascii=False)
