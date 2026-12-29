"""Make hearthglyph/bench/weaknesses.json, the published weaknesses `hearthglyph scan` looks versions up in.

    python scripts/make_weaknesses.py                 # downloads about 120 MB to a temporary folder first
    python scripts/make_weaknesses.py --feeds FOLDER  # keep the downloads there, and use what's there already

The records come from the US National Vulnerability Database (through the daily JSON copies kept by Fraunhofer FKIE), and
CISA's Known Exploited Vulnerabilities. Only the products that hearthglyph/bench/services.json can name go in, one line
for each weakness, so that `git diff` shows what's new. .github/workflows/weaknesses.yml runs this every week. Nothing but the standard library is needed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import lzma
import re
import sys
import tempfile
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "hearthglyph" / "bench" / "weaknesses.json"
FEEDS = "https://github.com/fkie-cad/nvd-json-data-feeds/releases/latest/download/CVE-{}.json.xz"
KEV = "https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json"
NOTICE = [
    "This product uses the NVD API but is not endorsed or certified by the NVD.",
    "It was made from NVD and CVE records and changed: chosen, shortened and put in another form. The NVD is not the source of "
    "the result.",
    "Which weaknesses attackers use is from CISA's Known Exploited Vulnerabilities, which is in the public domain (CC0 1.0).",
    "Common Vulnerabilities and Exposures (CVE): Copyright (c) 1999-2026, The MITRE Corporation. CVE is a registered trademark "
    "of The MITRE Corporation.",
    "CVE Usage: MITRE hereby grants you a perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable copyright "
    "license to reproduce, prepare derivative works of, publicly display, publicly perform, sublicense, and distribute Common "
    "Vulnerabilities and Exposures (CVE). Any copy you make for such purposes is authorized provided that you reproduce MITRE's "
    "copyright designation and this license in any such copy.",
    "ALL DOCUMENTS AND THE INFORMATION CONTAINED THEREIN PROVIDED BY MITRE ARE PROVIDED ON AN \"AS IS\" BASIS AND THE CONTRIBUTOR, "
    "THE ORGANIZATION HE/SHE REPRESENTS OR IS SPONSORED BY (IF ANY), THE MITRE CORPORATION, ITS BOARD OF TRUSTEES, OFFICERS, "
    "AGENTS, AND EMPLOYEES, DISCLAIM ALL WARRANTIES, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTY THAT THE USE OF "
    "THE INFORMATION THEREIN WILL NOT INFRINGE ANY RIGHTS OR ANY IMPLIED WARRANTIES OF MERCHANTABILITY OR FITNESS FOR A PARTICULAR "
    "PURPOSE.",
]
# Other names the records have used for a product that services.json names.
ALSO = {
    "beasts:vsftpd": "vsftpd_project:vsftpd", "proftpd_project:proftpd": "proftpd:proftpd", "pureftpd:pureftpd": "pureftpd:pure-ftpd",
    "filezilla:filezilla_server": "filezilla-project:filezilla_server", "university_of_cambridge:exim": "exim:exim",
    "mysql:mysql": "oracle:mysql", "oracle:mysql_server": "oracle:mysql", "nginx:nginx": "f5:nginx", "f5:nginx_open_source": "f5:nginx",
    "redislabs:redis": "redis:redis", "valkey-io:valkey": "lfprojects:valkey", "mortbay:jetty": "eclipse:jetty",
    "microsoft:internet_information_server": "microsoft:internet_information_services",
    "microsoft:iis": "microsoft:internet_information_services", "apple:cups": "openprinting:cups", "cups:cups": "openprinting:cups",
    "easy_software_products:cups": "openprinting:cups", "docker:engine": "docker:docker", "mobyproject:moby": "docker:docker",
    "acme:mini_httpd": "acme:mini-httpd", "benoitc:gunicorn": "gunicorn:gunicorn", "embedthis:goahead_web_server": "embedthis:goahead",
    "elasticsearch:elasticsearch": "elastic:elasticsearch", "miniupnp.free:miniupnpd": "miniupnp_project:miniupnpd",
}
# A record nobody at the NVD has filled in yet names products as their makers do. (maker, product) in small letters.
MAKERS = {
    ("openbsd", "openssh"): "openbsd:openssh", ("mkj", "dropbear"): "dropbear_ssh_project:dropbear_ssh",
    ("https://github.com/mkj/dropbear/", "dropbear"): "dropbear_ssh_project:dropbear_ssh",
    ("dropbear ssh project", "dropbear ssh"): "dropbear_ssh_project:dropbear_ssh", ("libssh", "libssh"): "libssh:libssh",
    ("vsftpd", "vsftpd"): "vsftpd_project:vsftpd", ("proftpd project", "proftpd"): "proftpd:proftpd", ("exim", "exim"): "exim:exim",
    ("mariadb", "mariadb"): "mariadb:mariadb", ("mariadb", "mariadb server"): "mariadb:mariadb", ("mariadb", "server"): "mariadb:mariadb",
    ("oracle corporation", "mysql server"): "oracle:mysql", ("valkey", "valkey"): "lfprojects:valkey", ("valkey-io", "valkey"): "lfprojects:valkey",
    ("redis", "redis"): "redis:redis", ("memcached", "memcached"): "memcached:memcached", ("n/a", "postgresql"): "postgresql:postgresql",
    ("mongodb", "mongodb server"): "mongodb:mongodb", ("mongodb inc", "mongodb server"): "mongodb:mongodb",
    ("f5", "nginx open source"): "f5:nginx", ("apache software foundation", "apache http server"): "apache:http_server",
    ("lighttpd", "lighttpd"): "lighttpd:lighttpd", ("caddyserver", "caddy"): "caddyserver:caddy",
    ("eclipse foundation", "jetty"): "eclipse:jetty", ("eclipse jetty", "jetty"): "eclipse:jetty", ("eclipse foundation", "eclipse jetty"): "eclipse:jetty",
    ("pallets", "werkzeug"): "palletsprojects:werkzeug", ("gunicorn", "gunicorn"): "gunicorn:gunicorn", ("benoitc", "gunicorn"): "gunicorn:gunicorn",
    ("tornadoweb", "tornado"): "tornadoweb:tornado", ("python software foundation", "cpython"): "python:python",
    ("openprinting", "cups"): "openprinting:cups", ("openssl", "openssl"): "openssl:openssl", ("php group", "php"): "php:php",
    ("docker", "docker engine"): "docker:docker", ("home-assistant", "core"): "home-assistant:home-assistant",
    ("home-assistant", "home assistant core"): "home-assistant:home-assistant", ("grafana", "grafana oss"): "grafana:grafana",
    ("grafana", "grafana"): "grafana:grafana", ("pi-hole", "pi-hole"): "pi-hole:pi-hole", ("elastic", "elasticsearch"): "elastic:elasticsearch",
    ("dovecot", "dovecot"): "dovecot:dovecot", ("postfix", "postfix"): "postfix:postfix", ("miniupnp project", "miniupnpd"): "miniupnp_project:miniupnpd",
}
LONGEST = 170                                        # letters of a description


def wanted() -> set[str]:
    book = json.loads((ROOT / "hearthglyph" / "bench" / "services.json").read_text(encoding="utf-8"))
    return {p["cpe"] for p in book["patterns"] if p.get("cpe")}


def number(text: str) -> str:
    """A version as the list writes it, or nothing if it isn't one."""
    text = text.strip().replace("\\", "").lower()
    text = re.sub(r"^v(?=\d)|\+.*$|\.v?20\d{6}.*$|\.x$", "", text).replace(" ", "")
    return text if re.fullmatch(r"\d[\w.\-~]*", text) else ""


