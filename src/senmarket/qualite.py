"""Contrôle qualité d'une partition produite (chapitre 8) : lit les FICHIERS écrits sur le disque.

`verifier_partition(run_date)` renvoie la liste des anomalies (vide = partition saine). C'est le même type de
contrôle que le « pré-vol » du Module 1 : clés primaires, clés étrangères, cohérence des montants et des dates.
Aucune fonction ici n'écrit quoi que ce soit.
"""
from __future__ import annotations

import re

import pandas as pd

from senmarket import chemins
from senmarket.nettoyage import COLONNES, DATES, FK, PK, PRIX_MAX_XOF, TYPES

PREFIXES = {"clients": "CLI", "vendeurs": "VEN", "produits": "PRD", "commandes": "CMD", "lignes_commande": "LIG",
            "paiements": "PAI", "avis": "AVI", "navigation": "NAV"}
MOTIFS_CONNUS = re.compile(
    r"^(champ_obligatoire_absent:\w+|cle_primaire_absente:\w+|cle_primaire_conflit:\w+|doublon_exact|date_invalide:\w+|"
    r"date_future:\w+|quantite_invalide|prix_unitaire_invalide|prix_unitaire_outlier|montant_non_numerique|montant_incoherent|"
    r"montant_paiement_invalide|note_hors_intervalle|prix_catalogue_non_positif_ou_invalide|prix_catalogue_outlier|"
    r"cle_etrangere_invalide:\w+|valeur_invalide:\w+|avis_produit_hors_commande|avis_client_different_de_la_commande)$")


def partitions_disponibles() -> list[str]:
    """Dates (AAAA-MM-JJ) des partitions nettoyées présentes sur le disque."""
    racine = chemins.dossier_donnees() / "processed"
    if not racine.exists():
        return []
    return sorted(d.name.removeprefix("date=") for d in racine.glob("date=*") if d.is_dir())


def _lire_rejetes(rej, table):
    return pd.read_csv(rej / f"{table}_rejetes.csv", dtype=str, keep_default_na=False, na_values=[""])


