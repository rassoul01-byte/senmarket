"""Nettoyage des 8 tables brutes (chapitre 4).

Principe : on ne supprime rien en silence. Chaque ligne est soit
- acceptée (éventuellement corrigée : conversion, réparation, recalcul, étiquette « Inconnue »),
- rejetée et mise en quarantaine avec son motif (colonne `raison_rejet`, motifs séparés par « ; »).

Les fonctions clean_*, valider_cles et mettre_en_quarantaine sont pures : elles ne lisent
ni n'écrivent aucun fichier. Seuls lire_partition_raw() et ecrire_sorties() touchent au disque,
et l'écriture est atomique (tout ou rien).
"""
from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from senmarket import chemins, export

log = logging.getLogger(__name__)

PRIX_MAX_XOF = 1_000_000
ENUMS = {
    "statut_commande": ["livree", "expediee", "en_cours", "annulee"],
    "methode_paiement": ["wave", "orange_money", "carte", "especes"],
    "statut_paiement": ["reussi", "echoue", "en_attente"],
    "type_evenement": ["vue_produit", "ajout_panier", "debut_paiement"],
    "actif": ["True", "False"],
}
COLONNES = {
    "clients": ["client_id", "nom_client", "email", "telephone", "ville", "region", "date_inscription"],
    "vendeurs": ["vendeur_id", "nom_vendeur", "ville", "region"],
    "produits": ["produit_id", "nom_produit", "categorie", "vendeur_id", "prix_catalogue_xof", "actif"],
    "commandes": ["commande_id", "client_id", "date_commande", "statut"],
    "lignes_commande": ["ligne_commande_id", "commande_id", "produit_id", "quantite", "prix_unitaire_xof", "montant_xof"],
    "paiements": ["paiement_id", "commande_id", "methode_paiement", "statut_paiement", "montant_xof", "date_paiement"],
    "avis": ["avis_id", "client_id", "produit_id", "commande_id", "note", "date_avis"],
    "navigation": ["evenement_id", "session_id", "client_id", "produit_id", "type_evenement", "date_evenement"],
}
PK = {"clients": "client_id", "vendeurs": "vendeur_id", "produits": "produit_id", "commandes": "commande_id",
      "lignes_commande": "ligne_commande_id", "paiements": "paiement_id", "avis": "avis_id",
      "navigation": "evenement_id"}
FK = [  # (table, colonne, table parente, facultative)
    ("produits", "vendeur_id", "vendeurs", False), ("commandes", "client_id", "clients", False),
    ("lignes_commande", "commande_id", "commandes", False), ("lignes_commande", "produit_id", "produits", False),
    ("paiements", "commande_id", "commandes", False), ("avis", "client_id", "clients", False),
    ("avis", "produit_id", "produits", False), ("avis", "commande_id", "commandes", False),
    ("navigation", "client_id", "clients", True), ("navigation", "produit_id", "produits", True),
]
DATES = {"clients": ["date_inscription"], "commandes": ["date_commande"], "paiements": ["date_paiement"],
         "avis": ["date_avis"], "navigation": ["date_evenement"]}
TYPES = {
    "produits": {"prix_catalogue_xof": "int64", "actif": "bool"},
    "lignes_commande": {"quantite": "int64", "prix_unitaire_xof": "int64", "montant_xof": "int64"},
    "paiements": {"montant_xof": "int64"}, "avis": {"note": "int64"},
}


class FichierInvalide(Exception):
    """Fichier d'entrée inutilisable (absent, mal encodé, colonne obligatoire manquante)."""


class InvariantViolee(Exception):
    """Un invariant de qualité n'est pas respecté : rien n'est écrit."""


@dataclass
class Resultat:
    acceptees: dict[str, pd.DataFrame]
    rejetees: dict[str, pd.DataFrame]
    bilan: pd.DataFrame
    motifs: pd.DataFrame
    corrections: pd.DataFrame


# --------------------------------------------------------------------------
# Fonctions pures, une responsabilité chacune
# --------------------------------------------------------------------------
_UNITE = r"(?i)\s*(?:f\s*cfa|fcfa|xof)\s*$"


def _bool(serie: pd.Series) -> np.ndarray:
    return serie.fillna(False).astype(bool).to_numpy()


