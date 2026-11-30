import pytest

from senmarket import chemins


def test_partition_raw_contient_la_date():
    assert chemins.partition_raw("2026-10-29").name == "date=2026-10-29"


@pytest.mark.parametrize("mauvaise", ["29-10-2026", "2026/10/29", "2026-13-40", ""])
def test_date_invalide_leve_une_erreur(mauvaise):
    with pytest.raises(ValueError, match="run-date invalide|month|day|Invalid"):
        chemins.partition_raw(mauvaise)


def test_trois_partitions_distinctes():
    d = "2026-10-29"
    assert len({chemins.partition_raw(d), chemins.partition_processed(d), chemins.partition_rejected(d)}) == 3
