"""Where detection rules come from when you name none: hearthglyph's own, the published ones once you've fetched them, and those of yours that you keep.

::

    rules = load_rules()                                    # hearthglyph's own, and those that were fetched
    got = fetch_rules()                                     # the latest published ones, kept for the next time
    print(got.count, "rules, published", got.date)

hearthglyph's own are a few, about what matters on any computer and that its logs have without turning anything on. The published ones are Sigma's: thousands of
people have written them. They're fetched from https://github.com/SigmaHQ/sigma only when you ask, as one file, and nobody learns what you look for. They're
under the Detection Rule License 1.1 (https://github.com/SigmaHQ/Detection-Rule-License), which asks that whoever wrote a rule is named with what it finds.
"""
from __future__ import annotations

import io
import re
import time as _time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .sigma import RuleFiles, SigmaError, SigmaRule, parse_rules, read_rules

__all__ = ["load_rules", "keep_rules", "kept_rules", "forget_rules", "kept_folder", "rule_text", "rules_stamp", "fetch_rules", "fetched_rules", "RuleSet", "RULE_SETS", "RULES_URL", "OWN_RULES"]

#: Where :func:`fetch_rules` gets them, with the name of the file after it.
RULES_URL = "https://github.com/SigmaHQ/sigma/releases/latest/download/"
#: The sets that are published, by what to call them: the file, and what's in it, as its makers say.
RULE_SETS = {"core": ("sigma_core.zip", "serious, and seldom wrong: the set to start with"),
             "core+": ("sigma_core%2B.zip", "less serious ones too"),
             "core++": ("sigma_core%2B%2B.zip", "and those that are still being tried out"),
             "all": ("sigma_all_rules.zip", "everything, for looking around with: many false alarms")}
#: hearthglyph's own rules.
OWN_RULES = Path(__file__).with_name("own_rules.yml")
_MOST = 50_000_000                                                     # bytes of a set
_FEWEST = 50                                                           # rules in one that's whole
_OLD_DAYS = 60


@dataclass
class RuleSet:
    """Published rules that were fetched: which set (``name``), the ``date`` they were published, how many there are that can be read (``count``), the file
    they're in (``path``), and whether they're ``new``: other than what was there."""
    name: str
    path: Path
    date: str = ""
    count: int = 0
    new: bool = False
    age: int = 0                                                       # days since they were fetched

    @property
    def text(self) -> str:
        """In a line."""
        old = f": fetched {self.age} days ago, so there may be newer ones" if self.age > _OLD_DAYS else ""
        return (f"{self.count:,} of " if self.count else "") + f"Sigma's published rules, the {self.name} set" + (f" of {self.date}" if self.date else "") + old


def _folder(create: bool = False) -> Path:
    from ..term.store import data_dir
    return data_dir("hearthglyph", create=create)


def _date(f: "str | Path | io.BytesIO") -> str:
    """When a set was published, as it says itself."""
    try:
        with zipfile.ZipFile(f) as z:
            m = re.search(r"Release Date: *(\d{4}-\d\d-\d\d)", z.open("version.txt").read(2000).decode("utf-8", "replace"))
            return m[1] if m else ""
    except (OSError, KeyError, ValueError, RuntimeError, zipfile.BadZipFile):
        return ""


def fetched_rules() -> RuleSet | None:
    """The published rules that have been fetched, or None if none were."""
    there = []
    for name in RULE_SETS:
        path = _folder() / f"sigma-{name}.zip"
        try:
            there.append((path.stat().st_mtime, name, path))
        except OSError:                                                # there's none, or it was just replaced by another set
            continue
    if not there:
        return None
    when, name, path = max(there)
    return RuleSet(name, path, _date(path), age=max(0, int((_time.time() - when) / 86400)))


