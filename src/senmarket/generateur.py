"""Générateur de données SenMarket (chapitre 2).

Deux temps :
1. generer_verite()   -> 8 tables parfaitement cohérentes (« la vérité ») ;
2. injecter_defauts() -> défauts contrôlés, avec un bilan de ce qui a été injecté.
Puis ecrire_partition_raw() écrit data/raw/date=AAAA-MM-JJ/ de façon atomique.

Reproductibilité : la graine dérive de SENMARKET_SEED et de la date d'exécution.
Aucun datetime.now(), aucun hash() Python, tris explicites avant écriture.
"""
from __future__ import annotations

import logging
import os
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from faker import Faker

from senmarket import chemins

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Catalogue des défauts
# --------------------------------------------------------------------------
DEFAUTS_DONNEES = (
    "doublon_ligne", "valeurs_manquantes", "date_future", "montant_texte",
    "outlier", "quantite_negative", "encodage_nom", "paiement_orphelin",
)
DEFAUTS_FICHIER = ("encodage_latin1", "colonne_manquante")
TAUX_DEFAUT = {
    "doublon_ligne": 0.05, "valeurs_manquantes": 0.08, "date_future": 0.02,
    "montant_texte": 0.03, "outlier": 0.01, "quantite_negative": 0.01,
    "encodage_nom": 0.02, "paiement_orphelin": 0.01,
}
PRIX_OUTLIER = 99_999_999
FACULTATIFS = {"clients": ["telephone"], "navigation": ["client_id", "produit_id"]}
TAUX_AVIS = 0.10  # part des commandes livrées qui reçoivent un avis

