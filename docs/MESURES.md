# MESURES

## Contrôle de l'environnement (A3)

```bash
python --version; which python; git --version
python -c "import numpy, pandas, pyarrow, faker, pytest; print('ok')"
nproc && free -h
```

Sortie sur la machine de développement (à refaire et recoller sur ton poste) :

```text
Python 3.13.18 · git 2.43.0 · 2 CPU · 7,8 Go de RAM
numpy 2.5.5 · pandas 3.1.2 · pyarrow 26.0.1 · faker 40.63.0 · pytest 9.2.0
```

Le sujet demande Python 3.12 (`python3.12 -m venv .venv`) ; le code n'utilise rien de spécifique à 3.13.

## Chapitre 2 — Montée en volume (`--rows 200000`, tous les défauts)

```bash
python scripts/run_pipeline.py --run-date 2026-11-02 --generer --rows 200000 --defauts tous --sans-tests
```

| Étape | Durée |
|---|---|
| Génération (vérité + défauts + écriture des CSV) | 4,1 s |
| Nettoyage et export (CSV, Parquet, JSON Lines) | 11,8 s |
| Analyse | 1,5 s |
| Graphiques | 2,0 s |
| **Total** | **19,4 s** (mur : 20,3 s), pic de mémoire : **837 Mo** |

Poids sur disque : `raw` 51 Mo, `processed` 190 Mo (3 formats), `rejected` 1,6 Mo. Machine : 2 CPU, 7,8 Go de RAM. **À refaire sur ton poste.**

## Chapitre 8 — Reproductibilité

```bash
cd data/raw/date=2026-11-02 && sha256sum *.csv > /tmp/h1.txt
# relance avec les mêmes paramètres :
python scripts/run_pipeline.py --run-date 2026-11-02 --generer --rows 200000 --defauts tous --ecraser --sans-tests
cd data/raw/date=2026-11-02 && sha256sum *.csv > /tmp/h2.txt && diff /tmp/h1.txt /tmp/h2.txt && echo "identique"
```

Résultat : `identique` (9 fichiers : 8 tables + `bilan_generation.csv`). La graine est dérivée de `SENMARKET_SEED` et de la date d'exécution ;
aucun `datetime.now()`, aucun `hash()`, tris explicites. Le journal `senmarket.log` des données brutes utilise l'heure *simulée* de la partition, pas l'heure réelle.
`tests/test_generateur.py` et `tests/test_run_pipeline.py` rejouent cette preuve automatiquement.

## Chapitre 4 — Chiffres du nettoyage (partition `2026-10-29`, 10 000 lignes)

| Table | Brut | Accepté | Rejeté |
|---|---|---|---|
| lignes_commande | 10 500 | 9 604 | 896 |
| commandes | 4 000 | 3 920 | 80 |
| paiements | 3 956 | 3 841 | 115 |
| avis | 299 | 290 | 9 |
| clients, vendeurs, produits, navigation | 3 333 / 20 / 40 / 20 081 | idem | 0 |

Cascade : 80 commandes en date future (2,00 %) entraînent le rejet de 199 lignes distinctes (1,99 %), de 76 paiements et d'une partie des avis.
Coût mesuré de deux décisions : recalculer les 800 montants manquants conserve **42,4 M XOF soit 8,2 %** du CA ; étiqueter « Inconnue » les 267 clients sans ville conserve **43,9 M XOF soit 8,5 %** du CA.

## Chapitre 3 — Comparaison des formats (table `lignes_commande`, partition volume)

Commandes qui ont produit les mesures :

```bash
python scripts/run_pipeline.py --run-date 2026-11-02 --generer --rows 200000 --defauts tous
jupyter nbconvert --to notebook --execute --inplace notebooks/01_nettoyage.ipynb   # partie 1
```

Méthode : `senmarket.mesures.comparer` (1 lecture à froid, cache du fichier vidé avec `posix_fadvise`, puis médiane de 5 lectures).
Machine : environnement de développement, 2 CPU, 7,8 Go de RAM, Python 3.13, pandas 3.1.
**À refaire sur ton poste** : les valeurs ci-dessous sont celles de cette exécution.

| Format | Lecture à froid (s) | Médiane de 5 (s) | Poids (Mo) | Temps relatif (CSV = 1) | Types inférés |
|---|---|---|---|---|---|
| csv | 0.030 | 0.019 | 8.9 | 1.00 | int64 ×3, str ×3 |
| json | 0.591 | 0.454 | 28.1 | 23.99 | int64 ×3, str ×3 |
| jsonl | 0.564 | 0.607 | 28.1 | 32.05 | int64 ×3, str ×3 |
| parquet | 0.018 | 0.015 | 2.9 | 0.80 | int64 ×3, str ×3 |

192 029 lignes, 6 colonnes. Montée en volume (médiane de 3, en secondes) :

| Lignes | csv | json | jsonl | parquet |
|---|---|---|---|---|
| 10 000 | 0.002 | 0.020 | 0.036 | 0.003 |
| 200 000 | 0.025 | 0.503 | 0.569 | 0.015 |
| 1 000 000 | 0.071 | 2.727 | 3.728 | 0.057 |

Lecture : JSON et JSON Lines sont environ 24 à 32 fois plus lents que le CSV et pèsent 3 fois plus ; CSV et Parquet restent proches en vitesse, mais Parquet est ~3 fois plus petit et seul à conserver les dates (`date_commande` : `datetime64[ns]` en Parquet, texte en CSV et JSON).
Lecture par morceaux : 4 morceaux de 50 000 lignes recollés, identiques à la lecture complète (`assert_frame_equal`).
