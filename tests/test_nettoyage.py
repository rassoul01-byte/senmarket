"""Tests du nettoyage : un test par fonction pure, erreurs de lecture, bilan rapproché de la génération."""
import hashlib

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest

from senmarket import chemins, generateur as g, nettoyage as n

RUN = "2026-10-29"


def s(*valeurs):
    return pd.Series(list(valeurs), dtype="string")


# ---------------- fonctions pures ----------------
@pytest.mark.parametrize("texte,attendu", [
    ("45 000 FCFA", 45000), ("45000 F CFA", 45000), ("45.000 XOF", 45000), ("45000", 45000),
    ("1.234.567 XOF", 1234567), ("  8 500 fcfa ", 8500), ("45\u00a0000 FCFA", 45000), ("-3", -3),
])
def test_clean_montant_formats_valides(texte, attendu):
    valeurs, illisible = n.clean_montant(s(texte))
    assert valeurs.iloc[0] == attendu and not illisible.iloc[0]


@pytest.mark.parametrize("texte", ["abc", "45,5 FCFA", "12.5", "quarante mille", "45 000 euros"])
def test_clean_montant_texte_illisible(texte):
    valeurs, illisible = n.clean_montant(s(texte))
    assert pd.isna(valeurs.iloc[0]) and illisible.iloc[0]


def test_clean_montant_vide_n_est_pas_illisible():
    valeurs, illisible = n.clean_montant(pd.Series([None, ""], dtype="string"))
    assert valeurs.isna().all() and not illisible.any()


def test_clean_dates_invalide_et_future():
    d, invalide, future = n.clean_dates(s("2026-10-01", "2026-10-30", "pas-une-date", None), RUN)
    assert list(invalide) == [False, False, True, True]
    assert list(future) == [False, True, False, False]
    assert str(d.dtype) == "datetime64[ns]"


def test_clean_dates_horodatage():
    _, invalide, future = n.clean_dates(s("2026-10-29 23:59:59", "2026-10-30 00:00:01"), RUN, "%Y-%m-%d %H:%M:%S")
    assert list(invalide) == [False, False] and list(future) == [False, True]


def test_clean_doublons_exact_et_conflit():
    df = pd.DataFrame({"id": ["A", "A", "B", "B", "C", None], "v": ["1", "1", "1", "2", "3", "4"]})
    exact, conflit = n.clean_doublons(df, "id")
    assert list(exact) == [False, True, False, False, False, False]  # on garde la première copie
    assert list(conflit) == [False, False, True, True, False, False]  # B : contenus différents, tout rejeté


def test_clean_encodage_repare_sans_toucher_au_reste():
    texte, repare = n.clean_encodage(s("AÃ¯ssatou", "Aïssatou", "Ndèye Fatou", "Ã", None))
    assert texte.iloc[0] == "Aïssatou" and texte.iloc[1] == "Aïssatou" and texte.iloc[2] == "Ndèye Fatou"
    assert list(repare) == [True, False, False, False, False]
    assert texte.iloc[3] == "Ã"  # irréparable : laissé tel quel


def test_valider_cles_n_accepte_que_les_parents_acceptes():
    invalide = n.valider_cles(s("P1", "P2", None, "P9"), s("P1", "P2"))
    assert list(invalide) == [False, False, False, True]  # une clé vide n'est pas « invalide » ici


def test_mise_en_quarantaine_garde_les_valeurs_brutes_et_le_motif():
    brut = pd.DataFrame({"a": ["x", "y", "z"]})
    acceptees, rejetees = n.mettre_en_quarantaine(brut, brut.assign(a=["X", "Y", "Z"]),
                                                  np.array(["", "doublon_exact", ""], dtype=object))
    assert list(acceptees["a"]) == ["X", "Z"]
    assert list(rejetees["a"]) == ["y"] and list(rejetees["raison_rejet"]) == ["doublon_exact"]


def test_motifs_cumules_separes_par_point_virgule():
    m = n._Motifs(2)
    m.ajouter(np.array([True, False]), "a")
    m.ajouter(np.array([True, True]), "b")
    assert list(m.v) == ["a;b", "b"]


# ---------------- lecture : échec propre ----------------
def test_colonne_manquante_message_clair(dossier):
    g.generer_partition(RUN, rows=300, defauts=["colonne_manquante"])
    with pytest.raises(n.FichierInvalide, match=r"lignes_commande\.csv : colonne obligatoire absente : quantite"):
        n.lire_partition_raw(RUN)