# --------------------------------------------------------------------------
# Données de référence (listes sans caractère hors Latin-1)
# --------------------------------------------------------------------------
VILLES = [  # (ville, région, poids)
    ("Dakar", "Dakar", .33), ("Thiès", "Thiès", .08), ("Touba", "Diourbel", .07),
    ("Saint-Louis", "Saint-Louis", .06), ("Kaolack", "Kaolack", .06),
    ("Ziguinchor", "Ziguinchor", .05), ("Mbour", "Thiès", .05), ("Rufisque", "Dakar", .04),
    ("Diourbel", "Diourbel", .03), ("Louga", "Louga", .03), ("Tambacounda", "Tambacounda", .025),
    ("Kolda", "Kolda", .02), ("Fatick", "Fatick", .02), ("Richard-Toll", "Saint-Louis", .02),
    ("Matam", "Matam", .015), ("Kédougou", "Kédougou", .01), ("Sédhiou", "Sédhiou", .01),
    ("Kaffrine", "Kaffrine", .015), ("Tivaouane", "Thiès", .015), ("Joal-Fadiouth", "Thiès", .01),
]
PRENOMS = [
    "Aïssatou", "Fatou", "Ndèye Fatou", "Awa", "Mariama", "Khadija", "Aminata", "Rokhaya",
    "Coumba", "Marième", "Sokhna", "Binta", "Astou", "Dior", "Fama", "Yacine", "Mame Diarra",
    "Adja", "Cheikh", "Moussa", "Ibrahima", "Mamadou", "Ousmane", "Abdoulaye", "Modou",
    "Serigne", "Babacar", "Omar", "Alioune", "Pape", "Seydou", "Samba", "Idrissa", "Lamine",
    "Boubacar", "Demba", "Assane", "Souleymane", "Ibou", "Bachir",
]
NOMS = [
    "Diop", "Ndiaye", "Fall", "Sow", "Diallo", "Mbaye", "Sène", "Gueye", "Faye", "Sarr", "Ba",
    "Cissé", "Thiam", "Seck", "Ndao", "Sy", "Kane", "Niang", "Diouf", "Samb", "Badji", "Sané",
    "Bâ", "Camara", "Wade", "Mendy", "Tine", "Dione", "Lô", "Touré", "Diatta", "Ka", "Dème", "Kébé",
]
NOMS_VENDEURS = [
    "Teranga Mobile", "Maison Diop", "Ets Ndiaye & Frères", "Bazin Palace", "Sahel Alimentation",
    "Boutique Aminata", "Dakar Électro", "Sow Distribution", "Baobab Maison", "Casamance Négoce",
    "Kër Beauté", "Touba Commerce", "Wax & Style", "Fall Import-Export", "Niayes Fraîcheur",
    "Thiès Équipements", "Saint-Louis Trading", "Mbour Déco", "Kaolack Grains", "Gorée Création",
]
CATALOGUE = [  # (produit, catégorie, prix de catalogue XOF)
    ("Smartphone Tecno Spark 20", "téléphonie", 95000), ("Smartphone Samsung Galaxy A15", "téléphonie", 145000),
    ("Smartphone Itel A60", "téléphonie", 60000), ("Écouteurs sans fil", "téléphonie", 12000),
    ("Chargeur rapide USB-C", "téléphonie", 5000), ("Coque de protection", "téléphonie", 2500),
    ("Batterie externe 10000 mAh", "téléphonie", 9000),
    ("Bazin riche 5 mètres", "tissus et mode", 35000), ("Wax hollandais 6 yards", "tissus et mode", 18000),
    ("Boubou brodé homme", "tissus et mode", 45000), ("Robe en pagne", "tissus et mode", 22000),
    ("Sandales en cuir", "tissus et mode", 8500), ("Sac en cuir", "tissus et mode", 27000),
    ("Riz brisé 50 kg", "alimentation", 21500), ("Huile végétale 5 L", "alimentation", 7500),
    ("Sucre 25 kg", "alimentation", 16500), ("Lait en poudre 900 g", "alimentation", 4500),
    ("Thé vert 500 g", "alimentation", 2000), ("Farine de blé 25 kg", "alimentation", 11000),
    ("Piment moulu 250 g", "alimentation", 1000),
    ("Matelas 2 places", "maison", 85000), ("Ventilateur sur pied", "maison", 28000),
    ("Set de casseroles", "maison", 32000), ("Natte tressée", "maison", 6000), ("Lampe solaire", "maison", 15000),
    ("Réfrigérateur 250 L", "électroménager", 285000), ("Téléviseur LED 43 pouces", "électroménager", 165000),
    ("Fer à repasser", "électroménager", 11000), ("Mixeur", "électroménager", 14000),
    ("Cuisinière 4 feux", "électroménager", 120000), ("Climatiseur split 12000 BTU", "électroménager", 500000),
    ("Bouilloire électrique", "électroménager", 8000),
    ("Beurre de karité 500 g", "beauté", 3500), ("Savon noir 1 kg", "beauté", 4000),
    ("Parfum oriental", "beauté", 18000), ("Huile de coco 500 ml", "beauté", 5500), ("Henné naturel", "beauté", 1500),
    ("Ballon de football", "sport et loisirs", 7000), ("Tapis de yoga", "sport et loisirs", 9500),
    ("Maillot de sport", "sport et loisirs", 13500),
]
STATUTS_COMMANDE = ["livree", "expediee", "en_cours", "annulee"]
METHODES = ["wave", "orange_money", "carte", "especes"]
STATUTS_PAIEMENT = ["reussi", "echoue", "en_attente"]
TYPES_EVENEMENT = ["vue_produit", "ajout_panier", "debut_paiement"]


# --------------------------------------------------------------------------
# Utilitaires
# --------------------------------------------------------------------------
def _graine_base(graine: int, run_date: str) -> list[int]:
    return [int(graine), int(run_date.replace("-", ""))]


def _ids(prefixe: str, numeros) -> np.ndarray:
    """Identifiants texte préfixés : CLI0000001 (numéros 1-based)."""
    return np.char.add(prefixe, np.char.zfill(np.asarray(numeros).astype(str), 7)).astype(object)


def _dates(jours) -> np.ndarray:
    return np.asarray(jours, dtype="int64").astype("datetime64[D]").astype("datetime64[ns]")


def _verifier_parametres(rows: int, jours: int) -> None:
    if rows < 10:
        raise ValueError(f"--rows doit être au moins 10 (reçu {rows})")
    if jours < 1:
        raise ValueError(f"--jours doit être au moins 1 (reçu {jours})")


