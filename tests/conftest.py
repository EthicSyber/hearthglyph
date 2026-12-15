"""Every test gets its own data folder, so nothing touches real saves or settings."""
import pytest


@pytest.fixture(autouse=True)
def _private_data_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path_factory.mktemp("data")))
