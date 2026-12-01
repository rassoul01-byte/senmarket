import logging

import pytest


@pytest.fixture
def dossier(monkeypatch, tmp_path):
    """Données et journaux dans un dossier temporaire : les tests ne touchent jamais à data/."""
    monkeypatch.setenv("SENMARKET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SENMARKET_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("SENMARKET_REPORTS_DIR", str(tmp_path / "reports"))
    yield tmp_path
    for h in list(logging.getLogger().handlers):
        logging.getLogger().removeHandler(h)
        h.close()
