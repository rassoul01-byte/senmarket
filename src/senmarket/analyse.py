"""Analyse métier (chapitre 5) : cinq questions, définitions écrites, invariants vérifiables.

Définitions retenues :
- Chiffre d'affaires (CA) = somme de `montant_xof` des lignes de commande ACCEPTÉES, quel que soit le
  statut de la commande ou du paiement.
- Panier moyen = moyenne, par commande, de la somme des lignes de cette commande.
- Taux de conversion = part des sessions de navigation contenant au moins un événement `debut_paiement`.
- Ville « Inconnue » : n'est pas une ville, elle est affichée à part.

Toutes les fonctions prennent et renvoient des DataFrames : aucune ne lit ni n'écrit de fichier,
sauf `charger_tables`.
"""
from __future__ import annotations

import pandas as pd

from senmarket import chemins

INCONNUE = "Inconnue"


class AnalyseError(Exception):
    """Entrée inutilisable pour l'analyse (partition absente, colonne manquante)."""


def charger_tables(run_date: str) -> dict[str, pd.DataFrame]:
    """Lit les 8 tables nettoyées (Parquet) de data/processed/date=run_date/."""
    dossier = chemins.partition_processed(run_date)
    if not dossier.exists():
        raise AnalyseError(f"partition nettoyée absente : {dossier}. Lance run_pipeline.py --run-date {run_date}.")
    return {t: pd.read_parquet(dossier / f"{t}.parquet") for t in chemins.TABLES}


def _exiger(df: pd.DataFrame, colonnes: list[str], nom: str) -> None:
    manquantes = [c for c in colonnes if c not in df.columns]
    if manquantes:
        raise AnalyseError(f"{nom} : colonnes absentes : {', '.join(manquantes)}")


# ------------------------------------------------------------------ 1. CA par ville / région
def ca_total(lignes: pd.DataFrame) -> int:
    _exiger(lignes, ["montant_xof"], "lignes_commande")
    return int(lignes["montant_xof"].sum())


