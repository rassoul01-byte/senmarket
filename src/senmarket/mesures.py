"""Mesures de formats de fichiers (chapitre 3) : temps de lecture, poids, types inférés.

Méthode : pour chaque format, 1 lecture à froid (page cache du fichier vidée avec
posix_fadvise quand le système le permet) puis 5 lectures chronométrées ; on garde la médiane.
La première lecture est mesurée à part (colonne `froid_s`) mais jamais mélangée à la médiane.
"""
from __future__ import annotations

import os
import statistics
import time
from pathlib import Path

import pandas as pd

FORMATS = ("csv", "json", "jsonl", "parquet")
EXTENSIONS = {"csv": "csv", "json": "json", "jsonl": "jsonl", "parquet": "parquet"}


def exporter(df: pd.DataFrame, dossier: Path, nom: str) -> dict[str, Path]:
    """Écrit `df` dans les 4 formats et renvoie {format: chemin}."""
    dossier.mkdir(parents=True, exist_ok=True)
    chemins = {f: dossier / f"{nom}.{EXTENSIONS[f]}" for f in FORMATS}
    df.to_csv(chemins["csv"], index=False, lineterminator="\n")
    df.to_json(chemins["json"], orient="records", force_ascii=False, date_format="iso")
    df.to_json(chemins["jsonl"], orient="records", lines=True, force_ascii=False, date_format="iso")
    df.to_parquet(chemins["parquet"], index=False)
    return chemins


def lire(format_: str, chemin: Path) -> pd.DataFrame:
    if format_ == "csv":
        return pd.read_csv(chemin)
    if format_ == "json":
        return pd.read_json(chemin, orient="records")
    if format_ == "jsonl":
        return pd.read_json(chemin, orient="records", lines=True)
    if format_ == "parquet":
        return pd.read_parquet(chemin)
    raise ValueError(f"format inconnu : {format_!r} (attendu : {', '.join(FORMATS)})")


def vider_cache(chemin: Path) -> bool:
    """Demande au noyau d'oublier les pages du fichier (lecture « à froid »). Renvoie True si possible."""
    if not hasattr(os, "posix_fadvise"):
        return False
    try:
        fd = os.open(chemin, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)
        return True
    except OSError:
        return False


def chronometrer(format_: str, chemin: Path, repetitions: int = 5) -> dict:
    """Une lecture à froid (ignorée dans la médiane) + `repetitions` lectures, médiane."""
    if repetitions < 1:
        raise ValueError("repetitions doit être >= 1")
    froid_possible = vider_cache(chemin)
    t = time.perf_counter()
    df = lire(format_, chemin)
    froid = time.perf_counter() - t
    mesures = []
    for _ in range(repetitions):
        t = time.perf_counter()
        df = lire(format_, chemin)
        mesures.append(time.perf_counter() - t)
    return {"format": format_, "froid_s": froid, "mediane_s": statistics.median(mesures),
            "taille_mo": chemin.stat().st_size / 1e6, "froid_reel": froid_possible, "df": df}


def comparer(df: pd.DataFrame, dossier: Path, nom: str, repetitions: int = 5) -> pd.DataFrame:
    """Tableau (format, froid, médiane, taille, nb de colonnes par dtype) pour une table."""
    chemins = exporter(df, dossier, nom)
    lignes = []
    for f in FORMATS:
        r = chronometrer(f, chemins[f], repetitions)
        lu = r.pop("df")
        r["types"] = ", ".join(f"{k}:{v}" for k, v in lu.dtypes.astype(str).value_counts().items())
        r["lignes_lues"] = len(lu)
        lignes.append(r)
    res = pd.DataFrame(lignes)
    base = res.loc[res["format"] == "csv", "mediane_s"].iloc[0]
    res["temps_rel_csv"] = res["mediane_s"] / base  # CSV = 1 ; 0,7 = 30 % plus rapide ; 20 = 20 fois plus lent
    return res


def types_par_format(df: pd.DataFrame, dossier: Path, nom: str, colonne: str) -> pd.DataFrame:
    """Type Pandas d'une colonne après un aller-retour dans chaque format."""
    chemins = exporter(df, dossier, nom)
    return pd.DataFrame({"format": list(FORMATS),
                         "dtype": [str(lire(f, chemins[f])[colonne].dtype) for f in FORMATS]})


def lire_par_morceaux(chemin: Path, taille: int = 50_000) -> pd.DataFrame:
    """Lecture CSV par morceaux de `taille` lignes, recollée : doit égaler read_csv complet."""
    if taille < 1:
        raise ValueError("taille doit être >= 1")
    return pd.concat(pd.read_csv(chemin, chunksize=taille), ignore_index=True)


def tableau_markdown(res: pd.DataFrame) -> str:
    entete = "| Format | Lecture à froid (s) | Médiane de 5 (s) | Poids (Mo) | Temps relatif (CSV = 1) | Types inférés |\n|---|---|---|---|---|---|\n"
    corps = "\n".join(f"| {r.format} | {r.froid_s:.3f} | {r.mediane_s:.3f} | {r.taille_mo:.1f} | {r.temps_rel_csv:.2f} | {r.types} |"
                      for r in res.itertuples())
    return entete + corps
