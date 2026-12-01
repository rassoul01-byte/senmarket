# MESURES

## Contrôle de l'environnement (A3)

```bash
python --version; which python; git --version
python -c "import numpy, pandas, pyarrow, faker, pytest; print('ok')"
nproc && free -h
```

(coller la sortie ici)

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