def resoudre_defauts(defauts=(), taux=None) -> tuple[dict[str, float], tuple[str, ...]]:
    """Valide --defauts / --taux. Renvoie ({défaut de données: taux}, défauts de fichier)."""
    demandes: list[str] = []
    for d in defauts or []:
        if d == "tous":
            demandes.extend(DEFAUTS_DONNEES)
        elif d in DEFAUTS_DONNEES or d in DEFAUTS_FICHIER:
            demandes.append(d)
        else:
            valides = ", ".join(("tous",) + DEFAUTS_DONNEES + DEFAUTS_FICHIER)
            raise ValueError(f"Défaut inconnu : {d!r}. Valeurs possibles : {valides}")
    demandes = list(dict.fromkeys(demandes))
    taux = dict(taux or {})
    for nom, valeur in taux.items():
        if nom not in DEFAUTS_DONNEES:
            raise ValueError(f"--taux : {nom!r} n'est pas un défaut à taux réglable")
        if nom not in demandes:
            raise ValueError(f"--taux {nom}=... : ce défaut n'est pas activé par --defauts")
        if not 0.0 <= valeur <= 1.0:
            raise ValueError(f"--taux {nom}={valeur} : le taux est une fraction entre 0 et 1 (0.05 pour 5 %)")
    actifs = {d: taux.get(d, TAUX_DEFAUT[d]) for d in DEFAUTS_DONNEES if d in demandes}
    fichiers = tuple(d for d in DEFAUTS_FICHIER if d in demandes)
    return actifs, fichiers


def parser_taux(liste) -> dict[str, float]:
    """['outlier=0.02', ...] -> {'outlier': 0.02}."""
    resultat: dict[str, float] = {}
    for item in liste or []:
        nom, sep, valeur = item.partition("=")
        if not sep:
            raise ValueError(f"--taux attend nom=valeur (reçu {item!r})")
        try:
            resultat[nom] = float(valeur.replace(",", "."))
        except ValueError:
            raise ValueError(f"--taux {item!r} : la valeur doit être un nombre") from None
    return resultat