def from_cpe(m: dict) -> "tuple[str, str] | None":
    """The range and the edition ("" for all of them) of one line of an NVD configuration."""
    part = re.split(r"(?<!\\):", m["criteria"])
    version, update, target = part[5], part[6], part[10]
    limits = []
    for key, sign in (("versionStartIncluding", ">="), ("versionStartExcluding", ">"), ("versionEndIncluding", "<="), ("versionEndExcluding", "<")):
        if m.get(key):
            n = number(m[key])
            if not n:
                return None
            limits.append(sign + n)
    if not limits:
        if version == "*":
            limits = ["*"]
        else:
            if update not in ("*", "-") and not re.fullmatch(r"v?20\d{6}.*", update):
                version += update if re.match(r"p\d", update) else "-" + update
            limits = [number(version)]
            if not limits[0]:
                return None
    return " ".join(limits), "" if target in ("*", "-") else target.replace("\\", "").replace("_", " ")


def following(text: str) -> str:
    """The first version after all of 8.2.* : 8.3"""
    n = [int(x) for x in re.findall(r"\d+", text)]
    return ".".join(map(str, [*n[:-1], n[-1] + 1])) if n else ""


def from_maker(entry: dict) -> list[str]:
    """The ranges in a record's own list of affected versions."""
    out: list[str] = []
    versions = entry.get("versions") or []
    if not any(v.get("status") == "affected" for v in versions):
        if entry.get("defaultStatus") != "affected":                      # only what's fixed: each is the end of its branch
            return []
        fixed = sorted({number(v.get("version", "")) for v in versions if v.get("status") == "unaffected"} - {""},
                       key=lambda t: [int(x) for x in re.findall(r"\d+", t)])
        for i, f in enumerate(fixed):
            out.append(f"<{f}" if i == 0 else f">={'.'.join(f.split('.')[:2])} <{f}")
        return out
    for v in versions:
        if v.get("status") != "affected":
            continue
        start = v.get("version", "").strip()
        less, most = v.get("lessThan", ""), v.get("lessThanOrEqual", "")
        change = next((c.get("at", "") for c in v.get("changes", []) if c.get("status") == "unaffected"), "")
        if change and number(change):
            less, most = change, ""
        limits = []
        if less or most:
            if number(start) and number(start) != "0":
                limits.append(">=" + number(start))
            end = less or most
            if end.endswith("*"):
                if end.strip("*."):
                    limits.append("<" + following(end))
            elif number(end):
                limits.append(("<=" if most or "+" in end else "<") + number(end))
            else:
                continue
        elif re.match(r"\s*[<>=]", start):                                 # ">= 6.0, < 6.7"
            for sign, n in re.findall(r"(<=|>=|<|>|=)\s*([^\s,<>=]+)", start):
                if not number(n):
                    limits = []
                    break
                limits.append(("" if sign == "=" else sign) + number(n))
            else:
                limits = [x for x in limits if x not in (">=0", ">0")]
        elif re.fullmatch(r"\d[\d.]*\s*-\s*\d[\d.]*", start):                # "8.4.0-8.4.13"
            a, b = re.split(r"\s*-\s*", start)
            limits = [">=" + a, "<=" + b]
        elif re.search(r"\.[x*]$", start):
            limits = [">=" + start[:-2], "<" + following(start[:-2])]
        elif number(start):
            limits = [number(start)]
        if limits:
            out.append(" ".join(limits))
    return out


