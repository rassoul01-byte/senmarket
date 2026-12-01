#!/usr/bin/env python
"""Orchestration : génération -> nettoyage -> export JSON Lines -> analyse -> graphiques -> tests.

État actuel : validation des arguments, logging, et étape de génération (chapitre 2).
Les autres étapes sont ajoutées aux chapitres 4 à 8.
"""
import argparse
import logging
import sys

from senmarket import chemins, generateur, nettoyage
from senmarket.journal import configurer_logging

log = logging.getLogger("pipeline")


def lire_arguments(argv=None):
    p = argparse.ArgumentParser(description="Pipeline SenMarket - Module 0")
    p.add_argument("--run-date", required=True, help="date d'exécution AAAA-MM-JJ")
    p.add_argument("--generer", action="store_true", help="génère la partition brute avant de la traiter")
    p.add_argument("--ecraser", action="store_true", help="autorise le remplacement d'une partition brute existante")
    p.add_argument("--rows", type=int, default=10000, help="nombre de lignes de commande (défaut 10000)")
    p.add_argument("--jours", type=int, default=365, help="fenêtre de dates avant --run-date (défaut 365)")
    p.add_argument("--defauts", nargs="*", default=[], help="défauts à injecter : tous, doublon_ligne, outlier...")
    p.add_argument("--taux", nargs="*", default=[], help="taux par défaut, ex. outlier=0.02")
    p.add_argument("--sans-tests", action="store_true", help="ne lance pas pytest à la fin")
    return p.parse_args(argv)


def erreur(message: str) -> int:
    print(f"Erreur : {message}", file=sys.stderr)
    return 1


def main(argv=None) -> int:
    args = lire_arguments(argv)
    try:
        run_date = chemins.valider_date(args.run_date)
    except ValueError as e:
        return erreur(str(e))

    # Contrôles faits AVANT toute écriture : un échec ne crée aucun dossier.
    brut = chemins.partition_raw(run_date)
    taux = {}
    if args.generer:
        try:
            taux = generateur.parser_taux(args.taux)
            generateur.resoudre_defauts(args.defauts, taux)
        except ValueError as e:
            return erreur(str(e))
        if brut.exists() and not args.ecraser:
            return erreur(f"la partition brute existe déjà ({brut}). Relance avec --ecraser pour la remplacer.")
    elif not brut.exists():
        return erreur(f"la partition {brut} n'existe pas. Génère-la avec : "
                      f"python scripts/run_pipeline.py --run-date {run_date} --generer")

    configurer_logging(run_date)
    log.info("pipeline démarré pour %s", run_date)
    try:
        if args.generer:
            generateur.generer_partition(run_date, rows=args.rows, jours=args.jours, defauts=args.defauts,
                                         taux=taux, ecraser=args.ecraser)
    except (ValueError, FileExistsError, OSError) as e:
        log.error("échec de la génération : %s", e)
        return erreur(str(e))
    try:  # nettoyage + export Parquet/CSV/JSON Lines : tout en mémoire, écriture seulement si tout est valide
        res = nettoyage.nettoyer_partition(run_date)
    except (nettoyage.FichierInvalide, nettoyage.InvariantViolee) as e:
        log.error("échec du nettoyage : %s", e)
        return erreur(str(e))
    for _, l in res.bilan.iterrows():
        log.info("bilan %s : brut=%d accepté=%d rejeté=%d", l["table"], l["brut"], l["accepte"], l["rejete"])
    log.warning("étapes suivantes non implémentées (analyse, graphiques, tests) : chapitres 5 à 8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
