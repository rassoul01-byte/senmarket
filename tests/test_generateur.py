"""Tests du générateur : invariants de la « vérité », défauts, reproductibilité, écriture."""
import hashlib

import numpy as np
import pandas as pd
import pytest

from senmarket import generateur as g

RUN = "2026-10-29"
PK = {"clients": "client_id", "vendeurs": "vendeur_id", "produits": "produit_id", "commandes": "commande_id",
      "lignes_commande": "ligne_commande_id", "paiements": "paiement_id", "avis": "avis_id",
      "navigation": "evenement_id"}
FK = [("produits", "vendeur_id", "vendeurs", "vendeur_id"), ("commandes", "client_id", "clients", "client_id"),
      ("lignes_commande", "commande_id", "commandes", "commande_id"),
      ("lignes_commande", "produit_id", "produits", "produit_id"),
      ("paiements", "commande_id", "commandes", "commande_id"), ("avis", "client_id", "clients", "client_id"),
      ("avis", "produit_id", "produits", "produit_id"), ("avis", "commande_id", "commandes", "commande_id"),
      ("navigation", "client_id", "clients", "client_id"), ("navigation", "produit_id", "produits", "produit_id")]


@pytest.fixture(scope="module")
def verite():
    return g.generer_verite(RUN, rows=3000)


@pytest.fixture
def dossier(monkeypatch, tmp_path):
    monkeypatch.setenv("SENMARKET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SENMARKET_LOG_DIR", str(tmp_path / "logs"))
    return tmp_path


def empreintes(partition):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(partition.iterdir())}


# ---------------- invariants de la vérité ----------------
def test_huit_tables_et_ordres_de_grandeur(verite):
    assert set(verite) == set(PK)
    assert len(verite["lignes_commande"]) == 3000
    assert len(verite["vendeurs"]) == 20 and len(verite["produits"]) == 40
    assert len(verite["commandes"]) == pytest.approx(3000 / 2.5, rel=0.02)
    assert len(verite["navigation"]) == pytest.approx(2 * 3000, rel=0.1)


@pytest.mark.parametrize("table,pk", PK.items())
def test_cles_primaires_uniques_et_prefixees(verite, table, pk):
    assert verite[table][pk].is_unique
    assert verite[table][pk].str.fullmatch(r"[A-Z]{3}\d{7}").all()


@pytest.mark.parametrize("table,col,parent,pcol", FK)
def test_aucune_cle_etrangere_orpheline(verite, table, col, parent, pcol):
    valeurs = verite[table][col].dropna()
    assert valeurs.isin(verite[parent][pcol]).all()


def test_montant_egal_quantite_fois_prix(verite):
    lg = verite["lignes_commande"]
    assert (lg["montant_xof"] == lg["quantite"] * lg["prix_unitaire_xof"]).all()
    assert (lg["quantite"] > 0).all()


def test_prix_paye_proche_du_catalogue(verite):
    m = verite["lignes_commande"].merge(verite["produits"], on="produit_id")
    assert ((m["prix_unitaire_xof"] - m["prix_catalogue_xof"]).abs() <= 0.1 * m["prix_catalogue_xof"] + 0.5).all()
    assert m["prix_unitaire_xof"].ne(m["prix_catalogue_xof"]).any()  # il y a bien des promotions


def test_dates_dans_la_plage_et_apres_inscription(verite):
    run = pd.Timestamp(RUN)
    cmd = verite["commandes"].merge(verite["clients"], on="client_id")
    assert (cmd["date_commande"] <= run).all()
    assert (cmd["date_commande"] >= run - pd.Timedelta(days=365)).all()
    assert (cmd["date_commande"] >= cmd["date_inscription"]).all()
    assert (verite["clients"]["date_inscription"] <= run).all()
    assert (verite["navigation"]["date_evenement"] < run + pd.Timedelta(days=1)).all()


def test_un_avis_pointe_vers_un_produit_de_sa_commande(verite):
    av = verite["avis"].merge(verite["commandes"], on="commande_id", suffixes=("", "_cmd"))
    assert len(av) == len(verite["avis"]) > 0
    assert (av["client_id"] == av["client_id_cmd"]).all()
    assert (av["date_avis"] >= av["date_commande"]).all() and (av["statut"] == "livree").all()
    paires = set(zip(verite["lignes_commande"]["commande_id"], verite["lignes_commande"]["produit_id"]))
    assert all((c, p) in paires for c, p in zip(av["commande_id"], av["produit_id"]))
    assert av["note"].between(1, 5).all()


def test_paiements_realistes(verite):
    pay, cmd = verite["paiements"], verite["commandes"]
    assert pay["commande_id"].is_unique
    sans_paiement = 1 - len(pay) / len(cmd)
    assert 0.005 < sans_paiement < 0.04
    assert pay["methode_paiement"].value_counts(normalize=True)["wave"] == pytest.approx(0.45, abs=0.04)
    somme = verite["lignes_commande"].groupby("commande_id")["montant_xof"].sum()
    ecart = (pay.set_index("commande_id")["montant_xof"] != somme.reindex(pay["commande_id"]).to_numpy()).mean()
    assert 0 < ecart < 0.03  # écarts volontaires (frais, remises), pas des défauts


