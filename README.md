# SenMarket - Module 0 : socle Python, données et environnement

Marketplace sénégalaise fictive. Données synthétiques, montants en XOF (entiers).

## Installation (depuis un dépôt vierge)

```bash
git clone <url> ~/senmarket && cd ~/senmarket   # chemin sans espaces
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
cp .env.example .env
```

## Exécuter / tester

```bash
python scripts/run_pipeline.py --run-date 2026-10-29 --generer --rows 10000 --defauts tous
python -m pytest -q
```

## Organisation

Voir l'arborescence du TP : `src/senmarket/`, `scripts/`, `tests/`, `notebooks/`, `docs/`, `reports/figures/`.
`data/` et `logs/` sont créés automatiquement et ignorés par Git.
