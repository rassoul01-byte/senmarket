"""Tests de la visualisation : préparation des données (exacte) et production des PNG (existence, lisibilité minimale)."""
import pandas as pd
import pytest

from senmarket import analyse as a, generateur as g, nettoyage as n, visualisation as v

RUN = "2026-10-29"


@pytest.fixture
def reel(dossier):
    g.generer_partition(RUN, rows=6000, defauts=["tous"])
    n.nettoyer_partition(RUN)
    return a.charger_tables(RUN)


def test_cinq_figures_png_non_vides(reel, tmp_path):
    fichiers = v.generer_figures(RUN, tmp_path / "figs")
    assert [f.name for f in fichiers] == list(v.NOMS_FIGURES) and len(fichiers) == 5
    for f in fichiers:
        assert f.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and f.stat().st_size > 10_000


def test_villes_principales_sont_huit_et_sans_inconnue(reel):
    j = v.preparer_villes_principales(reel)
    assert j["ville"].nunique() == 8 and a.INCONNUE not in set(j["ville"])
    assert list(j["ville"].cat.categories)[0] == "Dakar"  # classées par CA décroissant


def test_table_clients_une_ligne_par_client_sans_correlation_triviale(reel):
    tc = v.preparer_table_clients(reel, RUN)
    assert tc.index.is_unique
    assert list(tc.columns) == ["nb_commandes", "ca_total", "panier_moyen", "note_moyenne", "anciennete_jours"]
    assert tc.index.isin(reel["clients"]["client_id"]).all()
    assert tc["ca_total"].sum() == reel["lignes_commande"]["montant_xof"].sum()  # aucun CA perdu ni compté deux fois
    assert tc.corr(method="spearman").abs().where(~pd.DataFrame(__import__("numpy").eye(5, dtype=bool), index=tc.columns, columns=tc.columns)).max().max() < 0.99
    assert tc["note_moyenne"].notna().sum() < len(tc)  # peu de clients ont une note


def test_ca_mensuel_signale_les_mois_incomplets_aux_deux_extremites(reel):
    m = v.preparer_ca_mensuel(reel, RUN)
    assert m["ca_xof"].sum() == reel["lignes_commande"]["montant_xof"].sum()
    assert list(m["complet"]).count(False) == 2
    assert not m["complet"].iloc[0] and not m["complet"].iloc[-1] and m["complet"].iloc[1:-1].all()


def test_ca_mensuel_mois_complet_si_fenetre_alignee():
    t = {"lignes_commande": pd.DataFrame({"ligne_commande_id": ["L"], "commande_id": ["K"], "montant_xof": [10]}),
         "commandes": pd.DataFrame({"commande_id": ["K"], "client_id": ["C"], "date_commande": pd.to_datetime(["2026-03-15"]), "statut": ["livree"]}),
         "clients": pd.DataFrame({"client_id": ["C"], "ville": ["Dakar"], "region": ["Dakar"]})}
    m = v.preparer_ca_mensuel(t, "2026-03-31", jours=89)  # 2 janvier -> 31 mars
    assert len(m) == 1 and bool(m["complet"].iloc[0])


@pytest.mark.parametrize("fonction,arg", [
    (v.graphique_histogramme, pd.DataFrame({"autre": [1]})),
    (v.graphique_barplot, pd.DataFrame({"nom_produit": ["x"]})),
    (v.graphique_heatmap, pd.DataFrame({"nb_commandes": [1]})),
])
def test_colonnes_absentes_message_clair(fonction, arg, tmp_path):
    with pytest.raises(v.VisualisationError, match="colonnes absentes"):
        fonction(arg, tmp_path / "x.png")
    assert not (tmp_path / "x.png").exists()  # aucun fichier partiel


def test_donnees_vides_message_clair(tmp_path):
    with pytest.raises(v.VisualisationError, match="aucune donnée"):
        v.graphique_histogramme(pd.DataFrame({"montant_xof": []}), tmp_path / "x.png")