# --------------------------------------------------------------------------
# 1. La « vérité » : un jeu propre et cohérent
# --------------------------------------------------------------------------
def generer_verite(run_date: str, rows: int = 10_000, jours: int = 365, graine: int | None = None) -> dict[str, pd.DataFrame]:
    run_date = chemins.valider_date(run_date)
    _verifier_parametres(rows, jours)
    graine = chemins.graine() if graine is None else int(graine)
    base = _graine_base(graine, run_date)
    rng = np.random.default_rng(base)
    fake = Faker("fr_FR")
    fake.seed_instance(graine * 100_000_000 + base[1])

    run_day = int(np.datetime64(run_date, "D").astype("int64"))
    start_day = run_day - jours
    n_cli = max(10, int(round(rows / 3)))
    n_cmd = min(rows, max(1, int(round(rows / 2.5))))

    villes = np.array([v[0] for v in VILLES], dtype=object)
    regions = np.array([v[1] for v in VILLES], dtype=object)
    p_villes = np.array([v[2] for v in VILLES], dtype=float)
    p_villes /= p_villes.sum()

    # --- vendeurs
    n_vend = len(NOMS_VENDEURS)
    v_ville = rng.choice(len(VILLES), n_vend, p=p_villes)
    vendeurs = pd.DataFrame({
        "vendeur_id": _ids("VEN", np.arange(1, n_vend + 1)),
        "nom_vendeur": np.array(NOMS_VENDEURS, dtype=object),
        "ville": villes[v_ville], "region": regions[v_ville],
    })

    # --- produits (popularité de type Zipf)
    n_prod = len(CATALOGUE)
    prix_cat = np.array([c[2] for c in CATALOGUE], dtype=np.int64)
    prod_vendeur = rng.integers(0, n_vend, n_prod)
    prod_actif = rng.random(n_prod) < 0.95
    p_prod = 1.0 / (rng.permutation(n_prod) + 1) ** 1.1
    p_prod /= p_prod.sum()
    produits = pd.DataFrame({
        "produit_id": _ids("PRD", np.arange(1, n_prod + 1)),
        "nom_produit": np.array([c[0] for c in CATALOGUE], dtype=object),
        "categorie": np.array([c[1] for c in CATALOGUE], dtype=object),
        "vendeur_id": vendeurs["vendeur_id"].to_numpy()[prod_vendeur],
        "prix_catalogue_xof": prix_cat, "actif": prod_actif,
    })

    # --- clients (quelques gros, beaucoup de petits)
    lo_ins = start_day - 540
    span_ins = run_day - lo_ins + 1
    insc = np.sort(lo_ins + np.minimum((rng.beta(1.3, 1.0, n_cli) * span_ins).astype(np.int64), span_ins - 1))
    c_ville = rng.choice(len(VILLES), n_cli, p=p_villes)
    prenoms = np.array(PRENOMS)[rng.integers(0, len(PRENOMS), n_cli)]
    noms = np.array(NOMS)[rng.integers(0, len(NOMS), n_cli)]
    nom_client = np.char.add(np.char.add(prenoms, " "), noms).astype(object)
    emails = np.array([fake.free_email() for _ in range(n_cli)], dtype=object)
    pref = rng.choice([70, 75, 76, 77, 78], n_cli, p=[.05, .10, .15, .45, .25])
    a, b, c = rng.integers(0, 1000, n_cli), rng.integers(0, 100, n_cli), rng.integers(0, 100, n_cli)
    tels = np.array([f"+221 {p} {x:03d} {y:02d} {z:02d}" for p, x, y, z in zip(pref, a, b, c)], dtype=object)
    tels = np.where(rng.random(n_cli) < 0.88, tels, None)
    clients = pd.DataFrame({
        "client_id": _ids("CLI", np.arange(1, n_cli + 1)), "nom_client": nom_client,
        "email": emails, "telephone": tels, "ville": villes[c_ville], "region": regions[c_ville],
        "date_inscription": _dates(insc),
    })
    activite = rng.lognormal(0.0, 1.1, n_cli)
    p_act = activite / activite.sum()

    # --- commandes
    cl_idx = rng.choice(n_cli, n_cmd, p=p_act)
    lo = np.maximum(insc[cl_idx], start_day)
    span = run_day - lo + 1
    d_cmd = lo + np.minimum((rng.beta(1.3, 1.0, n_cmd) * span).astype(np.int64), span - 1)
    ordre = np.argsort(d_cmd, kind="stable")
    cl_idx, d_cmd = cl_idx[ordre], d_cmd[ordre]
    recent = (run_day - d_cmd) < 5
    st_vieux = rng.choice(4, n_cmd, p=[.78, .07, .05, .10])
    st_recent = rng.choice(4, n_cmd, p=[.10, .30, .50, .10])
    statut = np.where(recent, st_recent, st_vieux)
    commandes = pd.DataFrame({
        "commande_id": _ids("CMD", np.arange(1, n_cmd + 1)),
        "client_id": clients["client_id"].to_numpy()[cl_idx],
        "date_commande": _dates(d_cmd),
        "statut": np.array(STATUTS_COMMANDE, dtype=object)[statut],
    })

    # --- lignes de commande (exactement `rows` lignes ; un produit au plus une fois par commande)
    n_lines = 1 + rng.multinomial(rows - n_cmd, np.full(n_cmd, 1.0 / n_cmd))
    cmd_of_line = np.repeat(np.arange(n_cmd), n_lines)
    prod_idx = rng.choice(n_prod, rows, p=p_prod)
    for essai in range(60):
        cle = cmd_of_line.astype(np.int64) * n_prod + prod_idx
        _, premiers = np.unique(cle, return_index=True)
        dup = np.ones(rows, dtype=bool)
        dup[premiers] = False
        if not dup.any():
            break
        prod_idx[dup] = rng.choice(n_prod, int(dup.sum()), p=p_prod if essai < 20 else None)
    quantite = rng.choice([1, 2, 3, 4, 5], rows, p=[.55, .25, .10, .06, .04]).astype(np.int64)
    facteur = np.where(rng.random(rows) < 0.30, rng.uniform(0.9, 1.1, rows), 1.0)
    prix_paye = np.rint(prix_cat[prod_idx] * facteur).astype(np.int64)
    montant = quantite * prix_paye
    lignes = pd.DataFrame({
        "ligne_commande_id": _ids("LIG", np.arange(1, rows + 1)),
        "commande_id": commandes["commande_id"].to_numpy()[cmd_of_line],
        "produit_id": produits["produit_id"].to_numpy()[prod_idx],
        "quantite": quantite, "prix_unitaire_xof": prix_paye, "montant_xof": montant,
    })

    # --- paiements (un par commande, ~2 % de commandes sans paiement : réalisme métier)
    montant_cmd = np.rint(np.bincount(cmd_of_line, weights=montant, minlength=n_cmd)).astype(np.int64)
    pay_cmd = np.flatnonzero(rng.random(n_cmd) >= 0.02)
    n_pay = len(pay_cmd)
    m_pay = montant_cmd[pay_cmd].copy()
    ecart = rng.random(n_pay) < 0.01  # frais ou remise : écart volontaire
    nouveau = np.rint(m_pay * rng.uniform(0.85, 1.05, n_pay)).astype(np.int64)
    nouveau = np.where(nouveau == m_pay, m_pay + 500, nouveau)
    m_pay = np.where(ecart, nouveau, m_pay)
    d_pay = np.minimum(d_cmd[pay_cmd] + rng.integers(0, 4, n_pay), run_day)
    paiements = pd.DataFrame({
        "paiement_id": _ids("PAI", np.arange(1, n_pay + 1)),
        "commande_id": commandes["commande_id"].to_numpy()[pay_cmd],
        "methode_paiement": np.array(METHODES, dtype=object)[rng.choice(4, n_pay, p=[.45, .35, .08, .12])],
        "statut_paiement": np.array(STATUTS_PAIEMENT, dtype=object)[rng.choice(3, n_pay, p=[.90, .06, .04])],
        "montant_xof": m_pay, "date_paiement": _dates(d_pay),
    })

    # --- avis (~10 % des commandes livrées)
    livrees = np.flatnonzero(statut == 0)
    n_avis = int(round(TAUX_AVIS * len(livrees)))
    choisies = np.sort(rng.choice(livrees, n_avis, replace=False)) if n_avis else np.array([], dtype=np.int64)
    debuts = np.cumsum(n_lines) - n_lines
    ligne_avis = debuts[choisies] + (rng.random(n_avis) * n_lines[choisies]).astype(np.int64)
    avis = pd.DataFrame({
        "avis_id": _ids("AVI", np.arange(1, n_avis + 1)),
        "client_id": commandes["client_id"].to_numpy()[choisies],
        "produit_id": produits["produit_id"].to_numpy()[prod_idx[ligne_avis]],
        "commande_id": commandes["commande_id"].to_numpy()[choisies],
        "note": rng.choice([1, 2, 3, 4, 5], n_avis, p=[.04, .06, .15, .30, .45]).astype(np.int64),
        "date_avis": _dates(np.minimum(d_cmd[choisies] + rng.integers(1, 31, n_avis), run_day)),
    })

    # --- navigation : entonnoir vue -> panier -> paiement (~15 % de sessions vont jusqu'au paiement)
    n_sess = max(1, int(round(2 * rows / 3.0)))
    n_vues = np.minimum(1 + rng.poisson(1.5, n_sess), 8)
    a_panier = rng.random(n_sess) < 0.35
    a_paiement = a_panier & (rng.random(n_sess) < 0.43)
    taille = n_vues + a_panier + a_paiement
    identifie = rng.random(n_sess) >= 0.30
    cli_sess = np.where(identifie, clients["client_id"].to_numpy()[rng.choice(n_cli, n_sess, p=p_act)], None)
    jour_sess = start_day + np.minimum((rng.beta(1.3, 1.0, n_sess) * (jours + 1)).astype(np.int64), jours)
    sec0 = rng.integers(6 * 3600, 23 * 3600, n_sess)
    n_ev = int(taille.sum())
    sess = np.repeat(np.arange(n_sess), taille)
    debut_ev = np.cumsum(taille) - taille
    pos = np.arange(n_ev) - debut_ev[sess]
    pas = rng.integers(10, 300, n_ev)
    pas[pos == 0] = 0
    cumul = np.cumsum(pas)
    ts = jour_sess[sess] * 86400 + sec0[sess] + (cumul - cumul[debut_ev[sess]])
    type_ev = np.where(pos < n_vues[sess], 0, np.where(pos == n_vues[sess], 1, 2))
    prod_ev = rng.choice(n_prod, n_ev, p=p_prod)
    derniere_vue = debut_ev[sess] + n_vues[sess] - 1
    suite = pos >= n_vues[sess]
    prod_ev[suite] = prod_ev[derniere_vue[suite]]
    ordre = np.lexsort((pos, sess, ts))
    sess, ts, type_ev, prod_ev = sess[ordre], ts[ordre], type_ev[ordre], prod_ev[ordre]
    navigation = pd.DataFrame({
        "evenement_id": _ids("NAV", np.arange(1, n_ev + 1)),
        "session_id": _ids("SES", sess + 1),
        "client_id": cli_sess[sess],
        "produit_id": produits["produit_id"].to_numpy()[prod_ev],
        "type_evenement": np.array(TYPES_EVENEMENT, dtype=object)[type_ev],
        "date_evenement": ts.astype("datetime64[s]").astype("datetime64[ns]"),
    })

    return {"clients": clients, "vendeurs": vendeurs, "produits": produits, "commandes": commandes,
            "lignes_commande": lignes, "paiements": paiements, "avis": avis, "navigation": navigation}