def test_fichier_latin1_message_clair(dossier):
    g.generer_partition(RUN, rows=300, defauts=["encodage_latin1"])
    with pytest.raises(n.FichierInvalide, match=r"clients\.csv : encodage invalide"):
        n.lire_partition_raw(RUN)


def test_fichier_absent(dossier):
    g.generer_partition(RUN, rows=300)
    (chemins.partition_raw(RUN) / "avis.csv").unlink()
    with pytest.raises(n.FichierInvalide, match=r"avis\.csv : fichier absent"):
        n.lire_partition_raw(RUN)


def test_echec_de_lecture_ne_cree_aucun_dossier_de_sortie(dossier):
    g.generer_partition(RUN, rows=300, defauts=["colonne_manquante", "encodage_latin1"])
    with pytest.raises(n.FichierInvalide) as e:
        n.nettoyer_partition(RUN)
    assert "clients.csv" in str(e.value) and "lignes_commande.csv" in str(e.value)  # les deux problèmes sont cités
    assert not chemins.partition_processed(RUN).parent.exists()
    assert not chemins.partition_rejected(RUN).parent.exists()


# ---------------- nettoyage de bout en bout ----------------
@pytest.fixture
def partition(dossier):
    g.generer_partition(RUN, rows=10000, defauts=["tous"])
    return n.nettoyer_partition(RUN)


def bilan_gen():
    return pd.read_csv(chemins.partition_raw(RUN) / "bilan_generation.csv")


def injecte(defaut, colonne=None):
    b = bilan_gen()
    b = b[b["defaut"] == defaut]
    return int((b[b["colonne"] == colonne] if colonne else b)["lignes_injectees"].iloc[0])


def lignes_avec(res, table, motif):
    return int(res.rejetees[table]["raison_rejet"].str.split(";").explode().str.startswith(motif).sum())


def corrections(res, nom):
    return int(res.corrections.set_index("correction").loc[nom, "lignes"])


def test_brut_egal_accepte_plus_rejete(partition):
    assert (partition.bilan["brut"] == partition.bilan["accepte"] + partition.bilan["rejete"]).all()


def test_aucune_cle_orpheline_ni_doublon_ni_date_future_dans_processed(partition):
    n.verifier_invariants(partition, RUN)  # lève InvariantViolee sinon


def test_chaque_ecart_avec_la_generation_s_explique(partition):
    assert lignes_avec(partition, "lignes_commande", "doublon_exact") == injecte("doublon_ligne")
    assert lignes_avec(partition, "lignes_commande", "prix_unitaire_outlier") == injecte("outlier")
    assert lignes_avec(partition, "lignes_commande", "quantite_invalide") == injecte("quantite_negative")
    assert lignes_avec(partition, "commandes", "date_future") == injecte("date_future")
    assert corrections(partition, "montant_texte_converti") == injecte("montant_texte")
    assert corrections(partition, "montant_recalcule") == injecte("valeurs_manquantes", "montant_xof")
    assert corrections(partition, "encodage_repare") == injecte("encodage_nom")
    assert corrections(partition, "ville_inconnue") == injecte("valeurs_manquantes", "ville+region")
    assert corrections(partition, "nom_inconnu") == injecte("valeurs_manquantes", "nom_client")
    assert corrections(partition, "email_laisse_vide") == injecte("valeurs_manquantes", "email")


def test_cascade_date_future(partition):
    rej = partition.rejetees
    for table in ("lignes_commande", "paiements", "avis"):
        fk = rej[table][rej[table]["raison_rejet"].str.contains("cle_etrangere_invalide:commande_id")]
        assert len(fk) > 0
    orphelins = injecte("paiement_orphelin")
    assert lignes_avec(partition, "paiements", "cle_etrangere_invalide") >= orphelins
    cmd_rejetees = set(rej["commandes"]["commande_id"])
    cascade = rej["lignes_commande"][rej["lignes_commande"]["raison_rejet"].str.contains("cle_etrangere_invalide")]
    assert set(cascade["commande_id"]) <= cmd_rejetees  # chaque ligne en cascade vient d'une commande rejetée


