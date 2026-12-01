import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("run_pipeline", Path(__file__).resolve().parents[1] / "scripts" / "run_pipeline.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)
RUN = "2026-10-29"


@pytest.fixture(autouse=True)
def _isole(dossier):
    """Chaque test tourne dans un dossier temporaire (voir conftest.py)."""
    yield dossier


def test_partition_inexistante_message_clair_et_aucun_dossier(dossier, capsys):
    assert rp.main(["--run-date", RUN]) == 1
    assert "--generer" in capsys.readouterr().err
    assert not (dossier / "data").exists() and not (dossier / "logs").exists()


def test_generation_puis_refus_d_ecraser_puis_ecrasement(dossier, capsys):
    base = ["--run-date", RUN, "--generer", "--rows", "300", "--defauts", "tous", "--sans-tests"]
    assert rp.main(base) == 0
    assert len(list((dossier / "data" / "raw" / f"date={RUN}").glob("*.csv"))) == 9  # 8 tables + bilan
    assert rp.main(base) == 1 and "--ecraser" in capsys.readouterr().err
    assert rp.main(base + ["--ecraser"]) == 0


@pytest.mark.parametrize("args,morceau", [
    (["--run-date", "pas-une-date"], "run-date invalide"),
    (["--run-date", RUN, "--generer", "--defauts", "inconnu"], "Défaut inconnu"),
    (["--run-date", RUN, "--generer", "--defauts", "outlier", "--taux", "outlier=50"], "fraction"),
])
def test_arguments_invalides_code_1_sans_dossier(dossier, capsys, args, morceau):
    assert rp.main(args) == 1
    assert morceau in capsys.readouterr().err
    assert not (dossier / "data").exists()


def test_chaine_complete_produit_toutes_les_sorties(dossier):
    assert rp.main(["--run-date", RUN, "--generer", "--rows", "1500", "--defauts", "tous", "--sans-tests"]) == 0
    assert len(list((dossier / "data" / "processed" / f"date={RUN}").glob("*.parquet"))) == 8
    assert len(list((dossier / "data" / "processed" / f"date={RUN}" / "json").glob("*.jsonl"))) == 8
    assert len(list((dossier / "reports" / "figures").glob("*.png"))) == 5
    resume = json.loads((dossier / "reports" / "analyse" / f"date={RUN}" / "resume_analyse.json").read_text(encoding="utf-8"))
    assert resume["ca_total_xof"] > 0 and 0 < resume["taux_conversion"] < 1
    journal = (dossier / "logs" / f"pipeline_{RUN}.log").read_text(encoding="utf-8")
    for etape in ("génération", "nettoyage et export", "analyse", "graphiques", "tests ignorés"):
        assert etape in journal


def test_relance_sans_generer_sur_partition_existante(dossier):
    assert rp.main(["--run-date", RUN, "--generer", "--rows", "800", "--sans-tests"]) == 0
    assert rp.main(["--run-date", RUN, "--sans-tests"]) == 0


def test_fichier_corrompu_echec_propre_code_1_sans_dossier_de_sortie(dossier, capsys):
    assert rp.main(["--run-date", RUN, "--generer", "--rows", "500", "--defauts", "colonne_manquante", "--sans-tests"]) == 1
    assert "colonne obligatoire absente : quantite" in capsys.readouterr().err
    assert not (dossier / "data" / "processed").exists() and not (dossier / "data" / "rejected").exists()
    assert not (dossier / "reports" / "figures").exists()


def test_reproductibilite_memes_empreintes_apres_relance(dossier):
    import hashlib
    def empreintes():
        d = dossier / "data" / "raw" / f"date={RUN}"
        return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(d.glob("*.csv"))}
    args = ["--run-date", RUN, "--generer", "--rows", "1000", "--defauts", "tous", "--sans-tests", "--ecraser"]
    assert rp.main(args) == 0
    h1 = empreintes()
    assert rp.main(args) == 0
    assert empreintes() == h1