# --------------------------------------------------------------------------
# 2. Injection des défauts (après la vérité, jamais pendant)
# --------------------------------------------------------------------------
def _texte_montant(valeur: int, variante: int) -> str:
    if variante == 0:
        return f"{valeur:,}".replace(",", " ") + " FCFA"
    if variante == 1:
        return f"{valeur} F CFA"
    return f"{valeur:,}".replace(",", ".") + " XOF"


def _mojibake(nom: str) -> str:
    """UTF-8 lu comme Latin-1 : « Aïssatou » -> « AÃ¯ssatou »."""
    return nom.encode("utf-8").decode("latin-1")


def injecter_defauts(verite: dict[str, pd.DataFrame], run_date: str, taux: dict[str, float],
                     graine: int | None = None) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Renvoie (tables brutes, bilan). `verite` n'est pas modifiée."""
    run_date = chemins.valider_date(run_date)
    graine = chemins.graine() if graine is None else int(graine)
    rng = np.random.default_rng(_graine_base(graine, run_date) + [7])
    t = {nom: df.copy() for nom, df in verite.items()}
    bilan: list[dict] = []

    def noter(table, defaut, colonne, injectees, base):
        bilan.append({"table": table, "defaut": defaut, "colonne": colonne, "taux_demande": taux[defaut],
                      "lignes_injectees": int(injectees), "taux_observe": round(injectees / base, 4) if base else 0.0})

    def nb(defaut, base):
        return min(base, int(round(taux[defaut] * base)))

    clients, commandes, paiements = t["clients"], t["commandes"], t["paiements"]
    lignes = t["lignes_commande"]
    n_cli, n_lig = len(clients), len(lignes)

    # valeurs manquantes : clients
    if "valeurs_manquantes" in taux:
        n = nb("valeurs_manquantes", n_cli)
        for col in ("nom_client", "email", "ville"):
            idx = rng.choice(n_cli, n, replace=False)
            arr = clients[col].to_numpy(dtype=object, copy=True)
            arr[idx] = None
            clients[col] = arr
            if col == "ville":
                reg = clients["region"].to_numpy(dtype=object, copy=True)
                reg[idx] = None
                clients["region"] = reg
            noter("clients", "valeurs_manquantes", "ville+region" if col == "ville" else col, n, n_cli)

    # encodage_nom : seulement sur les noms qui contiennent un accent (sinon rien à abîmer)
    if "encodage_nom" in taux:
        noms = clients["nom_client"].to_numpy(dtype=object, copy=True)
        eligibles = np.flatnonzero([isinstance(x, str) and not x.isascii() for x in noms])
        n = min(nb("encodage_nom", n_cli), len(eligibles))
        for i in rng.choice(eligibles, n, replace=False) if n else []:
            noms[i] = _mojibake(noms[i])
        clients["nom_client"] = noms
        noter("clients", "encodage_nom", "nom_client", n, n_cli)

    # date_future : commandes (la cascade sera faite par le nettoyage)
    if "date_future" in taux:
        n = nb("date_future", len(commandes))
        idx = rng.choice(len(commandes), n, replace=False)
        col = commandes["date_commande"].to_numpy(copy=True)
        col[idx] = (np.datetime64(run_date, "D") + rng.integers(1, 31, n).astype("timedelta64[D]")).astype("datetime64[ns]")
        commandes["date_commande"] = col
        noter("commandes", "date_future", "date_commande", n, len(commandes))

    # défauts sur lignes_commande : lignes disjointes, puis doublons en dernier
    pool = rng.permutation(n_lig)
    curseur = 0

    def prendre(n):
        nonlocal curseur
        sel = pool[curseur:curseur + n]
        curseur += len(sel)
        return sel

    montant = lignes["montant_xof"].to_numpy(copy=True)
    if "valeurs_manquantes" in taux or "montant_texte" in taux:
        montant = montant.astype(object)
    quantite = lignes["quantite"].to_numpy(copy=True)
    prix = lignes["prix_unitaire_xof"].to_numpy(copy=True)

    if "valeurs_manquantes" in taux:
        idx = prendre(nb("valeurs_manquantes", n_lig))
        montant[idx] = None
        noter("lignes_commande", "valeurs_manquantes", "montant_xof", len(idx), n_lig)
    if "montant_texte" in taux:
        idx = prendre(nb("montant_texte", n_lig))
        variantes = rng.integers(0, 3, len(idx))
        for i, v in zip(idx, variantes):
            montant[i] = _texte_montant(int(montant[i]), int(v))
        noter("lignes_commande", "montant_texte", "montant_xof", len(idx), n_lig)
    if "outlier" in taux:
        idx = prendre(nb("outlier", n_lig))
        prix[idx] = PRIX_OUTLIER
        recalcule = (quantite[idx].astype(np.int64) * PRIX_OUTLIER).tolist()
        for i, m in zip(idx, recalcule):
            montant[i] = m
        noter("lignes_commande", "outlier", "prix_unitaire_xof", len(idx), n_lig)
    if "quantite_negative" in taux:
        idx = prendre(nb("quantite_negative", n_lig))
        quantite[idx] = -rng.integers(0, 4, len(idx))
        noter("lignes_commande", "quantite_negative", "quantite", len(idx), n_lig)
    lignes["montant_xof"], lignes["quantite"], lignes["prix_unitaire_xof"] = montant, quantite, prix

    if "doublon_ligne" in taux:  # copies de lignes restées propres : sans ambiguïté pour le nettoyage
        idx = prendre(nb("doublon_ligne", n_lig))
        t["lignes_commande"] = lignes = pd.concat([lignes, lignes.iloc[np.sort(idx)]], ignore_index=True)
        noter("lignes_commande", "doublon_ligne", "(ligne entière)", len(idx), n_lig)

    # paiement_orphelin : nouveaux paiements pointant vers une commande inexistante
    if "paiement_orphelin" in taux:
        n_pay, n_cmd = len(paiements), len(commandes)
        n = nb("paiement_orphelin", n_pay)
        idx = np.sort(rng.choice(n_pay, n, replace=False))
        orphelins = paiements.iloc[idx].copy()
        orphelins["paiement_id"] = _ids("PAI", n_pay + 1 + np.arange(n))
        orphelins["commande_id"] = _ids("CMD", n_cmd + 1_000_000 + np.arange(n))
        t["paiements"] = pd.concat([paiements, orphelins], ignore_index=True)
        noter("paiements", "paiement_orphelin", "commande_id", n, n_pay)

    bilan.sort(key=lambda b: DEFAUTS_DONNEES.index(b["defaut"]))
    colonnes = ["table", "defaut", "colonne", "taux_demande", "lignes_injectees", "taux_observe"]
    return t, pd.DataFrame(bilan, columns=colonnes)


