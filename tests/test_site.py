"""The website (scripts/make_site.py): its Markdown, that it builds with every link going
somewhere, and that every demo on the play page runs in the bridge the browser uses."""
import importlib.util
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location("make_site", ROOT / "scripts" / "make_site.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["make_site"] = mod                                 # (dataclasses look the module up)
    spec.loader.exec_module(mod)
    return mod


site = load()


def md(text, link=None):
    m = site.Markdown(link)
    return m.render(textwrap.dedent(text)), m


def test_headings_get_githubs_anchors():
    out, m = md("""\
        # Title
        ## Engine: first person (sectors)
        ## 0.14: worlds and minds
        ## Again
        ## Again
        ### `Kind` and *more*
        """)
    assert [h.id for h in m.headings] == ["title", "engine-first-person-sectors", "014-worlds-and-minds", "again",
                                          "again-1", "kind-and-more"]
    assert '<h2 id="again-1">' in out and "<code>Kind</code> and <em>more</em>" in out


def test_blocks():
    out, _ = md("""\
        Some *text* with `code <here>`, **bold** and a_name_with_underscores.
        A second line.

        - one
        - two
          - nested `x`
        - three

        1. first
        2. second

        > quoted **words**

        ```python
        if a < b:
            print("<hi>")
        ```

        | Key | What |
        |---|---|
        | `a \\| b` | a [link](other.md#part) |

        ---
        <!-- a comment -->
        """, link=lambda url, image: "LINK:" + url)
    assert "<em>text</em>" in out and "<code>code &lt;here&gt;</code>" in out and "<strong>bold</strong>" in out
    assert "a_name_with_underscores" in out                       # no emphasis inside words
    assert "<ul><li>one</li><li>two<ul><li>nested <code>x</code></li></ul></li><li>three</li></ul>" in out
    assert "<ol><li>first</li><li>second</li></ol>" in out
    assert "<blockquote><p>quoted <strong>words</strong></p></blockquote>" in out
    assert 'class="language-python"' in out and "if a &lt; b:\n    print(&quot;&lt;hi&gt;&quot;)" in out
    assert "<code>a | b</code>" in out and 'href="LINK:other.md#part"' in out
    assert "<hr>" in out and "comment" not in out


def test_html_in_the_docs_is_shown_not_run():
    out, _ = md("A <factory> and <script>alert(1)</script> and ![a <b>](x.png)")
    assert "<script>" not in out and "&lt;factory&gt;" in out and 'alt="a &lt;b&gt;"' in out


def test_links_between_docs_become_links_between_pages(tmp_path):
    s = site.Site(tmp_path / "out")
    fix = s.linker("docs/ENGINE.md", "docs/engine.html")
    assert fix("API.md#engine-the-game-loop", False) == "../api.html#engine-the-game-loop"
    assert fix("tutorials/18-platformer.md", False) == "tutorials/18-platformer.html"
    assert fix("images/climb.gif", True) == "../assets/images/climb.gif"
    assert fix("../examples/t18_lanterns.py", False) == f"{site.GITHUB}/blob/main/examples/t18_lanterns.py"
    assert fix("#a-heading", False) == "#a-heading" and fix("https://x.org/", False) == "https://x.org/"
    tut = s.linker("docs/tutorials/23-roguelike.md", "docs/tutorials/23-roguelike.html")
    assert tut("../ENGINE.md#a-roguelike", False) == "../engine.html#a-roguelike"
    assert tut("../../README.md", False) == "../../index.html"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("site") / "_site"
    s = site.Site(out)
    s.build()
    return s, out


def test_the_site_builds_with_every_page(built):
    s, out = built
    assert not s.missing, s.missing                               # every link in the docs goes somewhere
    for page in ["index.html", "play.html", "api.html", "404.html", "docs/index.html", "docs/engine.html",
                 "docs/changelog.html", "docs/contributing.html", "docs/tutorials/index.html",
                 "docs/tutorials/23-roguelike.html", "security/index.html", "security/siem.html", "play/bridge.py",
                 "assets/themes.css", "assets/site.js", "assets/play.js", "assets/search.json", ".nojekyll"]:
        assert (out / page).exists(), page
    for t in site.TOPICS:
        assert (out / f"{t.id}.html").exists()
    tutorials = sorted((ROOT / "docs" / "tutorials").glob("[0-9]*.md"))
    assert len(list((out / "docs" / "tutorials").glob("[0-9]*.html"))) == len(tutorials)


def test_every_link_and_picture_on_the_site_resolves(built):
    _, out = built
    for page in out.rglob("*.html"):
        if page.name == "404.html":                                # links from the site's address
            continue
        text = page.read_text(encoding="utf-8")
        for attr, url in re.findall(r'(href|src)="([^"]+)"', text):
            if url.startswith(("http://", "https://", "#", "mailto:", "data:")):
                continue
            target = (page.parent / url.split("#")[0].split("?")[0]).resolve()
            if target.suffix == ".gif" and not (ROOT / "docs" / "images" / target.name).exists():
                continue                                           # the sdist leaves the GIFs out
            assert target.exists(), f"{page.relative_to(out)}: {attr}={url}"


def test_themes_search_and_api(built):
    from hearthglyph.term.theme import THEMES
    _, out = built
    css = (out / "assets" / "themes.css").read_text(encoding="utf-8")
    for name in THEMES:
        assert f'[data-theme="{name}"]' in css and f'[data-swatch="{name}"]' in css
    assert "--accent:#ff8c42" in css                               # ember's own accent
    index_page = (out / "index.html").read_text(encoding="utf-8")
    for file in ("icon-128.png", "banner-wide.jpg"):                # Kindle in each theme's colours
        assert f'data-brand="{file}"' in index_page
        for name in THEMES:
            if name != "ember":
                assert (out / "assets" / "images" / "brand" / "themes" / name / file).exists(), (name, file)
    assert "themes/" in (out / "assets" / "site.js").read_text(encoding="utf-8")
    assert 'class="kindle"' in index_page and ".links .kindle" in (out / "assets" / "site.css").read_text(encoding="utf-8")
    assert 'class="icon-btn pypi" href="https://pypi.org/project/hearthglyph/"' in index_page and "pypi-flame" in index_page
    assert "python.svg" not in index_page and "pymark" not in (out / "assets" / "site.css").read_text(encoding="utf-8")
    assert ".theme-pick > .icon-btn { color: var(--accent); }" in (out / "assets" / "site.css").read_text(encoding="utf-8")
    index = json.loads((out / "assets" / "search.json").read_text(encoding="utf-8"))
    assert any(e["u"].startswith("api.html#") for e in index) and any(e["h"] == "The game engine" for e in index)
    api = (out / "api.html").read_text(encoding="utf-8")
    sections = re.findall(r'<section data-name="', api)
    assert len(sections) == len(re.findall(r"^## (?!Contents)", (ROOT / "docs" / "API.md").read_text(encoding="utf-8"), re.M))
    assert 'data-api-filter' in api and "<article data-name=" in api
    play = (out / "play.html").read_text(encoding="utf-8")
    cfg = json.loads(re.search(r"window\.HG_PLAY = (\{.*?\});</script>", play, re.S).group(1))
    assert [d["id"] for d in cfg["demos"]] == [d[0] for d in site.DEMOS] and cfg["wheel"] is None


def test_assets_carry_a_hash_of_what_they_hold(built):
    # A deploy that changes a file changes its address, so browsers don't keep the old one.
    import hashlib
    _, out = built
    play = (out / "play.html").read_text(encoding="utf-8")
    for name in ("assets/site.css", "assets/themes.css", "assets/site.js", "assets/play.js"):
        stamp = hashlib.sha1((out / name).read_bytes()).hexdigest()[:10]
        assert f"{name}?v={stamp}" in play, name
    cfg = json.loads(re.search(r"window\.HG_PLAY = (\{.*?\});</script>", play, re.S).group(1))
    stamp = hashlib.sha1((out / "play" / "bridge.py").read_bytes()).hexdigest()[:10]
    assert cfg["bridge"] == f"play/bridge.py?v={stamp}"
    deep = (out / "docs" / "tutorials" / "23-roguelike.html").read_text(encoding="utf-8")
    assert '"../../assets/site.css?v=' in deep


def test_every_demo_and_example_runs_in_the_browsers_bridge():
    """The bridge stops threads (Pyodide has none), so this runs in its own process."""
    code = textwrap.dedent(f"""
        import sys
        sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / 'site' / 'play')!r}, {str(ROOT / 'scripts')!r}]
        import bridge
        from make_site import DEMOS, EXAMPLES
        for d in DEMOS:
            if not d[1]:
                continue
            title = bridge.start(d[1], 100, 30)
            first = bridge.step(1 / 30)
            assert first and "<span" in first, d[0]
            for k in ("down", "right", "space", "tab"):
                bridge.key(k)
            bridge.mouse(10, 5, "left", "press")
            bridge.mouse(10, 5, "left", "release")
            bridge.paste("hi")
            for _ in range(8):
                bridge.step(1 / 30)
            assert title and bridge.size() == (100, 30), d[0]
        for name, src in EXAMPLES:
            bridge.run_code(src, 80, 24)
            for k in ("+", "down", "enter"):
                bridge.key(k)
            for _ in range(5):
                bridge.step(1 / 30)
            assert bridge.running(), name
        try:
            bridge.run_code("x = 1", 80, 24)
        except ValueError as e:
            assert "App(" in str(e)
        else:
            raise AssertionError("code without an App should say so")
        bridge.start("title", 100, 30)                              # the menu opens what it can, and comes back
        bridge.step(0.1)
        menu = bridge._app.scene
        for what, opens in (("weather", "WeatherScene"), ("decode", "DecodeScene"), ("scan", "Dialog")):
            menu.choose(what)
            bridge.key("enter")
            for _ in range(4):
                bridge.step(0.1)
            assert type(bridge._app.scene).__name__ == opens, what
            bridge._app.quit() if opens != "Dialog" else bridge.key("enter")
            bridge.step(0.1)
            assert bridge.running() and bridge._app.scene is menu and menu.menu.current.value == what
        bridge.key("q")
        assert bridge.step(0.1) != "" or not bridge.running()
        bridge.step(0.1)
        assert not bridge.running()
        bridge.start("realm", 100, 30)                              # resting the pointer chooses nothing
        bridge.step(0.1)
        bridge.mouse(50, 15, "none", "move")
        bridge.key("enter")
        for _ in range(4):
            bridge.step(0.1)
        assert bridge.running() and type(bridge._app.scene).__name__ == "ExploreScene"
        for dt in (-549755814.0, float("nan"), float("inf"), None, "x", 1e9):   # a clock that jumps
            bridge.step(dt)
        assert bridge.running()
        assert bridge._steady(-1) == 0 and bridge._steady(float("nan")) == 0 and bridge._steady(9) == 0.25
        bridge.start("chase", 80, 24)
        bridge.theme("cyber")
        bridge.key("not a key spec at all+")                   # ignored, not raised
        bridge.stop()
        assert bridge.step(0.1) is None and not bridge.running()
        print("ok")
    """)
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8", timeout=300,
                         env={**__import__("os").environ, "HEARTHGLYPH_SOUND": "0"})
    assert run.returncode == 0 and run.stdout.strip().endswith("ok"), run.stderr[-3000:]
