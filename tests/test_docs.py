"""The docs stay true: generated pages are current, links resolve, versions agree."""
import re
import subprocess
import sys
from pathlib import Path

import hearthglyph

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "README.md", ROOT / "CHANGELOG.md", *sorted((ROOT / "docs").rglob("*.md"))]
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)|!\[[^\]]*\]\(([^)\s]+)\)")


def slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    text = re.sub(r"[`*_]|<[^>]+>", "", heading).strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(page: Path) -> set[str]:
    found, seen = set(), {}
    in_code = False
    for line in page.read_text("utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and line.startswith("#"):
            base = slug(line.lstrip("#"))
            n = seen.get(base, 0)
            seen[base] = n + 1
            found.add(base if n == 0 else f"{base}-{n}")
    return found


def links(page: Path):
    in_code = False
    for line in page.read_text("utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        for m in LINK.finditer(re.sub(r"`[^`]*`", "", line)):
            yield m.group(1) or m.group(2)


def test_generated_docs_are_current():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_reference.py"), "--check"],
                       capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr


def test_generated_docs_dont_depend_on_terminal_width():
    import os
    for cols in ("40", "200"):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_reference.py"), "--check"],
                           capture_output=True, text=True, encoding="utf-8", cwd=ROOT, env={**os.environ, "COLUMNS": cols})
        assert r.returncode == 0, f"COLUMNS={cols}: " + r.stdout + r.stderr


def test_relative_links_and_anchors_resolve():
    problems = []
    gifs_shipped = any((ROOT / "docs" / "images").glob("*.gif"))   # the sdist leaves them out
    for page in PAGES:
        for target in links(page):
            if re.match(r"[a-z]+:", target) or (target.endswith(".gif") and not gifs_shipped):
                continue
            path, _, anchor = target.partition("#")
            dest = (page.parent / path).resolve() if path else page
            if not dest.exists():
                problems.append(f"{page.relative_to(ROOT)}: missing {target}")
            elif anchor and dest.suffix == ".md" and anchor not in anchors(dest):
                problems.append(f"{page.relative_to(ROOT)}: no heading for #{anchor} in {dest.name}")
    assert not problems, "\n".join(problems)


def test_version_matches_pyproject():
    text = (ROOT / "pyproject.toml").read_text("utf-8")
    version = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M).group(1)
    assert version == hearthglyph.__version__
    assert f"## [{version}]" in (ROOT / "CHANGELOG.md").read_text("utf-8")



def test_summary_fits_pypi():
    """PyPI refuses an upload whose summary (the description in pyproject.toml) is over 512
    characters or spans lines; 0.9.0's first upload was refused for exactly that."""
    text = (ROOT / "pyproject.toml").read_text("utf-8")
    summary = re.search(r'^description\s*=\s*"([^"\n]*)"\s*$', text, re.M)
    assert summary, "description must be one line in double quotes"
    assert len(summary.group(1)) <= 512, f"description is {len(summary.group(1))} characters; PyPI allows 512"


def test_every_program_that_is_run_for_its_text_names_an_encoding():
    """Left out, it's a different one on each computer, and CI only notices the calls that its tests happen to reach."""
    import ast
    missing = []
    for top in ("hearthglyph", "examples", "scripts", "tests"):
        for path in sorted((ROOT / top).rglob("*.py")):
            for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(call, ast.Call) and getattr(call.func, "attr", "") in ("run", "Popen", "check_output"):
                    given = {k.arg: k.value for k in call.keywords}
                    if any(getattr(given.get(k), "value", False) for k in ("text", "universal_newlines")) and "encoding" not in given:
                        missing.append(f"{path.relative_to(ROOT)}:{call.lineno}")
    assert not missing
