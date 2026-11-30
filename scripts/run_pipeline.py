#!/usr/bin/env python
"""Orchestration : génération -> nettoyage -> export -> analyse -> graphiques -> tests.

Squelette du chapitre 0 : seule la validation de la date et le logging sont en place.
"""
import argparse
import logging
import sys

from senmarket import chemins
from senmarket.journal import configurer_logging

log = logging.getLogger("pipeline")


def lire_arguments(argv=None):
    p = argparse.ArgumentParser(description="Pipeline SenMarket - Module 0")
    p.add_argument("--run-date", required=True, help="AAAA-MM-JJ")
    p.add_argument("--generer", action="store_true")
    p.add_argument("--ecraser", action="store_true")
    p.add_argument("--rows", type=int, default=10000)
    p.add_argument("--jours", type=int, default=365)
    p.add_argument("--defauts", nargs="*", default=[])
    p.add_argument("--taux", nargs="*", default=[])
    p.add_argument("--sans-tests", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = lire_arguments(argv)
    try:
        chemins.valider_date(args.run_date)
    except ValueError as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    configurer_logging(args.run_date)
    log.info("pipeline démarré pour %s", args.run_date)
    log.warning("étapes non implémentées : à venir aux chapitres 2 à 8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
