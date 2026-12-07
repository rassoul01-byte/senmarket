# MESURES

## Contrôle de l'environnement (A3)

```bash
python --version; which python; git --version
python -c "import numpy, pandas, pyarrow, faker, pytest; print('ok')"
nproc && free -h
```

Sortie sur mon poste (HP ProBook 440 14 G10, Ubuntu, relevée le 2026-12-02) :

```text
Python 3.13.7 · 12 CPU · 14 Go de RAM (≈ 5,4 Go disponibles au moment de la mesure) · 4 Go d'échange
numpy 2.5.5 · pandas 3.1.2 · matplotlib 3.11.2 · pyarrow 26.0.1 · faker 40.63.0 · pytest 9.2.0
```

Installation depuis un clone vierge : `pip install -r requirements.txt && pip install -e .`, puis le pipeline sur 10 000 lignes :
**149 tests réussis** en 38 s, pipeline complet en 42,6 s.

Le sujet demande Python 3.12 (`python3.12 -m venv .venv`), absent de ma distribution (Ubuntu propose 3.13 et 3.14) ; tout a été exécuté avec Python 3.13.7.
Validation sous Python 3.12.3 (environnement créé avec `uv venv --python 3.12`) : **153 tests réussis** (la suite complète, y compris `test_run_pipeline.py`).
Les 16 avertissements restants viennent de seaborn et matplotlib (dépréciations internes : `vert` du boxplot, `set_bad` de la heatmap), pas du code du projet.

## Chapitre 2 — Montée en volume (`--rows 200000`, tous les défauts)

```bash
python scripts/run_pipeline.py --run-date 2026-10-30 --generer --rows 200000 --defauts tous --sans-tests
```

Mesure sur mon poste (12 CPU, 14 Go de RAM, Python 3.13.7) :

| Étape | Durée |
|---|---|
| Génération (vérité + défauts + écriture des CSV) | 2,8 s |
| Nettoyage et export (CSV, Parquet, JSON Lines) | 8,2 s |
| Analyse | 1,0 s |
| Graphiques | 1,4 s |
| **Total** | **13,4 s** (mur, démarrage de Python compris : 14,1 s), pic de mémoire : **823 Mo** |

Volumes de la partition : 80 000 commandes brutes (78 400 acceptées, 1 600 rejetées), 210 000 lignes (192 044 acceptées, 17 956 rejetées),
399 523 événements de navigation. CA total accepté : 8 705 394 036 XOF ; conversion 15,0 % ; panier moyen 111 578 XOF.
Pic de mémoire mesuré avec `resource.getrusage(RUSAGE_CHILDREN).ru_maxrss` autour du processus du pipeline.

Poids sur disque de la partition (`du -sh`, mon poste) : `raw` 51 Mo, `processed` 190 Mo (3 formats), `rejected` 1,6 Mo.

## Chapitre 8 — Reproductibilité

```bash
find data/raw/date=2026-10-30 -name "*.csv" -exec sha256sum {} + | sort -k2 > /tmp/sha1.txt
# relance avec les mêmes paramètres :
python scripts/run_pipeline.py --run-date 2026-10-30 --generer --ecraser --rows 200000 --defauts tous --sans-tests
find data/raw/date=2026-10-30 -name "*.csv" -exec sha256sum {} + | sort -k2 > /tmp/sha2.txt && diff /tmp/sha1.txt /tmp/sha2.txt && echo "identique"
```

Résultat sur mon poste : `identique` (tous les CSV de la partition, y compris `bilan_generation.csv`). Les figures PNG, elles, ne sont pas identiques octet par octet d'une version de matplotlib à l'autre. La graine est dérivée de `SENMARKET_SEED` et de la date d'exécution ;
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
**Ces valeurs viennent de l'environnement de développement (2 CPU), pas de mon poste** : les temps absolus changent d'une machine à l'autre, les rapports entre formats (JSON plus de 20 fois plus lent que le CSV, Parquet 3 fois plus petit) restent le résultat à retenir.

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

Lecture : JSON et JSON Lines sont plus de 20 fois plus lents que le CSV et pèsent 3 fois plus ; CSV et Parquet restent proches en vitesse, mais Parquet est ~3 fois plus petit et seul à conserver les dates (`date_commande` : `datetime64[ns]` en Parquet, texte en CSV et JSON).
Une deuxième exécution (partition de 200 000 lignes, Python 3.12) a donné JSON 22,8 fois et JSON Lines 24,9 fois plus lents que le CSV : l'ordre de grandeur (plus de 20 fois) est stable, la valeur exacte varie de quelques unités d'une exécution à l'autre.
Lecture par morceaux : 4 morceaux de 50 000 lignes recollés, identiques à la lecture complète (`assert_frame_equal`).
