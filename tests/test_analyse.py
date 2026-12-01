"""Tests de l'analyse : cas minuscules aux réponses connues, puis invariants sur une partition réelle."""
import pandas as pd
import pytest

from senmarket import analyse as a, generateur as g, nettoyage as n

RUN = "2026-10-29"


def ts(*d):
    return pd.to_datetime(list(d))


@pytest.fixture
def mini():
    """3 clients (dont 1 « Inconnue »), 3 commandes, 4 lignes ; toutes les réponses se calculent à la main."""
    cl = pd.DataFrame({"client_id": ["C1", "C2", "C3"], "ville": ["Dakar", "Thiès", "Inconnue"], "region": ["Dakar", "Thiès", "Inconnue"]})
    cmd = pd.DataFrame({"commande_id": ["K1", "K2", "K3"], "client_id": ["C1", "C2", "C3"],
                        "date_commande": ts("2026-01-10", "2026-01-20", "2026-02-05"), "statut": ["livree"] * 3})
    lg = pd.DataFrame({"ligne_commande_id": ["L1", "L2", "L3", "L4"], "commande_id": ["K1", "K1", "K2", "K3"],
                       "produit_id": ["P1", "P2", "P1", "P2"], "quantite": [1, 5, 2, 1],
                       "prix_unitaire_xof": [1000, 100, 1000, 100], "montant_xof": [1000, 500, 2000, 100]})
    pr = pd.DataFrame({"produit_id": ["P1", "P2"], "nom_produit": ["Cher", "Pas cher"], "categorie": ["x", "y"]})
    return {"clients": cl, "commandes": cmd, "lignes_commande": lg, "produits": pr}


def test_ca_par_ville_somme_egale_total_et_inconnue_a_part(mini):
    r = a.ca_par_ville(mini)
    assert r["ca_xof"].sum() == a.ca_total(mini["lignes_commande"]) == 3600
    assert list(r["ville"]) == ["Thiès", "Dakar", "Inconnue"]  # tri par CA décroissant, « Inconnue » en dernier même si elle pesait plus
    assert r.set_index("ville").loc["Dakar", "ca_xof"] == 1500


def test_jointure_qui_changerait_le_nombre_de_lignes_est_detectee(mini):
    mini["commandes"] = pd.concat([mini["commandes"], mini["commandes"].iloc[[0]]])  # commande en double
    with pytest.raises(Exception):  # validate="m:1" refuse la jointure
        a.lignes_avec_client(mini)


def test_client_orphelin_leve_une_erreur_claire(mini):
    mini["clients"] = mini["clients"].iloc[:2]
    with pytest.raises(a.AnalyseError, match="orphelines"):
        a.lignes_avec_client(mini)


def test_classements_par_quantite_et_par_ca_different(mini):
    c = a.classement_produits(mini).set_index("produit_id")
    assert c.loc["P2", "quantite"] == 6 and c.loc["P1", "quantite"] == 3
    assert c.loc["P2", "rang_quantite"] == 1 and c.loc["P1", "rang_ca"] == 1  # le moins cher se vend le plus, le plus cher rapporte le plus
    assert list(a.top_produits(mini, 1, "quantite")["produit_id"]) == ["P2"]
    assert list(a.top_produits(mini, 1, "ca_xof")["produit_id"]) == ["P1"]
    with pytest.raises(ValueError):
        a.top_produits(mini, par="note")


def test_panier_moyen_par_commande_different_de_la_moyenne_par_ligne(mini):
    p = a.panier_moyen(mini["lignes_commande"])
    assert p["panier_moyen_par_commande"] == pytest.approx(3600 / 3) == 1200
    assert p["moyenne_par_ligne"] == pytest.approx(3600 / 4) == 900
    assert p["panier_moyen_par_commande"] == pytest.approx(p["moyenne_par_ligne"] * p["lignes_par_commande"])