# --------------------------------------------------------------------------
# 3. Écriture de data/raw/date=.../ (atomique : tout ou rien)
# --------------------------------------------------------------------------
def _ecrire_csv(df: pd.DataFrame, chemin: Path, table: str, encodage: str = "utf-8") -> None:
    fmt = "%Y-%m-%d %H:%M:%S" if table == "navigation" else "%Y-%m-%d"
    df.to_csv(chemin, index=False, encoding=encodage, lineterminator="\n", date_format=fmt)


def _manquantes_obligatoires(df: pd.DataFrame, table: str) -> int:
    return int(df.drop(columns=FACULTATIFS.get(table, [])).isna().sum().sum())


def _lignes_journal(tables: dict[str, pd.DataFrame], run_date: str, rng: np.random.Generator) -> list[str]:
    """Journal d'ingestion simulé ; tous les nombres viennent de la vraie génération."""
    msgs: list[tuple[str, str]] = [("INFO", f"démarrage de l'ingestion de la partition date={run_date}")]
    for nom in chemins.TABLES:
        msgs.append(("INFO", f"{nom}: {len(tables[nom])} lignes chargées"))
    msgs.append(("INFO", f"{sum(len(df) for df in tables.values())} lignes chargées au total"))
    manq = {n: _manquantes_obligatoires(tables[n], n) for n in chemins.TABLES}
    msgs.append(("WARN", f"{sum(manq.values())} valeurs manquantes détectées"))
    msgs += [("WARN", f"{n}: {k} valeurs manquantes détectées") for n, k in manq.items() if k]
    lg = tables["lignes_commande"]
    n_doublons = int(lg["ligne_commande_id"].duplicated().sum())
    n_texte = int(sum(isinstance(x, str) for x in lg["montant_xof"]))
    n_future = int((tables["commandes"]["date_commande"] > pd.Timestamp(run_date)).sum())
    n_orph = int((~tables["paiements"]["commande_id"].isin(tables["commandes"]["commande_id"])).sum())
    if n_doublons:
        msgs.append(("WARN", f"lignes_commande: {n_doublons} identifiants de ligne répétés"))
    if n_texte:
        msgs.append(("WARN", f"lignes_commande: {n_texte} montants non numériques"))
    if n_future:
        msgs.append(("WARN", f"commandes: {n_future} dates postérieures à la date d'exécution"))
    if n_orph:
        msgs.append(("WARN", f"paiements: {n_orph} paiements sans commande correspondante"))
    erreurs = ["échec de connexion à l'API Wave", "échec de connexion à l'API Orange Money",
               "délai dépassé lors de la lecture du flux navigation", "réponse HTTP 503 du service de géolocalisation"]
    choisies = rng.choice(len(erreurs), int(rng.integers(2, 5)), replace=False)
    for k in choisies:
        msgs.insert(int(rng.integers(1, len(msgs) + 1)), ("ERROR", erreurs[k]))
    msgs.append(("INFO", f"ingestion terminée avec {len(choisies)} erreurs"))
    heure = datetime.fromisoformat(f"{run_date} 10:23:45")
    lignes = []
    for niveau, texte in msgs:
        lignes.append(f"{heure:%Y-%m-%d %H:%M:%S} {niveau} ingestion: {texte}")
        heure += timedelta(seconds=int(rng.integers(1, 4)))
    return lignes


