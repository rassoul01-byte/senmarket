import pandas as pd
import pytest

from senmarket import mesures


@pytest.fixture
def df():
    return pd.DataFrame({"id": ["A", "B", "C"], "n": [1, 2, 3],
                         "date_commande": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-03"])})


def test_comparer_quatre_formats_et_meme_nombre_de_lignes(tmp_path, df):
    res = mesures.comparer(df, tmp_path, "t", repetitions=2)
    assert list(res["format"]) == list(mesures.FORMATS)
    assert (res["lignes_lues"] == 3).all() and (res["taille_mo"] > 0).all()
    assert res.loc[res["format"] == "csv", "temps_rel_csv"].iloc[0] == pytest.approx(1.0)


def test_la_date_n_est_typee_que_par_parquet(tmp_path, df):
    t = mesures.types_par_format(df, tmp_path, "t", "date_commande").set_index("format")["dtype"]
    assert t["csv"] in ("object", "str", "string")  # le CSV ne porte aucun type : texte
    assert t["parquet"].startswith("datetime64")  # Parquet conserve le type


def test_lecture_par_morceaux_identique_a_la_lecture_complete(tmp_path, df):
    chemins = mesures.exporter(df, tmp_path, "t")
    pd.testing.assert_frame_equal(mesures.lire_par_morceaux(chemins["csv"], taille=2), pd.read_csv(chemins["csv"]))


def test_erreurs_claires(tmp_path, df):
    with pytest.raises(ValueError, match="format inconnu"):
        mesures.lire("xml", tmp_path / "x")
    with pytest.raises(ValueError, match="repetitions"):
        mesures.chronometrer("csv", mesures.exporter(df, tmp_path, "t")["csv"], repetitions=0)
    with pytest.raises(ValueError, match="taille"):
        mesures.lire_par_morceaux(tmp_path / "x.csv", taille=0)