def clean_montant(serie: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Texte -> entier XOF. « 45 000 FCFA », « 45000 F CFA », « 45.000 XOF », « 45000 » -> 45000.

    Renvoie (valeurs Int64, masque `illisible`). Une cellule vide donne NA sans être « illisible ».
    """
    s = serie.astype("string").str.strip()
    manquant = _bool(s.isna() | (s == ""))
    s = s.str.replace(_UNITE, "", regex=True).str.replace(r"[\s\u00a0\u202f]", "", regex=True)
    milliers = _bool(s.str.fullmatch(r"-?\d{1,3}(\.\d{3})+"))
    s = s.where(~milliers, s.str.replace(".", "", regex=False))
    lisible = _bool(s.str.fullmatch(r"-?\d+")) & ~manquant
    valeurs = pd.to_numeric(s.where(lisible), errors="coerce").astype("Int64")
    return valeurs, pd.Series(~lisible & ~manquant, index=serie.index)


def clean_dates(serie: pd.Series, run_date: str, fmt: str = "%Y-%m-%d") -> tuple[pd.Series, pd.Series, pd.Series]:
    """Renvoie (dates datetime64[ns], masque `invalide` (illisible ou vide), masque `future` (> run_date))."""
    d = pd.to_datetime(serie.astype("string").str.strip(), format=fmt, errors="coerce").astype("datetime64[ns]")
    invalide = d.isna()
    future = (d.dt.normalize() > pd.Timestamp(run_date)) & d.notna()
    return d, invalide, future


def clean_doublons(df: pd.DataFrame, cle: str) -> tuple[pd.Series, pd.Series]:
    """Renvoie (`doublon_exact`, `conflit_de_cle`).

    - copie identique d'une ligne déjà vue : la première est gardée, les copies sont marquées ;
    - même clé mais contenus différents : aucune règle ne permet de choisir, toutes sont marquées.
    """
    presente = df[cle].notna()
    exact = df.duplicated(keep="first") & presente
    conflit = pd.Series(False, index=df.index)
    reste = df[~exact & presente]
    conflit.loc[reste.index[reste.duplicated(cle, keep=False)]] = True
    return exact, conflit


def clean_encodage(serie: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Répare l'UTF-8 lu comme Latin-1 (« AÃ¯ssatou » -> « Aïssatou »). Renvoie (texte, masque `répare`)."""
    s = serie.astype("string")
    suspect = _bool(s.str.contains("[ÃÂ]", regex=True))
    def reparer(x):
        try:
            return x.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return x
    resultat = s.copy()
    resultat[suspect] = s[suspect].map(reparer)
    return resultat, pd.Series(_bool(resultat != s), index=serie.index)


def valider_cles(serie: pd.Series, parents_acceptes: pd.Series) -> pd.Series:
    """Masque des clés étrangères invalides : valeur présente mais absente des parents ACCEPTÉS."""
    return serie.notna() & ~serie.isin(parents_acceptes)


def mettre_en_quarantaine(brut: pd.DataFrame, accepte: pd.DataFrame, raisons: np.ndarray) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sépare accepté / rejeté. Le rejeté garde les valeurs brutes + colonne `raison_rejet`."""
    ok = raisons == ""
    rejetees = brut[~ok].copy()
    rejetees["raison_rejet"] = raisons[~ok]
    return accepte[ok].copy(), rejetees


class _Motifs:
    """Accumule les motifs de rejet par ligne (plusieurs motifs séparés par « ; »)."""

    def __init__(self, n: int):
        self.v = np.full(n, "", dtype=object)

    def ajouter(self, masque, motif: str) -> None:
        sel = np.flatnonzero(masque.to_numpy(bool) if hasattr(masque, "to_numpy") else masque)
        if len(sel):
            courant = self.v[sel]
            self.v[sel] = np.where(courant == "", motif, courant + ";" + motif)


# --------------------------------------------------------------------------
# Lecture (échec propre et message clair)
# --------------------------------------------------------------------------
def lire_table(chemin: Path, table: str) -> pd.DataFrame:
    if not chemin.exists():
        raise FichierInvalide(f"{chemin.name} : fichier absent de {chemin.parent}")
    try:
        df = pd.read_csv(chemin, dtype=str, keep_default_na=False, na_values=[""], encoding="utf-8")
    except UnicodeDecodeError as e:
        raise FichierInvalide(f"{chemin.name} : encodage invalide, UTF-8 attendu (fichier probablement enregistré en "
                              f"Latin-1 ; vérifie avec `file -i {chemin.name}`)") from e
    except pd.errors.EmptyDataError as e:
        raise FichierInvalide(f"{chemin.name} : fichier vide") from e
    manquantes = [c for c in COLONNES[table] if c not in df.columns]
    if manquantes:
        raise FichierInvalide(f"{chemin.name} : colonne obligatoire absente : {', '.join(manquantes)} "
                              f"(colonnes trouvées : {', '.join(df.columns)})")
    return df[COLONNES[table]]


def lire_partition_raw(run_date: str) -> dict[str, pd.DataFrame]:
    dossier = chemins.partition_raw(run_date)
    tables, erreurs = {}, []
    for nom in chemins.TABLES:
        try:
            tables[nom] = lire_table(dossier / f"{nom}.csv", nom)
        except FichierInvalide as e:
            erreurs.append(str(e))
    if erreurs:
        raise FichierInvalide("; ".join(erreurs))
    return tables


# --------------------------------------------------------------------------
# Nettoyage table par table (tout en mémoire)
# --------------------------------------------------------------------------
def _cles(raw, table, m):
    pk = PK[table]
    m.ajouter(raw[pk].isna(), f"cle_primaire_absente:{pk}")
    exact, conflit = clean_doublons(raw, pk)
    m.ajouter(exact, "doublon_exact")
    m.ajouter(conflit, f"cle_primaire_conflit:{pk}")


def _requis(raw, colonnes, m):
    for c in colonnes:
        m.ajouter(raw[c].isna(), f"champ_obligatoire_absent:{c}")


def _enum(serie, valeurs, colonne, m):
    m.ajouter(serie.notna() & ~serie.isin(valeurs), f"valeur_invalide:{colonne}")


def _fks(raw, table, m, parents):
    for t, col, parent, facultative in FK:
        if t != table:
            continue
        if not facultative:
            m.ajouter(raw[col].isna(), f"champ_obligatoire_absent:{col}")
        m.ajouter(valider_cles(raw[col], parents[parent]), f"cle_etrangere_invalide:{col}")


def _dates(raw, table, m, run_date, out):
    fmt = "%Y-%m-%d %H:%M:%S" if table == "navigation" else "%Y-%m-%d"
    for col in DATES.get(table, []):
        d, invalide, future = clean_dates(raw[col], run_date, fmt)
        m.ajouter(invalide, f"date_invalide:{col}")
        m.ajouter(future, f"date_future:{col}")
        out[col] = d


def _prix_catalogue(serie, m, col, outlier, invalide):
    p, illisible = clean_montant(serie)
    m.ajouter(illisible.to_numpy() | _bool(p.isna() | (p <= 0)), invalide)
    m.ajouter(_bool(p > PRIX_MAX_XOF), outlier)
    return p


def nettoyer(brut: dict[str, pd.DataFrame], run_date: str) -> Resultat:
    """Nettoie les 8 tables dans l'ordre des dépendances. Aucune lecture ni écriture de fichier."""
    run_date = chemins.valider_date(run_date)
    parents: dict[str, pd.Series] = {}
    acceptees, rejetees, bilan, corr = {}, {}, [], []
    tous_motifs = []

    def noter(table, nom, n):
        corr.append({"table": table, "correction": nom, "lignes": int(n)})

    for table in chemins.TABLES:
        raw = brut[table]
        m = _Motifs(len(raw))
        out = raw.copy()
        _cles(raw, table, m)

        if table == "clients":
            nom, repare = clean_encodage(raw["nom_client"])
            noter(table, "encodage_repare", repare.sum())
            absent = nom.isna()
            noter(table, "nom_inconnu", absent.sum())
            out["nom_client"] = nom.fillna("Inconnu")
            ville_ko, region_ko = raw["ville"].isna(), raw["region"].isna() | raw["ville"].isna()
            noter(table, "ville_inconnue", ville_ko.sum())
            noter(table, "region_inconnue", region_ko.sum())
            noter(table, "email_laisse_vide", raw["email"].isna().sum())
            out["ville"] = raw["ville"].where(~ville_ko, "Inconnue")
            out["region"] = raw["region"].where(~region_ko, "Inconnue")
            _dates(raw, table, m, run_date, out)
        elif table == "vendeurs":
            _requis(raw, ["nom_vendeur", "ville", "region"], m)
        elif table == "produits":
            _requis(raw, ["nom_produit", "categorie"], m)
            out["prix_catalogue_xof"] = _prix_catalogue(raw["prix_catalogue_xof"], m, "prix_catalogue",
                                                        "prix_catalogue_outlier", "prix_catalogue_non_positif_ou_invalide")
            _enum(raw["actif"], ENUMS["actif"], "actif", m)
            m.ajouter(raw["actif"].isna(), "champ_obligatoire_absent:actif")
            out["actif"] = raw["actif"].eq("True")
            _fks(raw, table, m, parents)
        elif table == "commandes":
            _enum(raw["statut"], ENUMS["statut_commande"], "statut", m)
            m.ajouter(raw["statut"].isna(), "champ_obligatoire_absent:statut")
            _dates(raw, table, m, run_date, out)
            _fks(raw, table, m, parents)
        elif table == "lignes_commande":
            q, _ = clean_montant(raw["quantite"])
            p, _ = clean_montant(raw["prix_unitaire_xof"])
            mt, mt_illisible = clean_montant(raw["montant_xof"])
            q_ok, p_ok = _bool(q > 0), _bool(p > 0)
            m.ajouter(~q_ok, "quantite_invalide")
            m.ajouter(~p_ok, "prix_unitaire_invalide")
            m.ajouter(_bool(p > PRIX_MAX_XOF), "prix_unitaire_outlier")
            m.ajouter(mt_illisible, "montant_non_numerique")
            texte_converti = _bool(mt.notna() & ~raw["montant_xof"].astype("string").str.fullmatch(r"-?\d+").fillna(False).astype(bool))
            noter(table, "montant_texte_converti", texte_converti.sum())
            valide = q_ok & p_ok
            calc = (q * p)
            recalcul = valide & _bool(mt.isna()) & ~mt_illisible.to_numpy()
            noter(table, "montant_recalcule", recalcul.sum())
            mt = mt.where(~recalcul, calc)
            m.ajouter(valide & _bool(mt.notna() & (mt != calc)), "montant_incoherent")
            out["quantite"], out["prix_unitaire_xof"], out["montant_xof"] = q, p, mt
            _fks(raw, table, m, parents)
        elif table == "paiements":
            _enum(raw["methode_paiement"], ENUMS["methode_paiement"], "methode_paiement", m)
            _enum(raw["statut_paiement"], ENUMS["statut_paiement"], "statut_paiement", m)
            _requis(raw, ["methode_paiement", "statut_paiement", "montant_xof"], m)
            mt, ill = clean_montant(raw["montant_xof"])
            m.ajouter(ill.to_numpy() | _bool(mt < 0), "montant_paiement_invalide")
            out["montant_xof"] = mt
            _dates(raw, table, m, run_date, out)
            _fks(raw, table, m, parents)
        elif table == "avis":
            note, _ = clean_montant(raw["note"])
            m.ajouter(~_bool(note.between(1, 5)), "note_hors_intervalle")
            out["note"] = note
            _dates(raw, table, m, run_date, out)
            _fks(raw, table, m, parents)
            # Cohérence avec la commande : un avis ne porte que sur un produit de SA commande, rédigé par SON client.
            # Si la ligne du produit a été rejetée (quantité, prix...), l'avis perd son objet : quarantaine.
            fk_ok = (raw["commande_id"].isin(parents["commandes"]) & raw["produit_id"].isin(parents["produits"])).to_numpy()
            paires = pd.MultiIndex.from_frame(acceptees["lignes_commande"][["commande_id", "produit_id"]])
            dans_commande = pd.MultiIndex.from_frame(raw[["commande_id", "produit_id"]]).isin(paires)
            m.ajouter(fk_ok & ~dans_commande, "avis_produit_hors_commande")
            client_commande = raw["commande_id"].map(acceptees["commandes"].set_index("commande_id")["client_id"])
            m.ajouter(fk_ok & raw["client_id"].notna().to_numpy() & (client_commande != raw["client_id"]).to_numpy(),
                      "avis_client_different_de_la_commande")
        elif table == "navigation":
            _requis(raw, ["session_id", "type_evenement"], m)
            _enum(raw["type_evenement"], ENUMS["type_evenement"], "type_evenement", m)
            _dates(raw, table, m, run_date, out)
            _fks(raw, table, m, parents)

        acc, rej = mettre_en_quarantaine(raw, out, m.v)
        for col, dtype in TYPES.get(table, {}).items():
            acc[col] = acc[col].astype(dtype)
        acceptees[table], rejetees[table] = acc.reset_index(drop=True), rej.reset_index(drop=True)
        parents[table] = acceptees[table][PK[table]]
        bilan.append({"table": table, "brut": len(raw), "accepte": len(acc), "rejete": len(rej)})
        tous_motifs.append(rej.assign(table=table)[["table", "raison_rejet"]])
        log.info("%s : %d bruts, %d acceptés, %d rejetés", table, len(raw), len(acc), len(rej))

    rej_all = pd.concat(tous_motifs, ignore_index=True)
    if len(rej_all):
        motifs = (rej_all.assign(motif=rej_all["raison_rejet"].str.split(";")).explode("motif")
                  .groupby(["table", "motif"]).size().reset_index(name="lignes").sort_values(["table", "motif"]))
    else:
        motifs = pd.DataFrame(columns=["table", "motif", "lignes"])
    return Resultat(acceptees, rejetees, pd.DataFrame(bilan), motifs.reset_index(drop=True), pd.DataFrame(corr))


# --------------------------------------------------------------------------
# Invariants (vérifiés AVANT d'écrire quoi que ce soit)
# --------------------------------------------------------------------------
def verifier_invariants(res: Resultat, run_date: str) -> None:
    erreurs = []
    for _, l in res.bilan.iterrows():
        if l["brut"] != l["accepte"] + l["rejete"]:
            erreurs.append(f"{l['table']} : brut ({l['brut']}) != accepté ({l['accepte']}) + rejeté ({l['rejete']})")
    for table, df in res.acceptees.items():
        if df[PK[table]].isna().any() or not df[PK[table]].is_unique:
            erreurs.append(f"{table} : clé primaire {PK[table]} absente ou dupliquée dans processed")
        for col in DATES.get(table, []):
            if str(df[col].dtype) != "datetime64[ns]":
                erreurs.append(f"{table}.{col} : type {df[col].dtype}, datetime64[ns] attendu")
            elif (df[col].dt.normalize() > pd.Timestamp(run_date)).any():
                erreurs.append(f"{table}.{col} : date future dans processed")
        for col, dtype in TYPES.get(table, {}).items():
            if str(df[col].dtype) != dtype:
                erreurs.append(f"{table}.{col} : type {df[col].dtype}, {dtype} attendu")
    for table, col, parent, _ in FK:
        valeurs = res.acceptees[table][col].dropna()
        orphelins = int((~valeurs.isin(res.acceptees[parent][PK[parent]])).sum())
        if orphelins:
            erreurs.append(f"{table}.{col} : {orphelins} clés étrangères orphelines vers {parent}")
    if erreurs:
        raise InvariantViolee("; ".join(erreurs))


# --------------------------------------------------------------------------
# Écriture atomique de processed/ et rejected/
# --------------------------------------------------------------------------
def _csv(df: pd.DataFrame, chemin: Path, table: str) -> None:
    fmt = "%Y-%m-%d %H:%M:%S" if table == "navigation" else "%Y-%m-%d"
    df.to_csv(chemin, index=False, encoding="utf-8", lineterminator="\n", date_format=fmt)


def _remplacer(tmp: Path, destination: Path) -> None:
    if destination.exists():
        shutil.rmtree(destination)
    tmp.rename(destination)


def ecrire_sorties(res: Resultat, run_date: str) -> tuple[Path, Path]:
    run_date = chemins.valider_date(run_date)
    proc, rej = chemins.partition_processed(run_date), chemins.partition_rejected(run_date)
    tmp_p, tmp_r = (d.with_name(d.name + ".tmp") for d in (proc, rej))
    for tmp in (tmp_p, tmp_r):
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
    try:
        (tmp_p / "json").mkdir()
        for table in chemins.TABLES:
            df = res.acceptees[table]
            _csv(df, tmp_p / f"{table}.csv", table)
            df.to_parquet(tmp_p / f"{table}.parquet", index=False)
            export.exporter_jsonl(df, tmp_p / "json" / f"{table}.jsonl", table)
            _csv(res.rejetees[table], tmp_r / f"{table}_rejetes.csv", table)
        res.bilan.to_csv(tmp_r / "bilan_nettoyage.csv", index=False, lineterminator="\n")
        res.motifs.to_csv(tmp_r / "motifs_rejet.csv", index=False, lineterminator="\n")
        res.corrections.to_csv(tmp_r / "corrections.csv", index=False, lineterminator="\n")
        _remplacer(tmp_p, proc)
        _remplacer(tmp_r, rej)
    except BaseException:
        shutil.rmtree(tmp_p, ignore_errors=True)
        shutil.rmtree(tmp_r, ignore_errors=True)
        raise
    return proc, rej


def nettoyer_partition(run_date: str) -> Resultat:
    """Lit data/raw, nettoie, vérifie les invariants, puis seulement écrit processed/ et rejected/."""
    run_date = chemins.valider_date(run_date)
    res = nettoyer(lire_partition_raw(run_date), run_date)
    verifier_invariants(res, run_date)
    ecrire_sorties(res, run_date)
    return res
