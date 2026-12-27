"""Every test gets its own data folder, so tests never touch your real saves or settings."""
import pytest

pytest_plugins = ["hearthglyph.testing"]      # the pilot and snapshot fixtures


@pytest.fixture(autouse=True)
def _private_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
