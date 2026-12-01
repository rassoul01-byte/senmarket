"""Tests de qualité sur la partition PRODUITE par le pipeline (fichiers sur disque).

Ils sont ignorés (pas en échec) s'il n'existe aucune partition nettoyée. Pour cibler une date :
    SENMARKET_PARTITION_DATE=2026-10-29 python -m pytest tests/test_qualite_donnees.py
"""
import os
import shutil

import pandas as pd
import pytest

from senmarket import chemins, generateur as g, nettoyage as n, qualite

CIBLE = os.getenv("SENMARKET_PARTITION_DATE")
DATES = [CIBLE] if CIBLE else qualite.partitions_disponibles()


@pytest.fixture(params=DATES or [None])
def date(request):
    if request.param is None:
        pytest.skip("aucune partition nettoyée dans data/processed : lance run_pipeline.py --generer d'abord")
    return request.param


def test_partition_saine(date):
    assert qualite.verifier_partition(date) == []


def test_cles_primaires_uniques_et_cles_etrangeres_sans_orphelin(date):
    proc = chemins.partition_processed(date)
    for table, pk in n.PK.items():
        assert pd.read_parquet(proc / f"{table}.parquet")[pk].is_unique
    tables = {t: pd.read_parquet(proc / f"{t}.parquet") for t in chemins.TABLES}
    for table, col, parent, _ in n.FK:
        assert tables[table][col].dropna().isin(tables[parent][n.PK[parent]]).all(), f"{table}.{col}"


def test_montant_egal_quantite_fois_prix_et_aucune_date_future(date):
    proc = chemins.partition_processed(date)
    lg = pd.read_parquet(proc / "lignes_commande.parquet")
    assert (lg["montant_xof"] == lg["quantite"] * lg["prix_unitaire_xof"]).all()
    assert (pd.read_parquet(proc / "commandes.parquet")["date_commande"] <= pd.Timestamp(date)).all()


def test_chaque_rejet_a_un_motif_et_le_bilan_colle_aux_fichiers(date):
    rej = chemins.partition_rejected(date)
    bilan = pd.read_csv(rej / "bilan_nettoyage.csv")
    for _, l in bilan.iterrows():
        fichier = pd.read_csv(rej / f"{l['table']}_rejetes.csv", dtype=str)
        assert len(fichier) == l["rejete"] and fichier["raison_rejet"].notna().all()
        assert l["brut"] == l["accepte"] + l["rejete"]


# ---------------- test d'erreur : le contrôle doit DÉTECTER une partition abîmée ----------------
@pytest.fixture
def partition_abimee(dossier):
    g.generer_partition("2026-10-29", rows=1500, defauts=["tous"])
    n.nettoyer_partition("2026-10-29")
    return "2026-10-29"


def test_partition_saine_generee_a_la_volee(partition_abimee):
    assert qualite.verifier_partition(partition_abimee) == []


def test_detecte_une_cle_primaire_dupliquee(partition_abimee):
    f = chemins.partition_processed(partition_abimee) / "clients.parquet"
    df = pd.read_parquet(f)
    pd.concat([df, df.iloc[[0]]]).to_parquet(f, index=False)
    assert any("clients : clé primaire client_id absente ou dupliquée" in x for x in qualite.verifier_partition(partition_abimee))


def test_detecte_une_cle_etrangere_orpheline(partition_abimee):
    f = chemins.partition_processed(partition_abimee) / "paiements.parquet"
    df = pd.read_parquet(f)
    df.loc[0, "commande_id"] = "CMD9999999"
    df.to_parquet(f, index=False)
    assert any("orphelines vers commandes" in x for x in qualite.verifier_partition(partition_abimee))


def test_detecte_un_rejet_sans_motif_et_un_bilan_faux(partition_abimee):
    rej = chemins.partition_rejected(partition_abimee)
    f = rej / "lignes_commande_rejetes.csv"
    df = pd.read_csv(f, dtype=str)
    df.loc[0, "raison_rejet"] = None
    df.to_csv(f, index=False)
    b = pd.read_csv(rej / "bilan_nettoyage.csv")
    b.loc[b["table"] == "avis", "rejete"] += 1
    b.to_csv(rej / "bilan_nettoyage.csv", index=False)
    anomalies = qualite.verifier_partition(partition_abimee)
    assert any("rejets sans motif" in x for x in anomalies) and any("avis : " in x and "bilan" in x for x in anomalies)


def test_partition_absente_est_signalee_sans_exception(dossier):
    assert "dossier absent" in qualite.verifier_partition("2026-01-01")[0]