def sentence(record: dict) -> str:
    text = next((d["value"] for d in record["descriptions"] if d["lang"] == "en"), "")
    text = re.sub(r"^Issue summary: ", "", " ".join(text.split()))
    text = re.sub(r"\brecur[a-z]es\b", "calls itself", text)               # in plain words
    rest = re.sub(r"^[^.]{1,60}? is an? .*?[^.\s]{3,}\.\s+(?=[A-Z])", "", text)    # "Redis is an open source, in-memory database. ..."
    text = rest if len(rest) >= 40 else text
    if len(text) > LONGEST:
        first = re.match(r"(.{40,%d}?[^.\s]{3,}\.)\s+(?=[A-Z])" % LONGEST, text)
        text = first.group(1) if first else text[:LONGEST].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return text


def score(record: dict) -> "tuple[float | None, str]":
    """The score, and the letter for who can use it (see REACH in bench/weaknesses.py)."""
    metrics = record.get("metrics", {})
    for kind in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV40", "cvssMetricV2"):
        rows = sorted(metrics.get(kind, []), key=lambda m: m.get("type") != "Primary")
        if not rows:
            continue
        data = rows[0]["cvssData"]
        v = dict(x.split(":", 1) for x in data["vectorString"].split("/") if ":" in x)
        if v.get("AV") in ("L", "P"):
            reach = "I"
        elif v.get("PR", "N") != "N" or v.get("Au", "N") != "N":
            reach = "L"
        elif v.get("UI", "N") != "N" or rows[0].get("userInteractionRequired"):
            reach = "U"
        else:
            reach = "N"
        return data["baseScore"], reach
    return None, ""