def test_navigation_entonnoir_et_sessions_anonymes(verite):
    nav = verite["navigation"]
    rang = nav["type_evenement"].map({"vue_produit": 0, "ajout_panier": 1, "debut_paiement": 2})
    assert (rang.groupby(nav["session_id"]).diff().dropna() >= 0).all()
    sessions = nav.groupby("session_id").agg(paiement=("type_evenement", lambda s: (s == "debut_paiement").any()),
                                             anonyme=("client_id", lambda s: s.isna().all()))
    assert sessions["paiement"].mean() == pytest.approx(0.15, abs=0.04)
    assert sessions["anonyme"].mean() == pytest.approx(0.30, abs=0.04)


def test_tirages_ponderes_dakar_domine(verite):
    part = verite["clients"]["ville"].value_counts(normalize=True)
    assert part.index[0] == "Dakar" and part.iloc[0] == pytest.approx(0.33 / 0.96, abs=0.04)


def test_une_minorite_de_clients_fait_la_majorite_du_ca(verite):
    m = verite["lignes_commande"].merge(verite["commandes"], on="commande_id")
    ca = m.groupby("client_id")["montant_xof"].sum().sort_values(ascending=False)
    top = ca.head(int(len(ca) * 0.3)).sum() / ca.sum()
    assert top > 0.5
    assert (verite["commandes"]["client_id"].value_counts() > 1).sum() > 0.1 * len(verite["clients"])


def test_noms_avec_accents_et_telephones(verite):
    assert verite["clients"]["nom_client"].str.contains("[éèïâô]", regex=True).any()
    tel = verite["clients"]["telephone"].dropna()
    assert tel.str.fullmatch(r"\+221 7\d \d{3} \d{2} \d{2}").all()


# ---------------- reproductibilité ----------------
def test_meme_graine_meme_date_memes_donnees(verite):
    autre = g.generer_verite(RUN, rows=3000)
    for nom in PK:
        pd.testing.assert_frame_equal(verite[nom], autre[nom])


def test_graine_ou_date_differente_change_les_donnees(verite):
    assert not g.generer_verite(RUN, rows=3000, graine=43)["clients"]["nom_client"].equals(verite["clients"]["nom_client"])
    assert not g.generer_verite("2026-10-30", rows=3000)["clients"]["nom_client"].equals(verite["clients"]["nom_client"])


# ---------------- erreurs ----------------
@pytest.mark.parametrize("kwargs", [{"rows": 5}, {"jours": 0}, {"run_date": "29/10/2026"}])
def test_parametres_invalides_levent_une_erreur_claire(kwargs):
    params = {"run_date": RUN, "rows": 100, "jours": 30} | kwargs
    with pytest.raises(ValueError):
        g.generer_verite(**params)


@pytest.mark.parametrize("defauts,taux,message", [
    (["inconnu"], {}, "Défaut inconnu"),
    (["outlier"], {"outlier": 1.5}, "fraction entre 0 et 1"),
    (["outlier"], {"doublon_ligne": 0.1}, "pas activé"),
    (["encodage_latin1"], {"encodage_latin1": 0.1}, "taux réglable"),
])
def test_defauts_et_taux_invalides(defauts, taux, message):
    with pytest.raises(ValueError, match=message):
        g.resoudre_defauts(defauts, taux)


def test_parser_taux():
    assert g.parser_taux(["outlier=0.02", "doublon_ligne=0,1"]) == {"outlier": 0.02, "doublon_ligne": 0.1}
    with pytest.raises(ValueError, match="nom=valeur"):
        g.parser_taux(["outlier"])
    with pytest.raises(ValueError, match="nombre"):
        g.parser_taux(["outlier=beaucoup"])


def test_tous_active_les_huit_defauts_de_donnees_sans_les_defauts_de_fichier():
    actifs, fichiers = g.resoudre_defauts(["tous"])
    assert set(actifs) == set(g.DEFAUTS_DONNEES) and fichiers == ()


# ---------------- défauts ----------------
@pytest.fixture(scope="module")
def sale():
    v = g.generer_verite(RUN, rows=10000)
    actifs, _ = g.resoudre_defauts(["tous"])
    brut, bilan = g.injecter_defauts(v, RUN, actifs)
    return v, brut, bilan


def test_sans_defaut_rien_ne_change(verite):
    brut, bilan = g.injecter_defauts(verite, RUN, {})
    assert bilan.empty
    for nom in PK:
        pd.testing.assert_frame_equal(verite[nom], brut[nom])


def test_bilan_coherent_avec_les_taux_a_un_point_pres(sale):
    _, _, bilan = sale
    assert set(bilan["defaut"]) == set(g.DEFAUTS_DONNEES)
    assert (bilan["taux_observe"] - bilan["taux_demande"]).abs().max() <= 0.01