def test_conversion_compte_chaque_session_une_seule_fois():
    nav = pd.DataFrame({"session_id": ["S1", "S1", "S1", "S2", "S2", "S3", "S3", "S3", "S3"],
                        "type_evenement": ["vue_produit", "ajout_panier", "debut_paiement", "vue_produit", "ajout_panier",
                                           "vue_produit", "vue_produit", "ajout_panier", "debut_paiement"]})
    r = a.conversion_sessions(nav)
    assert r["sessions"] == 3 and r["sessions_paiement"] == 2
    assert r["taux_conversion"] == pytest.approx(2 / 3)
    assert r["vue_vers_panier"] == 1.0 and r["panier_vers_paiement"] == pytest.approx(2 / 3)


def test_conversion_colonne_absente():
    with pytest.raises(a.AnalyseError, match="session_id"):
        a.conversion_sessions(pd.DataFrame({"type_evenement": ["vue_produit"]}))


def test_cohortes_mois_0_vaut_100_et_somme_egale_clients(mini):
    cmd = pd.DataFrame({"client_id": ["A", "A", "B", "C", "C", "D", "D"],
                        "date_commande": ts("2026-01-05", "2026-02-10", "2026-01-20", "2026-02-02", "2026-03-15", "2026-01-03", "2026-03-01")})
    eff, pct = a.cohortes(cmd)
    assert (pct[0] == 100).all()
    assert eff[0].sum() == cmd["client_id"].nunique() == 4
    assert eff.loc[pd.Period("2026-01"), 1] == 1  # seul A revient le mois suivant
    assert pct.loc[pd.Period("2026-01"), 1] == pytest.approx(100 / 3)  # 1 client sur les 3 de janvier (A, B, D)
    assert eff.loc[pd.Period("2026-01"), 2] == 1  # D revient en mars
    assert pd.isna(pct.loc[pd.Period("2026-02"), 2])  # mois 2 de la cohorte de février = mai : jamais observé


def test_ecart_commande_encaisse():
    t = {"lignes_commande": pd.DataFrame({"montant_xof": [100, 200, 300]}),
         "commandes": pd.DataFrame({"commande_id": ["K1", "K2", "K3"]}),
         "paiements": pd.DataFrame({"commande_id": ["K1", "K2"], "statut_paiement": ["reussi", "echoue"], "montant_xof": [100, 200]})}
    r = a.ecart_commande_encaisse(t)
    assert r["ca_commande_xof"] == 600 and r["ca_encaisse_xof"] == 100
    assert (r["commandes_sans_paiement_reussi"], r["commandes_sans_aucun_paiement"], r["commandes_dont_paiement_non_reussi"]) == (2, 1, 1)


def test_partition_absente_message_clair(monkeypatch, tmp_path):
    monkeypatch.setenv("SENMARKET_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(a.AnalyseError, match="run_pipeline.py"):
        a.charger_tables(RUN)


# ---------- invariants sur une vraie partition ----------
@pytest.fixture
def reel(dossier):
    g.generer_partition(RUN, rows=6000, defauts=["tous"])
    n.nettoyer_partition(RUN)
    return a.charger_tables(RUN)


def test_invariants_sur_partition_reelle(reel):
    total = a.ca_total(reel["lignes_commande"])
    assert a.ca_par_ville(reel)["ca_xof"].sum() == total
    assert a.ca_par_region(reel)["ca_xof"].sum() == total
    classement = a.classement_produits(reel)
    assert classement["quantite"].sum() == reel["lignes_commande"]["quantite"].sum()
    assert classement["ca_xof"].sum() == total
    p = a.panier_moyen(reel["lignes_commande"])
    assert p["panier_moyen_par_commande"] > p["moyenne_par_ligne"]  # plusieurs lignes par commande
    assert p["commandes"] == reel["lignes_commande"]["commande_id"].nunique()
    c = a.conversion_sessions(reel["navigation"])
    assert c["sessions"] == reel["navigation"]["session_id"].nunique()
    assert c["sessions_paiement"] <= c["sessions_panier"] <= c["sessions_vue"] <= c["sessions"]
    eff, pct = a.cohortes(reel["commandes"])
    assert (pct[0] == 100).all() and eff[0].sum() == reel["commandes"]["client_id"].nunique()
    e = a.ecart_commande_encaisse(reel)
    assert e["ca_encaisse_xof"] <= e["ca_commande_xof"]
