"""Visualisation (chapitre 6) : cinq graphiques, chacun répond à une question précise.

Les fonctions `preparer_*` calculent les données (testables, sans dessin) ; les fonctions `graphique_*`
dessinent, exportent en PNG (dpi=150, bbox_inches="tight") puis ferment la figure.
Règles d'honnêteté : barres et lignes d'effectifs ou de CA partent de zéro ; toute échelle logarithmique
ou tout mois incomplet est signalé sur le graphique lui-même.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # exécution sans écran (pipeline, tests, serveur)
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import seaborn as sns  # noqa: E402

from senmarket import analyse, chemins  # noqa: E402

DPI = 150
NOMS_FIGURES = ("01_histogramme_montants.png", "02_boxplot_villes.png", "03_barplot_top_produits.png",
                "04_heatmap_clients.png", "05_lineplot_ca_mensuel.png")


class VisualisationError(Exception):
    """Données insuffisantes ou colonnes absentes pour dessiner le graphique."""


def _style() -> None:
    sns.set_theme(style="whitegrid", context="notebook", font_scale=0.95)


def _exporter(fig, sortie: Path) -> Path:
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(sortie, dpi=DPI, bbox_inches="tight")
    plt.close(fig)
    return sortie


def _exiger(df: pd.DataFrame, colonnes: list[str], nom: str) -> None:
    manquantes = [c for c in colonnes if c not in df.columns]
    if manquantes:
        raise VisualisationError(f"{nom} : colonnes absentes : {', '.join(manquantes)}")
    if df.empty:
        raise VisualisationError(f"{nom} : aucune donnée à dessiner")


# --------------------------------------------------------------------- préparation des données
def preparer_villes_principales(t: dict[str, pd.DataFrame], n: int = 8) -> pd.DataFrame:
    """Lignes de commande des `n` villes au plus gros CA (« Inconnue » exclue : ce n'est pas une ville)."""
    j = analyse.lignes_avec_client(t)
    top = (j[j["ville"] != analyse.INCONNUE].groupby("ville")["montant_xof"].sum().nlargest(n).index)
    return j[j["ville"].isin(top)].assign(ville=lambda d: pd.Categorical(d["ville"], categories=list(top), ordered=True))


def preparer_table_clients(t: dict[str, pd.DataFrame], run_date: str) -> pd.DataFrame:
    """Une ligne par client ayant commandé : nb de commandes, CA total, panier moyen, note moyenne, ancienneté (jours).

    C'est une table PAR CLIENT : sur les seules lignes de commande, montant = quantité × prix donnerait une
    corrélation triviale.
    """
    cmd, lg, avis, cl = t["commandes"], t["lignes_commande"], t["avis"], t["clients"]
    panier = lg.groupby("commande_id")["montant_xof"].sum().rename("montant_commande")
    c = cmd[["commande_id", "client_id"]].join(panier, on="commande_id").dropna(subset=["montant_commande"])
    par_client = c.groupby("client_id").agg(nb_commandes=("commande_id", "nunique"), ca_total=("montant_commande", "sum"),
                                            panier_moyen=("montant_commande", "mean"))
    note = avis.groupby("client_id")["note"].mean().rename("note_moyenne")
    anciennete = (pd.Timestamp(run_date) - cl.set_index("client_id")["date_inscription"]).dt.days.rename("anciennete_jours")
    return par_client.join(note).join(anciennete)


def preparer_ca_mensuel(t: dict[str, pd.DataFrame], run_date: str, jours: int = 365) -> pd.DataFrame:
    """CA par mois sur la fenêtre [run_date - jours ; run_date] ; `complet` = False aux deux extrémités tronquées."""
    j = analyse.lignes_avec_client(t)
    debut, fin = pd.Timestamp(run_date) - pd.Timedelta(days=jours), pd.Timestamp(run_date)
    j = j[(j["date_commande"] >= debut) & (j["date_commande"] <= fin)]
    mensuel = j.groupby(j["date_commande"].dt.to_period("M"))["montant_xof"].sum().rename("ca_xof").reset_index()
    mensuel = mensuel.rename(columns={"date_commande": "mois"})
    mensuel["complet"] = [(m.start_time >= debut) and (m.end_time.normalize() <= fin) for m in mensuel["mois"]]
    mensuel["debut_mois"] = mensuel["mois"].dt.start_time
    return mensuel


# --------------------------------------------------------------------- les cinq graphiques
def graphique_histogramme(lignes: pd.DataFrame, sortie: Path) -> Path:
    _exiger(lignes, ["montant_xof"], "lignes_commande")
    _style()
    m = lignes["montant_xof"]
    fig, ax = plt.subplots(figsize=(9, 5))
    bornes = np.logspace(np.log10(m.min()), np.log10(m.max()), 40)
    ax.hist(m, bins=bornes, color="#2a6f97", edgecolor="white")
    ax.set_xscale("log")
    mediane = m.median()
    ax.axvline(mediane, color="#d1495b", linestyle="--", label=f"médiane : {mediane:,.0f} XOF".replace(",", " "))
    ax.set_title("Répartition des montants de lignes de commande")
    ax.set_xlabel("Montant de la ligne (XOF, échelle logarithmique)")
    ax.set_ylabel("Nombre de lignes")
    ax.annotate("Axe horizontal en échelle logarithmique :\nchaque graduation = × 10", xy=(0.99, 0.97), xycoords="axes fraction",
                ha="right", va="top", fontsize=9, bbox=dict(boxstyle="round", fc="white", ec="grey"))
    ax.legend(loc="center right")
    return _exporter(fig, sortie)


def graphique_boxplot(villes: pd.DataFrame, sortie: Path) -> Path:
    _exiger(villes, ["ville", "montant_xof"], "lignes par ville")
    _style()
    ordre = list(villes["ville"].cat.categories) if hasattr(villes["ville"], "cat") else None
    fig, ax = plt.subplots(figsize=(10, 5.5))
    sns.boxplot(data=villes, x="ville", y="montant_xof", order=ordre, ax=ax, color="#8ecae6", fliersize=2)
    ax.set_yscale("log")
    ax.set_title(f"Montants de lignes par ville ({villes['ville'].nunique()} villes au plus gros CA)")
    ax.set_xlabel("Ville (classées par CA décroissant)")
    ax.set_ylabel("Montant de la ligne (XOF, échelle logarithmique)")
    ax.annotate("Échelle verticale logarithmique ; « Inconnue » exclue", xy=(0.99, 0.02), xycoords="axes fraction",
                ha="right", fontsize=9, bbox=dict(boxstyle="round", fc="white", ec="grey"))
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
    return _exporter(fig, sortie)


def graphique_barplot(top: pd.DataFrame, sortie: Path) -> Path:
    _exiger(top, ["nom_produit", "quantite"], "top produits")
    _style()
    top = top.sort_values("quantite", ascending=False)
    fig, ax = plt.subplots(figsize=(9, 5.5))
    sns.barplot(data=top, y="nom_produit", x="quantite", ax=ax, color="#2a9d8f", orient="h")
    ax.set_xlim(0, top["quantite"].max() * 1.12)  # l'axe part de zéro
    for barre, v in zip(ax.patches, top["quantite"]):
        ax.text(barre.get_width() + top["quantite"].max() * 0.01, barre.get_y() + barre.get_height() / 2,
                f"{v:,}".replace(",", " "), va="center", fontsize=9)
    ax.set_title(f"Les {len(top)} produits les plus vendus (en unités)")
    ax.set_xlabel("Quantité vendue (unités, axe à partir de zéro)")
    ax.set_ylabel("")
    return _exporter(fig, sortie)


def graphique_heatmap(table_clients: pd.DataFrame, sortie: Path) -> Path:
    _exiger(table_clients, ["nb_commandes", "ca_total", "panier_moyen", "note_moyenne", "anciennete_jours"], "table clients")
    _style()
    corr = table_clients.corr(method="spearman")
    n = table_clients["note_moyenne"].notna().sum()
    fig, ax = plt.subplots(figsize=(7.5, 6))
    sns.heatmap(corr, annot=True, fmt=".2f", cmap="RdBu_r", vmin=-1, vmax=1, center=0, square=True, linewidths=0.5, ax=ax,
                cbar_kws={"label": "Corrélation de Spearman"})
    ax.set_title(f"Corrélations entre variables par client ({len(table_clients):,} clients)".replace(",", " "))
    ax.set_xlabel(f"Note moyenne disponible pour {n} clients seulement (ceux qui ont laissé un avis)")
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
    return _exporter(fig, sortie)


def graphique_lineplot(mensuel: pd.DataFrame, sortie: Path) -> Path:
    _exiger(mensuel, ["debut_mois", "ca_xof", "complet"], "CA mensuel")
    _style()
    fig, ax = plt.subplots(figsize=(10, 5))
    sns.lineplot(data=mensuel, x="debut_mois", y="ca_xof", ax=ax, color="#264653", label="CA mensuel", marker="o")
    partiels = mensuel[~mensuel["complet"]]
    ax.scatter(partiels["debut_mois"], partiels["ca_xof"], s=120, facecolors="none", edgecolors="#d1495b", linewidths=2,
               label="mois incomplet (fenêtre tronquée)", zorder=5)
    ax.set_ylim(0, mensuel["ca_xof"].max() * 1.12)  # l'axe part de zéro
    ax.set_title("Chiffre d'affaires mensuel")
    ax.set_xlabel("Mois")
    ax.set_ylabel("CA (XOF, axe à partir de zéro)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v / 1e6:,.0f} M".replace(",", " ")))
    ax.legend(loc="lower right")
    fig.autofmt_xdate()
    return _exporter(fig, sortie)


def generer_figures(run_date: str, dossier: Path | None = None) -> list[Path]:
    """Produit les cinq PNG à partir de data/processed/date=run_date/."""
    t = analyse.charger_tables(run_date)
    dossier = Path(dossier) if dossier else chemins.dossier_figures()
    n = NOMS_FIGURES
    return [
        graphique_histogramme(t["lignes_commande"], dossier / n[0]),
        graphique_boxplot(preparer_villes_principales(t), dossier / n[1]),
        graphique_barplot(analyse.top_produits(t, 10, "quantite"), dossier / n[2]),
        graphique_heatmap(preparer_table_clients(t, run_date), dossier / n[3]),
        graphique_lineplot(preparer_ca_mensuel(t, run_date), dossier / n[4]),
    ]