def test_bilan_coherent_avec_les_donnees_reellement_abimees(sale):
    v, brut, bilan = sale

    def injecte(defaut, colonne=None):
        b = bilan[bilan["defaut"] == defaut]
        return int(b[b["colonne"] == colonne]["lignes_injectees"].iloc[0] if colonne else b["lignes_injectees"].iloc[0])

    lg, cl = brut["lignes_commande"], brut["clients"]
    assert len(lg) - len(v["lignes_commande"]) == injecte("doublon_ligne")
    assert lg.duplicated().sum() == injecte("doublon_ligne")
    assert (lg["prix_unitaire_xof"] == g.PRIX_OUTLIER).sum() == injecte("outlier")
    assert (lg["quantite"] <= 0).sum() == injecte("quantite_negative")
    assert sum(isinstance(x, str) for x in lg["montant_xof"]) == injecte("montant_texte")
    assert lg["montant_xof"].isna().sum() == injecte("valeurs_manquantes", "montant_xof")
    assert cl["email"].isna().sum() == injecte("valeurs_manquantes", "email")
    assert cl["ville"].isna().sum() == injecte("valeurs_manquantes", "ville+region")
    assert cl["region"].isna().sum() == cl["ville"].isna().sum()
    assert (brut["commandes"]["date_commande"] > pd.Timestamp(RUN)).sum() == injecte("date_future")
    orphelins = ~brut["paiements"]["commande_id"].isin(brut["commandes"]["commande_id"])
    assert orphelins.sum() == injecte("paiement_orphelin")
    abimes = cl["nom_client"].notna() & (cl["nom_client"] != v["clients"]["nom_client"])
    assert abimes.sum() == injecte("encodage_nom")


def test_les_copies_sont_exactes_et_les_montants_textes_lisibles(sale):
    _, brut, _ = sale
    lg = brut["lignes_commande"]
    copies = lg[lg.duplicated(keep=False)]
    assert len(copies) > 0 and copies["ligne_commande_id"].value_counts().eq(2).all()
    textes = [x for x in lg["montant_xof"] if isinstance(x, str)]
    assert all(("FCFA" in x) or ("F CFA" in x) or ("XOF" in x) for x in textes)


def test_la_verite_n_est_pas_modifiee_par_l_injection(sale):
    v, _, _ = sale
    assert v["lignes_commande"]["montant_xof"].dtype == np.int64
    assert v["clients"]["ville"].notna().all()


def test_le_mojibake_est_reparable():
    assert g._mojibake("Aïssatou") == "AÃ¯ssatou"
    assert "AÃ¯ssatou".encode("latin-1").decode("utf-8") == "Aïssatou"


# ---------------- écriture de la partition ----------------
def test_partition_complete_et_journal(dossier):
    dest = g.generer_partition(RUN, rows=500, defauts=["tous"])
    attendus = {f"{t}.csv" for t in PK} | {"bilan_generation.csv", "senmarket.log"}
    assert {f.name for f in dest.iterdir()} == attendus
    assert not list(dest.parent.glob("*.tmp"))
    journal = (dest / "senmarket.log").read_text(encoding="utf-8").splitlines()
    assert all(l.startswith(RUN) for l in journal)
    assert {" INFO ", " WARN ", " ERROR "} <= {f" {l.split()[2]} " for l in journal}
    assert "500 lignes chargées" not in journal[0]
    assert any("lignes_commande: " in l and " lignes chargées" in l for l in journal)
    ligne = pd.read_csv(dest / "lignes_commande.csv", dtype=str)
    assert len(ligne) >= 500


def test_relance_a_l_identique_memes_empreintes(dossier):
    dest = g.generer_partition(RUN, rows=800, defauts=["tous"])
    h1 = empreintes(dest)
    g.generer_partition(RUN, rows=800, defauts=["tous"], ecraser=True)
    assert empreintes(dest) == h1


def test_refuse_d_ecraser_une_partition_existante(dossier):
    g.generer_partition(RUN, rows=300)
    with pytest.raises(FileExistsError, match="--ecraser"):
        g.generer_partition(RUN, rows=300)


def test_defauts_de_fichier(dossier):
    dest = g.generer_partition(RUN, rows=300, defauts=["encodage_latin1", "colonne_manquante"])
    with pytest.raises(UnicodeDecodeError):
        (dest / "clients.csv").read_text(encoding="utf-8")
    assert "quantite" not in (dest / "lignes_commande.csv").read_text(encoding="utf-8").splitlines()[0]
    bilan = pd.read_csv(dest / "bilan_generation.csv")
    assert set(bilan["defaut"]) == {"encodage_latin1", "colonne_manquante"}


def test_un_echec_ne_laisse_aucun_dossier_partiel(dossier):
    with pytest.raises(ValueError):
        g.generer_partition(RUN, rows=300, defauts=["inconnu"])
    assert not (dossier / "data").exists()