def test_les_lignes_normales_sont_toutes_gardees(partition):
    verite = g.generer_verite(RUN, rows=10000)
    ids_acceptes = set(partition.acceptees["lignes_commande"]["ligne_commande_id"])
    cmd_future = set(partition.rejetees["commandes"]["commande_id"])
    attendues = verite["lignes_commande"]
    sain = attendues[~attendues["commande_id"].isin(cmd_future)]
    manquantes = set(sain["ligne_commande_id"]) - ids_acceptes
    rej = partition.rejetees["lignes_commande"]
    directs = rej[rej["raison_rejet"].str.contains("prix_unitaire_outlier|quantite_invalide")]
    assert manquantes == set(directs["ligne_commande_id"]) & set(sain["ligne_commande_id"])  # rien d'autre n'est perdu
    assert 0 < len(manquantes) <= injecte("outlier") + injecte("quantite_negative")  # les autres sont partis par cascade


def test_montants_corriges_egalent_quantite_fois_prix_et_valent_la_verite(partition):
    acc = partition.acceptees["lignes_commande"]
    assert (acc["montant_xof"] == acc["quantite"] * acc["prix_unitaire_xof"]).all()
    verite = g.generer_verite(RUN, rows=10000)["lignes_commande"].set_index("ligne_commande_id")
    acc = acc.set_index("ligne_commande_id")
    assert (acc["montant_xof"] == verite.loc[acc.index, "montant_xof"]).all()  # montants texte et manquants restitués


def test_noms_repares_et_imputations(partition):
    cl = partition.acceptees["clients"].set_index("client_id")
    verite = g.generer_verite(RUN, rows=10000)["clients"].set_index("client_id")
    assert not cl["nom_client"].str.contains("[ÃÂ]", regex=True).any()
    retrouves = cl["nom_client"] == verite.loc[cl.index, "nom_client"]
    assert retrouves.sum() >= len(cl) - injecte("valeurs_manquantes", "nom_client")
    assert (cl["ville"] == "Inconnue").sum() == (cl["region"] == "Inconnue").sum() == injecte("valeurs_manquantes", "ville+region")
    assert cl["email"].isna().sum() == injecte("valeurs_manquantes", "email")


def test_motifs_rejet_coherents_avec_les_fichiers(partition, dossier):
    rej = chemins.partition_rejected(RUN)
    motifs = pd.read_csv(rej / "motifs_rejet.csv")
    bilan = pd.read_csv(rej / "bilan_nettoyage.csv")
    for _, l in bilan.iterrows():
        fichier = pd.read_csv(rej / f"{l['table']}_rejetes.csv", dtype=str)
        assert len(fichier) == l["rejete"]
        assert fichier["raison_rejet"].notna().all() and (fichier["raison_rejet"] != "").all()
    assert motifs["lignes"].sum() >= bilan["rejete"].sum()  # une ligne peut cumuler plusieurs motifs


def test_sorties_csv_parquet_jsonl_et_types(partition):
    proc = chemins.partition_processed(RUN)
    assert len(list(proc.glob("*.parquet"))) == 8 == len(list(proc.glob("*.csv"))) == len(list((proc / "json").glob("*.jsonl")))
    schema = pq.read_schema(proc / "lignes_commande.parquet")
    assert str(schema.field("quantite").type) == "int64" and str(schema.field("montant_xof").type) == "int64"
    assert str(pq.read_schema(proc / "commandes.parquet").field("date_commande").type).startswith("timestamp")
    assert str(pq.read_schema(proc / "produits.parquet").field("actif").type) == "bool"
    ligne = pd.read_json(proc / "json" / "lignes_commande.jsonl", lines=True, dtype=False).iloc[0]
    assert set(ligne.index) == set(n.COLONNES["lignes_commande"])
    assert len(pd.read_parquet(proc / "lignes_commande.parquet")) == partition.bilan.set_index("table").loc["lignes_commande", "accepte"]


def test_invariant_viole_est_detecte(partition):
    mauvais = n.Resultat({**partition.acceptees}, partition.rejetees, partition.bilan, partition.motifs, partition.corrections)
    pay = partition.acceptees["paiements"].copy()
    pay.loc[0, "commande_id"] = "CMD9999999"
    mauvais.acceptees["paiements"] = pay
    with pytest.raises(n.InvariantViolee, match="orphelines"):
        n.verifier_invariants(mauvais, RUN)


