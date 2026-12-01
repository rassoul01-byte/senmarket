import importlib.util
import logging
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("run_pipeline", Path(__file__).resolve().parents[1] / "scripts" / "run_pipeline.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)
RUN = "2026-10-29"


@pytest.fixture(autouse=True)
def dossier(monkeypatch, tmp_path):
    monkeypatch.setenv("SENMARKET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SENMARKET_LOG_DIR", str(tmp_path / "logs"))
    yield tmp_path
    for h in list(logging.getLogger().handlers):
        logging.getLogger().removeHandler(h)
        h.close()


def test_partition_inexistante_message_clair_et_aucun_dossier(dossier, capsys):
    assert rp.main(["--run-date", RUN]) == 1
    assert "--generer" in capsys.readouterr().err
    assert not (dossier / "data").exists() and not (dossier / "logs").exists()


def test_generation_puis_refus_d_ecraser_puis_ecrasement(dossier, capsys):
    base = ["--run-date", RUN, "--generer", "--rows", "300", "--defauts", "tous"]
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