def rows_of(record: dict, want: set[str]) -> dict[str, list]:
    """A record's lines, by product."""
    if record["vulnStatus"] == "Rejected":
        return {}
    ranges: dict[tuple[str, str], list[str]] = {}
    for config in record.get("configurations", []):
        nodes = config["nodes"]
        if any(n.get("negate") for n in nodes) or config.get("negate"):
            continue
        for node in nodes:
            others: list[str] = []
            if config.get("operator") == "AND":
                for other in nodes:
                    if other is not node:
                        for m in other["cpeMatch"]:
                            part = re.split(r"(?<!\\):", m["criteria"])
                            others.append(part[4].replace("\\", "").replace("_", " "))
            for m in node["cpeMatch"]:
                part = re.split(r"(?<!\\):", m["criteria"])
                name = ":".join(part[3:5]).replace("\\", "")
                name = ALSO.get(name, name)
                if name not in want or not m["vulnerable"]:
                    continue
                got = from_cpe(m)
                if got is None or (name == "openprinting:cups" and re.search(r"<=?\d{3}", got[0])):   # Apple's own numbers
                    continue
                only = ", ".join(sorted(set(others) or ({got[1]} if got[1] else set()))[:6])
                kept = ranges.setdefault((name, only), [])
                if got[0] not in kept:
                    kept.append(got[0])
    if not ranges:
        for source in record.get("affected", []):
            for entry in source["affectedData"]:
                name = MAKERS.get((str(entry.get("vendor", "")).lower(), str(entry.get("product", "")).lower()), "")
                if name in want:
                    kept = ranges.setdefault((name, ""), [])
                    kept.extend(r for r in from_maker(entry) if r not in kept)
    if not ranges:
        return {}
    points, reach = score(record)
    disputed = "disputed" if any("disputed" in t["tags"] for t in record.get("cveTags", [])) else ""
    out: dict[str, list] = {}
    for (name, only), kept in ranges.items():
        if kept:
            out.setdefault(name, []).append([record["id"], "*" if "*" in kept else "|".join(kept), points, reach, sentence(record), only, disputed])
    return out


def read_feed(path: Path, want: set[str]) -> tuple[int, str, dict[str, list]]:
    """How many records a feed has, when it was made, and the lines from it."""
    marks = [f":{n}:" for n in want | set(ALSO)] + [f'"product": "{p}"' for _, p in MAKERS]
    mark = re.compile("|".join(map(re.escape, marks)), re.I)
    out: dict[str, list] = {}
    count, made, lines = 0, "", []
    with lzma.open(path, "rt", encoding="utf-8") as f:
        for line in f:                                                     # each record starts and ends four spaces in
            if line.startswith("    {"):
                lines = ["{"]
            elif line.startswith("    }"):
                count += 1
                text = "".join(lines) + "}"
                if mark.search(text.replace("\\\\", "")):
                    for name, rows in rows_of(json.loads(text), want).items():
                        out.setdefault(name, []).extend(rows)
                lines = []
            elif lines:
                lines.append(line)
            elif '"timestamp"' in line:
                made = line.split('"')[3][:10]
    if not count or not made:
        raise SystemExit(f"{path.name} isn't laid out as it used to be: nothing was read from it")
    return count, made, out


