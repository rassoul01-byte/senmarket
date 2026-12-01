#!/usr/bin/env python
"""Orchestration SenMarket : génération -> nettoyage + export (CSV, Parquet, JSON Lines) -> analyse -> graphiques -> tests.

Une seule commande refait tout :
    python scripts/run_pipeline.py --run-date 2026-10-29 --generer --rows 10000 --defauts tous
Codes de retour : 0 = tout est passé ; 1 = erreur (message sur stderr, détail dans logs/pipeline_AAAA-MM-JJ.log).
"""
import argparse
import json
import logging
import os
import subprocess
import sys
import time

from senmarket import analyse, chemins, generateur, nettoyage, visualisation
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


def etape(nom: str):
    """Journalise le début d'une étape ; renvoie un chronomètre à passer à `fin`."""
    log.info("étape : %s", nom)
    return time.perf_counter()


def fin(nom: str, debut: float) -> None:
    log.info("étape terminée : %s (%.1f s)", nom, time.perf_counter() - debut)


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
    debut_total = time.perf_counter()
    try:
        if args.generer:
            t0 = etape("génération")
            generateur.generer_partition(run_date, rows=args.rows, jours=args.jours, defauts=args.defauts,
                                         taux=taux, ecraser=args.ecraser)
            fin("génération", t0)

        t0 = etape("nettoyage et export (CSV, Parquet, JSON Lines)")
        res = nettoyage.nettoyer_partition(run_date)
        for _, l in res.bilan.iterrows():
            log.info("bilan %s : brut=%d accepté=%d rejeté=%d", l["table"], l["brut"], l["accepte"], l["rejete"])
        log.info("sorties : %s et %s", chemins.partition_processed(run_date), chemins.partition_rejected(run_date))
        fin("nettoyage et export", t0)

        t0 = etape("analyse")
        resume = analyse.resume(analyse.charger_tables(run_date))
        dossier = chemins.dossier_analyse(run_date)
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / "resume_analyse.json").write_text(json.dumps(resume, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                                                     encoding="utf-8")
        log.info("CA total %s XOF ; conversion %.1f %% ; panier moyen %s XOF", f"{resume['ca_total_xof']:,}".replace(",", " "),
                 resume["taux_conversion"] * 100, f"{resume['panier_moyen_par_commande']:,.0f}".replace(",", " "))
        fin("analyse", t0)

        t0 = etape("graphiques")
        for f in visualisation.generer_figures(run_date):
            log.info("figure : %s", f)
        fin("graphiques", t0)
    except (ValueError, FileExistsError, OSError, nettoyage.FichierInvalide, nettoyage.InvariantViolee,
            analyse.AnalyseError, visualisation.VisualisationError) as e:
        log.error("échec : %s", e)
        return erreur(str(e))

    if args.sans_tests:
        log.info("tests ignorés (--sans-tests)")
    else:
        t0 = etape("tests")
        env = {**os.environ, "SENMARKET_PARTITION_DATE": run_date}
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=chemins.RACINE,
                           env=env, capture_output=True, text=True)
        log.info("pytest : %s", (r.stdout.strip().splitlines() or ["(aucune sortie)"])[-1])
        if r.returncode != 0:
            log.error("des tests échouent :\n%s", r.stdout[-3000:])
            return erreur("des tests échouent (voir le journal)")
        fin("tests", t0)
    log.info("pipeline terminé en %.1f s", time.perf_counter() - debut_total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
