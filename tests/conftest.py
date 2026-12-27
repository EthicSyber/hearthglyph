"""Every test gets its own data folder, so nothing touches real saves or settings."""
import pytest

pytest_plugins = ["hearthglyph.testing", "pytester"]   # hearthglyph.testing is also registered by the package


@pytest.fixture(autouse=True)
def _private_data_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path_factory.mktemp("data")))


@pytest.fixture(autouse=True)
def _full_motion():
    """Reduced motion is process-wide: every test starts and ends without it."""
    from hearthglyph.term.motion import set_reduce_motion
    set_reduce_motion(False)
    yield
    set_reduce_motion(False)


@pytest.fixture(autouse=True)
def _no_adventure_content():
    """An adventure's own items and monsters are added to the game's: none outlives its test."""
    yield
    from hearthglyph.realm.content import unregister_content
    unregister_content()


@pytest.fixture(autouse=True)
def _words_as_written():
    """The language on screen is process-wide: every test starts and ends in the words as written."""
    from hearthglyph.term.words import use_words
    use_words("", {})
    yield
    use_words("", {})