def download(url: str, path: Path) -> None:
    print("fetching", path.name)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hearthglyph"}), timeout=120) as r:
        part = path.with_suffix(".part")
        part.write_bytes(r.read())
        part.replace(path)


def build(folder: Path) -> str:
    years = range(1999, dt.date.today().year + 1)
    need = [(FEEDS.format(y), folder / f"CVE-{y}.json.xz") for y in years] + [(KEV, folder / "kev.json")]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda x: download(*x), [(u, p) for u, p in need if not p.exists()]))
    want = wanted()
    products: dict[str, list] = {name: [] for name in sorted(want)}
    total, dates = 0, []
    with ProcessPoolExecutor(4) as pool:
        for count, made, got in pool.map(read_feed, [p for _, p in need[:-1]], [want] * len(years)):
            total += count
            dates.append(made)
            for name, rows in got.items():
                products[name] += rows
    kev = json.loads((folder / "kev.json").read_text(encoding="utf-8"))["vulnerabilities"]
    here = {row[0] for rows in products.values() for row in rows}
    exploited = {k["cveID"]: k["dateAdded"] + ("!" if k["knownRansomwareCampaignUse"] == "Known" else "") for k in kev if k["cveID"] in here}
    out = ["{", '"format": 1,', f'"date": "{min(dates)}",', '"about": "Made by scripts/make_weaknesses.py. A line is: number, versions, score, '
           'who can use it, what it is, only with, disputed.",', '"notice": ' + json.dumps(NOTICE, indent=1) + ",", '"products": {']
    blocks = []
    for name, rows in products.items():
        rows.sort(key=lambda r: ([int(n) for n in r[0][4:].split("-")], r[5]))
        blocks.append(json.dumps(name) + ": [" + ",".join("\n" + json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "]")
    out.append(",\n".join(blocks) + "},")
    out.append('"exploited": {' + ",".join("\n" + json.dumps(k) + ": " + json.dumps(v) for k, v in sorted(exploited.items())) + "}")
    out.append("}")
    text = "\n".join(out) + "\n"
    from hearthglyph.bench.weaknesses import WeaknessList
    known = WeaknessList(json.loads(text))
    print(f"{len(known):,} weaknesses of {total:,}, {len(exploited)} used by attackers, {len(text.encode()):,} bytes, {known.text}")
    for name, rows in products.items():
        if not rows:
            print("nothing for", name)
    return text


def shrunk(old: str, new: str) -> str:
    """Why a new list can't be right, if it has lost much of the old one: a feed that's laid out in a new way, most likely."""
    before, after = (json.loads(t)["products"] for t in (old, new))
    lost = [name for name in before if len(after.get(name, ())) < 0.8 * len(before[name]) - 5]
    a, b = (sum(map(len, p.values())) for p in (before, after))
    if b < 0.95 * a or lost:
        return f"kept the old list: the new one has {b:,} lines, not {a:,}" + (f", and far fewer for {', '.join(lost)}" if lost else "")
    return ""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--feeds", type=Path, metavar="FOLDER", help="where to keep the downloads, and use those already there")
    ap.add_argument("--output", type=Path, default=OUT, help="where to write the list")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        folder = args.feeds or Path(temp)
        folder.mkdir(parents=True, exist_ok=True)
        text = build(folder)
    why = shrunk(args.output.read_text(encoding="utf-8"), text) if args.output.exists() else ""
    if why:
        raise SystemExit(why)
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print("wrote", args.output)


if __name__ == "__main__":
    main()
