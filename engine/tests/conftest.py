import pytest

from assetfinder.config import load_settings
from assetfinder.core.db import Database


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSETFINDER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ASSETFINDER_TOKEN", "test-token")
    monkeypatch.setenv("ASSETFINDER_PORT", "0")
    return load_settings()


@pytest.fixture
def db(settings):
    database = Database(settings.db_path)
    database.initialize()
    return database