def lignes_avec_client(t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """lignes → commandes → clients, avec contrôle : aucune ligne perdue ni dupliquée par les jointures."""
    lg, cmd, cl = t["lignes_commande"], t["commandes"], t["clients"]
    _exiger(cmd, ["commande_id", "client_id"], "commandes")
    _exiger(cl, ["client_id", "ville", "region"], "clients")
    j = lg.merge(cmd[["commande_id", "client_id", "date_commande", "statut"]], on="commande_id", how="left", validate="m:1")
    j = j.merge(cl[["client_id", "ville", "region"]], on="client_id", how="left", validate="m:1")
    if len(j) != len(lg):
        raise AnalyseError(f"la jointure a changé le nombre de lignes : {len(lg)} avant, {len(j)} après")
    if j["ville"].isna().any():
        raise AnalyseError("des lignes n'ont pas de client : clés étrangères orphelines dans processed")
    return j


def ca_par_ville(t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """CA par ville (« Inconnue » incluse, signalée par `inconnue`). Somme des villes = CA total."""
    j = lignes_avec_client(t)
    r = (j.groupby("ville", as_index=False).agg(ca_xof=("montant_xof", "sum"), lignes=("ligne_commande_id", "count"),
                                                commandes=("commande_id", "nunique")))
    r["inconnue"] = r["ville"].eq(INCONNUE)
    r["part"] = r["ca_xof"] / r["ca_xof"].sum()
    return r.sort_values(["inconnue", "ca_xof", "ville"], ascending=[True, False, True]).reset_index(drop=True)


def ca_par_region(t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    j = lignes_avec_client(t)
    r = j.groupby("region", as_index=False).agg(ca_xof=("montant_xof", "sum"), commandes=("commande_id", "nunique"))
    r["inconnue"] = r["region"].eq(INCONNUE)
    r["part"] = r["ca_xof"] / r["ca_xof"].sum()
    return r.sort_values(["inconnue", "ca_xof", "region"], ascending=[True, False, True]).reset_index(drop=True)


# ------------------------------------------------------------------ 2. Top produits
def classement_produits(t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Une ligne par produit vendu : quantité vendue, CA, et les deux rangs."""
    lg, pr = t["lignes_commande"], t["produits"]
    _exiger(pr, ["produit_id", "nom_produit", "categorie"], "produits")
    r = lg.groupby("produit_id", as_index=False).agg(quantite=("quantite", "sum"), ca_xof=("montant_xof", "sum"))
    r = r.merge(pr[["produit_id", "nom_produit", "categorie"]], on="produit_id", how="left", validate="1:1")
    r["rang_quantite"] = r["quantite"].rank(method="first", ascending=False).astype(int)  # égalités : ordre stable
    r["rang_ca"] = r["ca_xof"].rank(method="first", ascending=False).astype(int)
    return r.sort_values("rang_quantite").reset_index(drop=True)


def top_produits(t: dict[str, pd.DataFrame], n: int = 10, par: str = "quantite") -> pd.DataFrame:
    if par not in ("quantite", "ca_xof"):
        raise ValueError("par doit valoir 'quantite' ou 'ca_xof'")
    return classement_produits(t).sort_values(["quantite" if par == "quantite" else "ca_xof", "produit_id"],
                                              ascending=[False, True]).head(n).reset_index(drop=True)


# ------------------------------------------------------------------ 3. Panier moyen
def paniers(lignes: pd.DataFrame) -> pd.Series:
    """Valeur de chaque commande = somme de ses lignes (index : commande_id)."""
    return lignes.groupby("commande_id")["montant_xof"].sum()


def panier_moyen(lignes: pd.DataFrame) -> dict[str, float]:
    p = paniers(lignes)
    return {"panier_moyen_par_commande": float(p.mean()), "mediane_panier": float(p.median()),
            "moyenne_par_ligne": float(lignes["montant_xof"].mean()), "commandes": int(len(p)),
            "lignes": int(len(lignes)), "lignes_par_commande": float(len(lignes) / len(p))}


# ------------------------------------------------------------------ 4. Conversion
def conversion_sessions(nav: pd.DataFrame) -> dict[str, float]:
    """Entonnoir par SESSION (chaque session est comptée une seule fois par étape)."""
    _exiger(nav, ["session_id", "type_evenement"], "navigation")
    sessions = nav["session_id"].nunique()
    par_type = nav.groupby("type_evenement")["session_id"].nunique()
    vue, panier, paiement = (int(par_type.get(k, 0)) for k in ("vue_produit", "ajout_panier", "debut_paiement"))
    return {"sessions": int(sessions), "sessions_vue": vue, "sessions_panier": panier, "sessions_paiement": paiement,
            "taux_conversion": paiement / sessions if sessions else 0.0,
            "vue_vers_panier": panier / vue if vue else 0.0, "panier_vers_paiement": paiement / panier if panier else 0.0}


# ------------------------------------------------------------------ 5. Cohortes
def cohortes(commandes: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Cohortes par mois de première commande. Renvoie (effectifs, rétention en %).

    Index : mois de cohorte (Period M) ; colonnes : décalage en mois (0, 1, 2...). Une cellule est vide
    (NaN) quand le mois correspondant est postérieur à la dernière commande observée : on ne mesure pas ce qui
    n'a pas pu arriver. Le mois 0 vaut 100 % par construction.
    """
    _exiger(commandes, ["client_id", "date_commande"], "commandes")
    c = commandes[["client_id", "date_commande"]].copy()
    c["mois"] = c["date_commande"].dt.to_period("M")
    premiere = c.groupby("client_id")["mois"].min().rename("cohorte")
    c = c.join(premiere, on="client_id")
    c["decalage"] = (c["mois"] - c["cohorte"]).apply(lambda x: x.n)
    actifs = c.drop_duplicates(["client_id", "decalage"]).groupby(["cohorte", "decalage"])["client_id"].nunique().unstack(fill_value=0)
    taille = actifs[0] if 0 in actifs.columns else pd.Series(dtype=int)
    dernier = c["mois"].max()
    pct = actifs.div(taille, axis=0) * 100
    for cohorte in pct.index:
        max_decalage = (dernier - cohorte).n
        pct.loc[cohorte, [d for d in pct.columns if d > max_decalage]] = float("nan")
    return actifs, pct


# ------------------------------------------------------------------ Bonus : commandé vs encaissé
def ecart_commande_encaisse(t: dict[str, pd.DataFrame]) -> dict[str, float]:
    lg, cmd, pay = t["lignes_commande"], t["commandes"], t["paiements"]
    reussis = pay[pay["statut_paiement"] == "reussi"]
    commandes_payees = set(reussis["commande_id"])
    sans_reussi = cmd[~cmd["commande_id"].isin(commandes_payees)]
    sans_aucun = cmd[~cmd["commande_id"].isin(pay["commande_id"])]
    ca = ca_total(lg)
    encaisse = int(reussis["montant_xof"].sum())
    return {"ca_commande_xof": ca, "ca_encaisse_xof": encaisse, "ecart_xof": ca - encaisse, "part_encaissee": encaisse / ca if ca else 0.0,
            "commandes": int(len(cmd)), "commandes_sans_paiement_reussi": int(len(sans_reussi)),
            "commandes_sans_aucun_paiement": int(len(sans_aucun)),
            "commandes_dont_paiement_non_reussi": int(len(sans_reussi) - len(sans_aucun))}


# ------------------------------------------------------------------ Résumé (utilisé par le pipeline)
def resume(t: dict[str, pd.DataFrame]) -> dict:
    """Les chiffres clés des cinq questions, sérialisables en JSON (pour le journal et reports/analyse/)."""
    villes = ca_par_ville(t)
    connues = villes[~villes["inconnue"]]
    top_q = top_produits(t, 1, "quantite").iloc[0]
    top_ca = top_produits(t, 1, "ca_xof").iloc[0]
    conv = conversion_sessions(t["navigation"])
    _, pct = cohortes(t["commandes"])
    return {
        "ca_total_xof": ca_total(t["lignes_commande"]),
        "ville_n1": str(connues.iloc[0]["ville"]), "ville_n1_part": round(float(connues.iloc[0]["part"]), 4),
        "ca_ville_inconnue_xof": int(villes[villes["inconnue"]]["ca_xof"].sum()),
        "produit_n1_quantite": str(top_q["nom_produit"]), "produit_n1_ca": str(top_ca["nom_produit"]),
        **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in panier_moyen(t["lignes_commande"]).items()},
        "taux_conversion": round(conv["taux_conversion"], 4), "sessions": conv["sessions"],
        "retention_mois_1_moyenne_pct": round(float(pct[1].mean()), 1) if 1 in pct.columns else None,
        **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in ecart_commande_encaisse(t).items()},
    }
