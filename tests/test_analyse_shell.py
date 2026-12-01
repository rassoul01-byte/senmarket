"""Tests du script shell : ses résultats doivent concorder avec Pandas, et ses erreurs être claires."""
import os
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from senmarket import chemins, generateur as g

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyse.sh"
RUN = "2026-10-29"


@pytest.fixture
def partition(dossier, monkeypatch):
    monkeypatch.setenv("SENMARKET_REPORT_DIR", str(dossier / "rapports"))
    g.generer_partition(RUN, rows=4000, defauts=["tous"])
    return chemins.partition_raw(RUN)


def lancer(*args, check=False):
    return subprocess.run([str(SCRIPT), *args], capture_output=True, text=True, env=os.environ.copy())


def rapport(dossier):
    return (dossier / "rapports" / f"date={RUN}" / "rapport_shell.txt").read_text(encoding="utf-8")


def test_le_script_est_executable_et_prudent():
    texte = SCRIPT.read_text(encoding="utf-8").splitlines()
    assert texte[0] == "#!/bin/bash" and os.access(SCRIPT, os.X_OK)
    assert any(l.startswith("set -") and "e" in l and "u" in l and "pipefail" in l for l in texte)
    assert 'RUN_DATE="${1:?Usage: ./analyse.sh AAAA-MM-JJ}"' in texte


def test_nombre_de_lignes_shell_egal_pandas(partition, dossier):
    r = lancer(RUN)
    assert r.returncode == 0, r.stderr
    attendu = len(pd.read_csv(partition / "lignes_commande.csv"))
    assert f"hors en-tête) : {attendu}" in rapport(dossier)


def test_erreurs_du_journal_egales_au_decompte_python(partition, dossier):
    attendu = sum("ERROR" in l for l in (partition / "senmarket.log").read_text(encoding="utf-8").splitlines())
    lancer(RUN)
    assert f"senmarket.log : {attendu}" in rapport(dossier)


def test_dix_villes_shell_egales_pandas_valeurs_vides_comprises(partition, dossier):
    lancer(RUN)
    clients = pd.read_csv(partition / "clients.csv")
    pandas = clients["ville"].fillna("(vide)").value_counts().head(10)
    bloc = rapport(dossier).split("3. Dix villes")[1].split("4. Montants")[0].strip().splitlines()[1:]
    shell = {l.split(maxsplit=1)[1]: int(l.split()[0]) for l in bloc if l.strip()}
    assert "(vide)" in shell  # premier indice des valeurs manquantes
    assert sorted(shell.values(), reverse=True) == sorted(pandas.values, reverse=True)
    assert all(shell[v] == n for v, n in pandas.items())


def test_aberrants_shell_egaux_pandas_et_limites_de_awk(partition, dossier):
    lancer(RUN)
    lg = pd.read_csv(partition / "lignes_commande.csv", dtype=str)
    num = pd.to_numeric(lg["montant_xof"], errors="coerce")
    assert f"nombre : {int((num > 10_000_000).sum())}" in rapport(dossier)
    texte = int((lg["montant_xof"].notna() & num.isna()).sum())
    vides = int(lg["montant_xof"].isna().sum())
    assert f"montants vides : {vides}" in rapport(dossier) and f"montants en texte (ex. 45 000 FCFA) : {texte}" in rapport(dossier)
    assert texte > 0  # ces montants échappent au test numérique d'awk : c'est la limite à connaître


def test_le_rapport_n_est_pas_ecrit_a_cote_des_donnees(partition, dossier):
    avant = sorted(p.name for p in partition.iterdir())
    lancer(RUN)
    assert sorted(p.name for p in partition.iterdir()) == avant  # la partition source n'a pas bougé
    assert (dossier / "rapports" / f"date={RUN}" / "rapport_shell.err").exists()


@pytest.mark.parametrize("args,message", [([], "Usage"), (["29/10/2026"], "date invalide"), (["2026-02-31"], "date invalide")])
def test_arguments_invalides(args, message, dossier):
    r = lancer(*args)
    assert r.returncode != 0 and message in r.stderr


def test_partition_inexistante_message_clair_et_aucun_dossier(dossier, monkeypatch):
    monkeypatch.setenv("SENMARKET_REPORT_DIR", str(dossier / "rapports"))
    r = lancer("2026-12-25")
    assert r.returncode == 1 and "n'existe pas" in r.stderr and "run_pipeline.py --run-date 2026-12-25 --generer" in r.stderr
    assert not (dossier / "rapports").exists()


def test_colonne_absente_echec_propre(partition, dossier):
    f = partition / "clients.csv"
    f.write_text(f.read_text(encoding="utf-8").replace("ville", "commune", 1), encoding="utf-8")
    r = lancer(RUN)
    assert r.returncode != 0 and "Échec de analyse.sh" in r.stderr
    assert "colonne ville introuvable" in (dossier / "rapports" / f"date={RUN}" / "rapport_shell.err").read_text(encoding="utf-8")