def _download(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hearthglyph"}), timeout=60) as r:
        if not r.url.startswith("https://"):
            raise ValueError("it isn't sent over https")
        return r.read(_MOST + 1)


def fetch_rules(name: str = "core", get: "Callable[[str], bytes] | None" = None) -> RuleSet:
    """Get the latest published rules, and keep them for the next time. What was fetched before is only let go of once they're there and can be read.

    :param name: one of :data:`RULE_SETS`
    :param get: what downloads them (tests pass their own)
    :raises SigmaError: they couldn't be fetched, or aren't rules
    """
    if name not in RULE_SETS:
        raise SigmaError(f"there's no set of rules called {name}", hint=f"there are {', '.join(RULE_SETS)}")
    try:
        data = (get or _download)(RULES_URL + RULE_SETS[name][0])
    except (OSError, ValueError) as e:
        raise SigmaError(f"couldn't fetch the rules: {getattr(e, 'reason', None) or e}") from e
    if len(data) > _MOST:
        raise SigmaError("couldn't fetch the rules: the file is far too big")
    from ..term.store import _replace
    folder = _folder(create=True)
    path, part = folder / f"sigma-{name}.zip", folder / f"sigma-{name}.part.zip"
    try:
        same = path.is_file() and path.read_bytes() == data
        part.write_bytes(data)
        try:
            count = len(read_rules([part]).rules)
        except SigmaError as e:
            raise SigmaError(f"what came back isn't a set of rules: {e.message.partition(': ')[2] or e.message}") from None
        if count < _FEWEST:
            raise SigmaError(f"what came back has only {count} rules in it, so the ones from before are kept")
        _replace(part, path)
        for other in RULE_SETS:
            if other != name:
                (folder / f"sigma-{other}.zip").unlink(missing_ok=True)
    except OSError as e:
        raise SigmaError(f"couldn't save the rules: {e.strerror or e}") from e
    finally:
        part.unlink(missing_ok=True)
    return RuleSet(name, path, _date(path), count, not same)


# ------------------------------------------------------------------- your own, kept
def kept_folder() -> Path:
    """Where the rules of your own are that are used from now on, in files called something.yml. It may not be there yet."""
    return _folder() / "rules"


def _kept_files() -> list[Path]:
    try:
        return sorted(p for p in kept_folder().iterdir() if p.suffix.lower() in (".yml", ".yaml") and not p.name.startswith("."))
    except OSError:
        return []


def _file_name(title: str) -> str:
    return re.sub(r"[^\w-]+", "-", title.lower()).strip("-")[:80] or "rule"


def keep_rules(text: str) -> Path:
    """Keep a file of rules, so that they're used from now on, by a collector that's running too. One whose first rule has the same title is replaced.

    :returns: where it's kept
    :raises SigmaError: a rule in it can't be used
    """
    from ..term.store import atomic_write
    rules, bad = parse_rules(text)
    if bad:
        raise SigmaError(f"{bad[0][0]} can't be used: {bad[0][1]}")
    path = kept_folder() / f"{_file_name(rules[0].title)}.yml"
    atomic_write(path, text)
    return path


def kept_rules() -> tuple[list[SigmaRule], list[str]]:
    """The rules of your own that are kept, and what's wrong with those that can't be used."""
    files = _kept_files()
    if not files:
        return [], []
    got = read_rules([kept_folder()])
    return got.rules, [*got.problems, *(f"{title}: {why}" for title, why, _ in got.not_used)]


def forget_rules(name: str) -> Path:
    """Don't keep a file of rules any more. The alerts they gave stay.

    :param name: the title of a rule in it, or the file's name
    :raises SigmaError: there's none with that name
    """
    path = next((Path(r.path) for r in kept_rules()[0] if r.title.lower() == name.lower()), None) or next((p for p in _kept_files() if name.lower() in (p.name.lower(), p.stem.lower())), None)
    if path is None:
        raise SigmaError(f"there's no rule called {name} that's kept", hint="hearthglyph detect --kept-rules lists them")
    try:
        path.unlink()
    except OSError as e:
        raise SigmaError(f"can't delete {path}: {e.strerror or e}") from None
    return path


def rule_text(rule: SigmaRule) -> str:
    """A rule as it's written in its file, with the rules in there that it goes by, if it's about several events. Comments are there too.

    :raises SigmaError: it isn't from a file, or it's not there any more
    """
    from .sigma import _rule_files
    from .tryrule import _documents, _says
    path = Path(rule.path)
    pack = next((p for p in path.parents if p.suffix.lower() == ".zip" and p.is_file()), None)
    try:
        text = None
        for p, read in _rule_files(pack or path) if rule.path else ():
            if p == path:
                text = read().decode("utf-8-sig")
                break
        if text is None:
            raise SigmaError("this rule isn't in a file", hint="those for lists of known bad things are made from the list")
        lines = text.replace("\r\n", "\n").split("\n")
    except (OSError, UnicodeDecodeError) as e:
        raise SigmaError(f"can't read {path}: {getattr(e, 'strerror', '') or e}") from None
    there = [(where, _says(lines, where)) for where in _documents(lines)]
    at = next((n for n, (_, doc) in enumerate(there) if str(doc.get("title") or doc.get("name") or "").strip() == rule.title and str(doc.get("id") or "") == rule.id), None)
    if at is None:
        raise SigmaError(f"{rule.title} isn't in {path} any more")
    wanted, todo = {at}, [at]
    while todo:
        more = there[todo.pop()][1].get("correlation")
        names = more.get("rules") if isinstance(more, dict) else None
        for name in [names] if isinstance(names, str) else names or []:
            for n, (_, doc) in enumerate(there):
                if n not in wanted and name in (doc.get("name"), doc.get("id")):
                    wanted.add(n)
                    todo.append(n)
    parts = ["\n".join(lines[a:b]).strip("\n").removeprefix("---").lstrip("\n") for n, ((a, b), _) in enumerate(there) if n in wanted]
    return "\n---\n".join(parts) + "\n"


def load_rules(paths: "Iterable[str | Path]" = ()) -> RuleFiles:
    """The rules to use: those in files, folders and .zip files, or without any, hearthglyph's own, those that were fetched and those of yours that are kept.

    :param paths: as for :func:`~hearthglyph.bench.sigma.read_rules`. ``own``, ``fetched`` and ``kept`` stand for those three, and ``known`` for the lists of
        known bad things that are kept here (:mod:`hearthglyph.bench.knownbad`), if nothing there has that name. Without any, those are used too
    :raises SigmaError: something that's named can't be read, or nothing has been fetched
    """
    from .knownbad import bad_rules
    names = [str(x) for x in paths]
    fetched = fetched_rules()
    usual = not names
    if usual:
        names = [*(["kept"] if _kept_files() else []), "own", *(["fetched"] if fetched is not None else [])]       # yours first: one with the same id takes the other's place
    listed = usual or "known" in names and not Path("known").exists()
    some: list[Path] = []
    notes: list[str] = []
    for x in names:
        if x == "own" and (usual or not Path(x).exists()):
            some.append(OWN_RULES)
        elif x == "fetched" and (usual or not Path(x).exists()):
            if fetched is None:
                raise SigmaError("no rules have been fetched", hint="hearthglyph detect --update fetches them")
            some.append(fetched.path)
            notes.append("with " + fetched.text)
        elif x == "kept" and (usual or not Path(x).exists()):
            if not _kept_files():
                raise SigmaError("no rules of yours are kept", hint="hearthglyph detectedit writes one, and detect --keep-rule FILE keeps it")
            some.append(kept_folder())
        elif x == "known" and listed:
            continue
        else:
            some.append(Path(x))
    if usual and fetched is None:
        notes.append("only hearthglyph's own few rules: hearthglyph detect --update fetches Sigma's published ones, over a thousand")
    try:
        got = read_rules(some) if some else RuleFiles()
    except SigmaError as e:
        if not usual or fetched is None or str(fetched.path) not in e.message:
            raise
        got = read_rules([*([kept_folder()] if _kept_files() else []), OWN_RULES])        # a damaged file isn't a reason to have none
        notes = ["the rules that were fetched can't be read, so only hearthglyph's own are used: --update fetches them again"]
    if listed:
        got.rules = [*got.rules, *bad_rules(problems=got.problems)]
        if not usual and not some and not got.rules:
            raise SigmaError("there are no lists of known bad addresses, names or files", hint="hearthglyph detect --fetch-list drop fetches one")
    got.notes = notes
    return got


def rules_stamp(paths: "Iterable[str | Path]" = ()) -> object:
    """Something that's different once the rules :func:`load_rules` would read have changed: it only looks at the files' names, sizes and times.

    :param paths: as for :func:`load_rules`
    """
    fetched = fetched_rules()
    from .knownbad import _stamp
    out: list[object] = []
    names = [str(x) for x in paths] or ["fetched", "known", "kept"]
    for x in names:
        path = Path(x).expanduser()
        if x == "known" and not path.exists():
            out += _stamp()
            continue
        if x == "kept" and not path.exists():
            path = kept_folder()
        if x in ("own", "fetched") and not path.exists():
            if x == "own" or fetched is None:
                continue
            path = fetched.path
        for p in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if p == path or p.suffix.lower() in (".yml", ".yaml"):
                try:
                    st = p.stat()
                except OSError:
                    continue
                out.append((str(p), st.st_size, st.st_mtime_ns))
    return tuple(out)