def test_relance_du_nettoyage_memes_empreintes(partition):
    def empreintes():
        return {f.relative_to(chemins.dossier_donnees()).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
                for d in (chemins.partition_processed(RUN), chemins.partition_rejected(RUN))
                for f in sorted(d.rglob("*")) if f.is_file() and f.suffix != ".parquet"}
    avant = empreintes()
    n.nettoyer_partition(RUN)
    assert empreintes() == avant


def test_jeu_sans_defaut_rien_n_est_rejete(dossier):
    g.generer_partition(RUN, rows=2000)
    res = n.nettoyer_partition(RUN)
    assert res.bilan["rejete"].sum() == 0 and res.motifs.empty
    assert res.corrections["lignes"].sum() == 0


# ---------------- cohérence avis / commande (règle ajoutée après le contrôle qualité) ----------------
def _mini_brut():
    """Mini jeu cohérent : 1 client, 1 vendeur, 1 produit, 1 commande de 2 lignes, 1 avis."""
    t = {
        "clients": pd.DataFrame({"client_id": ["CLI0000001"], "nom_client": ["A B"], "email": [None], "telephone": [None],
                                 "ville": ["Dakar"], "region": ["Dakar"], "date_inscription": ["2026-01-01"]}),
        "vendeurs": pd.DataFrame({"vendeur_id": ["VEN0000001"], "nom_vendeur": ["V"], "ville": ["Dakar"], "region": ["Dakar"]}),
        "produits": pd.DataFrame({"produit_id": ["PRD0000001", "PRD0000002"], "nom_produit": ["p1", "p2"], "categorie": ["c", "c"],
                                  "vendeur_id": ["VEN0000001"] * 2, "prix_catalogue_xof": ["1000", "2000"], "actif": ["True", "True"]}),
        "commandes": pd.DataFrame({"commande_id": ["CMD0000001"], "client_id": ["CLI0000001"], "date_commande": ["2026-02-01"], "statut": ["livree"]}),
        "lignes_commande": pd.DataFrame({"ligne_commande_id": ["LIG0000001", "LIG0000002"], "commande_id": ["CMD0000001"] * 2,
                                         "produit_id": ["PRD0000001", "PRD0000002"], "quantite": ["1", "1"],
                                         "prix_unitaire_xof": ["1000", "2000"], "montant_xof": ["1000", "2000"]}),
        "paiements": pd.DataFrame({"paiement_id": ["PAI0000001"], "commande_id": ["CMD0000001"], "methode_paiement": ["wave"],
                                   "statut_paiement": ["reussi"], "montant_xof": ["3000"], "date_paiement": ["2026-02-01"]}),
        "avis": pd.DataFrame({"avis_id": ["AVI0000001"], "client_id": ["CLI0000001"], "produit_id": ["PRD0000002"],
                              "commande_id": ["CMD0000001"], "note": ["5"], "date_avis": ["2026-02-10"]}),
        "navigation": pd.DataFrame({"evenement_id": ["NAV0000001"], "session_id": ["SES0000001"], "client_id": [None],
                                    "produit_id": [None], "type_evenement": ["vue_produit"], "date_evenement": ["2026-02-01 10:00:00"]}),
    }
    return t


def test_jeu_minimal_coherent_est_entierement_accepte():
    res = n.nettoyer(_mini_brut(), RUN)
    assert (res.bilan["rejete"] == 0).all()


def test_avis_perd_son_objet_si_la_ligne_du_produit_est_rejetee():
    t = _mini_brut()
    t["lignes_commande"].loc[1, "quantite"] = "-1"  # la ligne du produit noté devient invalide
    res = n.nettoyer(t, RUN)
    assert res.rejetees["avis"]["raison_rejet"].iloc[0] == "avis_produit_hors_commande"
    assert len(res.acceptees["avis"]) == 0 and len(res.acceptees["paiements"]) == 1  # la commande, elle, reste acceptée
    n.verifier_invariants(res, RUN)


def test_avis_d_un_autre_client_que_celui_de_la_commande_est_rejete():
    t = _mini_brut()
    t["clients"] = pd.concat([t["clients"], t["clients"].assign(client_id="CLI0000002")], ignore_index=True)
    t["avis"].loc[0, "client_id"] = "CLI0000002"
    res = n.nettoyer(t, RUN)
    assert res.rejetees["avis"]["raison_rejet"].iloc[0] == "avis_client_different_de_la_commande"