def verifier_partition(run_date: str) -> list[str]:
    run_date = chemins.valider_date(run_date)
    proc, rej, raw = chemins.partition_processed(run_date), chemins.partition_rejected(run_date), chemins.partition_raw(run_date)
    for dossier in (proc, rej):
        if not dossier.exists():
            return [f"dossier absent : {dossier}"]
    a: list[str] = []
    t = {}
    for table in chemins.TABLES:
        t[table] = pd.read_parquet(proc / f"{table}.parquet")
        df = t[table]
        # --- schémas
        if list(df.columns) != COLONNES[table]:
            a.append(f"{table} : colonnes {list(df.columns)} différentes du contrat {COLONNES[table]}")
        for col, dtype in TYPES.get(table, {}).items():
            if str(df[col].dtype) != dtype:
                a.append(f"{table}.{col} : type {df[col].dtype}, {dtype} attendu")
        for col in DATES.get(table, []):
            if not str(df[col].dtype).startswith("datetime64"):
                a.append(f"{table}.{col} : type {df[col].dtype}, datetime64 attendu")
        # --- unicité et format des clés primaires
        pk = PK[table]
        if df[pk].isna().any() or not df[pk].is_unique:
            a.append(f"{table} : clé primaire {pk} absente ou dupliquée")
        if not df[pk].astype(str).str.fullmatch(PREFIXES[table] + r"\d{7}").all():
            a.append(f"{table} : identifiants {pk} hors format {PREFIXES[table]}+7 chiffres")
        # --- les trois formats ont les mêmes lignes
        n_csv = len(pd.read_csv(proc / f"{table}.csv", dtype=str, usecols=[pk]))
        with open(proc / "json" / f"{table}.jsonl", encoding="utf-8") as f:
            n_json = sum(1 for _ in f)
        if not (len(df) == n_csv == n_json):
            a.append(f"{table} : parquet={len(df)}, csv={n_csv}, jsonl={n_json} lignes (doivent être égaux)")

    # --- clés étrangères : aucune orpheline dans processed
    for table, col, parent, _ in FK:
        orphelins = int((~t[table][col].dropna().isin(t[parent][PK[parent]])).sum())
        if orphelins:
            a.append(f"{table}.{col} : {orphelins} clés étrangères orphelines vers {parent}")

    # --- cohérence quantité × prix, plages
    lg = t["lignes_commande"]
    if not (lg["montant_xof"] == lg["quantite"] * lg["prix_unitaire_xof"]).all():
        a.append("lignes_commande : montant_xof != quantite x prix_unitaire_xof")
    if not ((lg["quantite"] > 0).all() and lg["prix_unitaire_xof"].between(1, PRIX_MAX_XOF).all()):
        a.append("lignes_commande : quantité ≤ 0 ou prix hors de 1..1 000 000 XOF")
    if not t["avis"]["note"].between(1, 5).all():
        a.append("avis : note hors de 1 à 5")
    if (t["paiements"]["montant_xof"] < 0).any():
        a.append("paiements : montant négatif")

    # --- dates
    limite = pd.Timestamp(run_date) + pd.Timedelta(days=1)
    for table, cols in DATES.items():
        for col in cols:
            if (t[table][col] >= limite).any():
                a.append(f"{table}.{col} : date postérieure à {run_date}")
    cmd = t["commandes"].merge(t["clients"][["client_id", "date_inscription"]], on="client_id")
    if (cmd["date_commande"] < cmd["date_inscription"]).any():
        a.append("commandes : date_commande antérieure à date_inscription du client")
    pay = t["paiements"].merge(t["commandes"][["commande_id", "date_commande"]], on="commande_id")
    if (pay["date_paiement"] < pay["date_commande"]).any():
        a.append("paiements : date_paiement antérieure à date_commande")
    av = t["avis"].merge(t["commandes"][["commande_id", "client_id", "date_commande"]], on="commande_id", suffixes=("", "_cmd"))
    if (av["date_avis"] < av["date_commande"]).any() or (av["client_id"] != av["client_id_cmd"]).any():
        a.append("avis : date antérieure à la commande ou client différent de celui de la commande")
    paires = set(zip(lg["commande_id"], lg["produit_id"]))
    if not all(p in paires for p in zip(t["avis"]["commande_id"], t["avis"]["produit_id"])):
        a.append("avis : produit absent de la commande notée")

    # --- quarantaine : motif présent et connu sur chaque rejet ; bilan cohérent avec les fichiers
    bilan = pd.read_csv(rej / "bilan_nettoyage.csv").set_index("table")
    for table in chemins.TABLES:
        r = _lire_rejetes(rej, table)
        if len(r) != bilan.loc[table, "rejete"]:
            a.append(f"{table} : {len(r)} lignes dans _rejetes.csv, {bilan.loc[table, 'rejete']} dans le bilan")
        if len(t[table]) != bilan.loc[table, "accepte"]:
            a.append(f"{table} : {len(t[table])} lignes acceptées, {bilan.loc[table, 'accepte']} dans le bilan")
        if bilan.loc[table, "brut"] != bilan.loc[table, "accepte"] + bilan.loc[table, "rejete"]:
            a.append(f"{table} : brut != accepté + rejeté dans le bilan")
        if "raison_rejet" not in r.columns:
            a.append(f"{table}_rejetes.csv : colonne raison_rejet absente")
            continue
        if r["raison_rejet"].isna().any():
            a.append(f"{table}_rejetes.csv : {int(r['raison_rejet'].isna().sum())} rejets sans motif")
        else:
            inconnus = {m for motifs in r["raison_rejet"] for m in motifs.split(";") if not MOTIFS_CONNUS.match(m)}
            if inconnus:
                a.append(f"{table}_rejetes.csv : motifs inconnus {sorted(inconnus)}")
        if raw.exists():  # le brut sur disque a bien autant de lignes que le bilan
            n_brut = len(pd.read_csv(raw / f"{table}.csv", dtype=str, usecols=[0]))
            if n_brut != bilan.loc[table, "brut"]:
                a.append(f"{table} : {n_brut} lignes brutes sur disque, {bilan.loc[table, 'brut']} dans le bilan")
    motifs = pd.read_csv(rej / "motifs_rejet.csv")
    if bilan["rejete"].sum() > motifs["lignes"].sum():
        a.append("motifs_rejet.csv : moins de motifs que de lignes rejetées")
    return a
