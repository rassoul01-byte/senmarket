# SenMarket — Module 0 : socle Python, données et environnement

SenMarket est une marketplace sénégalaise **fictive**. Ce dépôt génère un jeu de données volontairement sale (8 tables, montants en XOF entiers),
le nettoie sans rien perdre en silence, l'analyse, le visualise et l'automatise. **Les données sont synthétiques** : elles ne représentent ni des transactions réelles ni des statistiques officielles.

```
generer ──▶ data/raw/date=…  ──▶ nettoyer ──▶ data/processed/date=…  (CSV, Parquet, JSON Lines)
                                          └──▶ data/rejected/date=…   (quarantaine + motifs + bilan)
                                                   │
                         analyse ◀─────────────────┘──▶ graphiques (reports/figures) ──▶ tests
```

## 1. Installer (depuis un dépôt vierge)

Prérequis : Python 3.12 (3.11 minimum) et Git. **Cloner dans un chemin sans espace ni `&`.**

```bash
git clone https://github.com/rassoul01-byte/senmarket.git ~/senmarket
cd ~/senmarket
python3.12 -m venv .venv
source .venv/bin/activate          # which python doit pointer vers .venv
pip install -r requirements.txt
pip install -e .                   # rend `import senmarket` possible
cp .env.example .env               # réglages locaux ; .env n'est jamais versionné
python -c "import senmarket; print('ok')"
```

## 2. Exécuter

Une seule commande refait tout (génération → nettoyage et export → analyse → graphiques → tests) :

```bash
python scripts/run_pipeline.py --run-date 2026-10-29 --generer --rows 10000 --defauts tous
```

| Option | Rôle |
|---|---|
| `--run-date AAAA-MM-JJ` | **obligatoire** : date d'exécution (nom de la partition, graine, borne des dates) |
| `--generer` | génère la partition brute avant de la traiter |
| `--ecraser` | autorise le remplacement d'une partition brute existante (sinon le pipeline refuse) |
| `--rows N` / `--jours J` | lignes de commande (défaut 10 000) / fenêtre de dates (défaut 365) |
| `--defauts …` | `tous`, ou une liste : `doublon_ligne valeurs_manquantes date_future montant_texte outlier quantite_negative encodage_nom paiement_orphelin` ; défauts de fichier (jamais inclus dans `tous`) : `encodage_latin1 colonne_manquante` |
| `--taux nom=0.02 …` | taux d'un défaut (fraction entre 0 et 1) |
| `--sans-tests` | ne lance pas pytest à la fin |

Sans `--generer`, la partition brute doit déjà exister. Le code de retour est **0** si tout passe, **1** sinon (message sur la sortie d'erreur, détail dans `logs/pipeline_AAAA-MM-JJ.log`).

Premier coup d'œil au shell sur une partition brute :

```bash
./scripts/analyse.sh 2026-10-29     # écrit dans reports/shell/date=2026-10-29/
```

## 3. Tester

```bash
python -m pytest -q
SENMARKET_PARTITION_DATE=2026-10-29 python -m pytest tests/test_qualite_donnees.py -q   # qualité d'une partition produite
```

Les tests n'écrivent jamais dans `data/` ni `reports/` (dossiers temporaires). Les tests de qualité des données sont **ignorés** (pas en échec) s'il n'existe aucune partition.

## 4. Contrôle de passage vers le Module 1

```bash
python scripts/run_pipeline.py --run-date 2026-10-29 --generer --rows 10000 --defauts tous
python scripts/run_pipeline.py --run-date 2026-11-02 --generer --rows 200000 --defauts tous
ls data/processed/date=*/*.parquet     # 8 fichiers par partition
git status                              # propre, sans .env ni data/
```

Le notebook `notebooks/01_nettoyage.ipynb` lit ces deux partitions (`2026-11-02` et `2026-10-29`). Pour d'autres dates : `SENMARKET_PARTITION_VOLUME=AAAA-MM-JJ SENMARKET_PARTITION_PETITE=AAAA-MM-JJ jupyter nbconvert --to notebook --execute --inplace notebooks/01_nettoyage.ipynb`.

## 5. Épreuves à rejouer

| Épreuve | Commande | Attendu |
|---|---|---|
| Relance à l'identique | `cd data/raw/date=2026-10-29 && sha256sum *.csv > /tmp/h1.txt`, relancer avec `--ecraser`, `sha256sum *.csv > /tmp/h2.txt && diff /tmp/h1.txt /tmp/h2.txt && echo identique` | `identique` |
| Relance sans `--ecraser` | relancer la même commande sans `--ecraser` | refus, code 1, partition intacte |
| Partition inexistante | `python scripts/run_pipeline.py --run-date 2026-12-01` | message avec la marche à suivre, code 1, aucun dossier créé |
| Fichier corrompu | `… --run-date 2026-10-30 --generer --rows 2000 --defauts colonne_manquante` (puis `encodage_latin1`) | fichier et colonne nommés, code 1, rien dans `processed/` |
| Un défaut en quarantaine | `… --defauts outlier` puis `grep prix_unitaire_outlier data/rejected/date=*/lignes_commande_rejetes.csv` | lignes rejetées avec leur motif |

## 6. Organisation

```
src/senmarket/   chemins.py (tous les chemins)  generateur.py  nettoyage.py  export.py  analyse.py
                 visualisation.py  qualite.py  mesures.py  journal.py
scripts/         run_pipeline.py (orchestration)  analyse.sh (shell)
tests/           test_generateur  test_nettoyage  test_qualite_donnees  test_analyse  test_visualisation  …
notebooks/       01_nettoyage  02_analyse  03_visualisation   (déjà exécutés, sorties incluses)
reports/         figures/ (5 PNG)   shell/ (rapport shell)   analyse/ (résumé JSON, ignoré par Git)
docs/            CONTRAT_DONNEES  MESURES  COMMANDES  DECISIONS
data/ logs/      créés automatiquement, ignorés par Git
```

Les figures de `reports/figures/` sont celles de **la dernière exécution** du pipeline ; celles du dépôt viennent de la partition `2026-10-29`.

## 7. Où lire quoi

- **Que contiennent les tables ?** `docs/CONTRAT_DONNEES.md`
- **Pourquoi ces choix, chiffres à l'appui ?** `docs/DECISIONS.md` — mesures dans `docs/MESURES.md`
- **Que fait chaque commande shell, et sa limite ?** `docs/COMMANDES.md`
- **Qu'a-t-on rejeté et pourquoi ?** `data/rejected/date=…/motifs_rejet.csv` et `<table>_rejetes.csv`

## 8. Dépannage

| Symptôme | Cause probable |
|---|---|
| `ModuleNotFoundError: senmarket` | `pip install -e .` oublié, ou mauvais venv actif |
| `pip install` échoue | version de Python trop récente pour certains paquets : recréer le venv en 3.12 |
| Empreintes sha256 différentes | une source de variation : heure courante, `hash()`, tri manquant |
| `Permission denied` sur `analyse.sh` | `chmod +x scripts/analyse.sh` |
| CSV avec caractères bizarres | encodage : `file -i fichier.csv`, ouvrir en UTF-8 |
