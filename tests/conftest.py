"""Every test gets its own data folder, so nothing touches real saves or settings."""
import pytest

pytest_plugins = ["hearthglyph.testing", "pytester"]   # hearthglyph.testing is also registered by the package


@pytest.fixture(autouse=True)
def _private_data_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path_factory.mktemp("data")))