def ecrire_partition_raw(tables: dict[str, pd.DataFrame], bilan: pd.DataFrame, run_date: str,
                         fichiers: tuple[str, ...] = (), ecraser: bool = False,
                         graine: int | None = None) -> Path:
    run_date = chemins.valider_date(run_date)
    graine = chemins.graine() if graine is None else int(graine)
    destination = chemins.partition_raw(run_date)
    if destination.exists() and not ecraser:
        raise FileExistsError(f"La partition brute existe déjà : {destination}. Relance avec --ecraser pour la remplacer.")
    tmp = destination.with_name(destination.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        bilan = bilan.copy()
        sortie = dict(tables)
        encodages = {}
        if "encodage_latin1" in fichiers:
            encodages["clients"] = "latin-1"
            bilan.loc[len(bilan)] = ["clients", "encodage_latin1", "(fichier)", np.nan, len(tables["clients"]), np.nan]
        if "colonne_manquante" in fichiers:
            sortie["lignes_commande"] = tables["lignes_commande"].drop(columns=["quantite"])
            bilan.loc[len(bilan)] = ["lignes_commande", "colonne_manquante", "quantite", np.nan, len(tables["lignes_commande"]), np.nan]
        for nom in chemins.TABLES:
            _ecrire_csv(sortie[nom], tmp / f"{nom}.csv", nom, encodages.get(nom, "utf-8"))
        bilan.to_csv(tmp / "bilan_generation.csv", index=False, encoding="utf-8", lineterminator="\n")
        rng_log = np.random.default_rng(_graine_base(graine, run_date) + [9])
        (tmp / "senmarket.log").write_text("\n".join(_lignes_journal(tables, run_date, rng_log)) + "\n", encoding="utf-8")
        if destination.exists():
            shutil.rmtree(destination)
        os.replace(tmp, destination)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return destination


def generer_partition(run_date: str, rows: int = 10_000, jours: int = 365, defauts=(), taux=None,
                      ecraser: bool = False, graine: int | None = None) -> Path:
    """Génère la vérité, injecte les défauts demandés, écrit data/raw/date=run_date/."""
    run_date = chemins.valider_date(run_date)
    actifs, fichiers = resoudre_defauts(defauts, taux)  # échoue tôt, avant tout calcul
    debut = time.perf_counter()
    verite = generer_verite(run_date, rows=rows, jours=jours, graine=graine)
    brut, bilan = injecter_defauts(verite, run_date, actifs, graine=graine)
    destination = ecrire_partition_raw(brut, bilan, run_date, fichiers, ecraser=ecraser, graine=graine)
    log.info("partition brute écrite : %s (%d lignes de commande, défauts : %s) en %.1f s",
             destination, rows, ", ".join(list(actifs) + list(fichiers)) or "aucun", time.perf_counter() - debut)
    return destination
