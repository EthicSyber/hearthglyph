"""Email's sender checks read out: SPF, DMARC and DKIM records parsed and weighed, and a whole
domain's mail set-up checked (MX, SPF, DMARC, DKIM, MTA-STS, TLS reporting, BIMI).

::

    spf = parse_spf("v=spf1 include:_spf.google.com ~all")
    spf.terms, spf.problems
    dmarc = parse_dmarc("v=DMARC1; p=none; rua=mailto:dmarc@example.com")
    findings(dmarc)            # [Finding("warn", "p=none: ...")]
    report = check_mail("example.com")          # asks DNS; ask= swaps in your own lookups

Each check gives :class:`Finding` s, ``good``, ``info``, ``warn`` or ``bad``, written for people.
"""
from __future__ import annotations

import base64
import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

__all__ = ["Finding", "Spf", "parse_spf", "spf_findings", "expand_spf", "parse_tags", "Dmarc", "parse_dmarc",
           "dmarc_findings", "Dkim", "parse_dkim", "dkim_findings", "rsa_bits", "MailReport", "check_mail",
           "DKIM_SELECTORS", "MECHANISMS"]

#: Selectors tried when looking for DKIM keys (the ones mail services use most).
DKIM_SELECTORS = ("default", "google", "selector1", "selector2", "k1", "k2", "k3", "s1", "s2", "dkim", "mail",
                  "smtp", "mx", "mandrill", "mxvault", "everlytickey1", "everlytickey2", "fm1", "fm2", "fm3",
                  "protonmail", "protonmail2", "protonmail3", "zoho", "sig1", "key1", "key2", "20230601", "20221208")
#: SPF mechanisms, and whether each costs a DNS lookup.
MECHANISMS = {"all": False, "include": True, "a": True, "mx": True, "ptr": True, "ip4": False, "ip6": False,
              "exists": True}
_LEVELS = ("good", "info", "warn", "bad")


@dataclass
class Finding:
    """One thing a check found: ``level`` is ``good``, ``info``, ``warn`` or ``bad``."""
    level: str
    text: str

    def __str__(self) -> str:
        return {"good": "✔", "info": "·", "warn": "⚠", "bad": "✖"}[self.level] + " " + self.text


# ---------------------------------------------------------------------- SPF
@dataclass
class Spf:
    """An SPF record taken apart: ``terms`` are ``(qualifier, mechanism, value)``, in order;
    ``modifiers`` like ``redirect`` and ``exp``; ``problems`` say what's malformed."""
    text: str
    terms: list[tuple[str, str, str]] = field(default_factory=list)
    modifiers: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def lookups(self) -> int:
        """DNS lookups this record itself costs (includes count one each, not what's in them)."""
        return sum(1 for _q, m, _v in self.terms if MECHANISMS.get(m)) + (1 if "redirect" in self.modifiers else 0)

    @property
    def all(self) -> str | None:
        """The qualifier on ``all`` (``-``, ``~``, ``?`` or ``+``), or None without one."""
        return next((q for q, m, _v in self.terms if m == "all"), None)


def parse_spf(text: str) -> Spf:
    """Take an SPF record apart (it should start ``v=spf1``)."""
    spf = Spf(text)
    parts = text.split()
    if not parts or parts[0].lower() != "v=spf1":
        spf.problems.append("it doesn't start with v=spf1")
        return spf
    for part in parts[1:]:
        m = re.fullmatch(r"([a-zA-Z][\w.-]*)=(.*)", part)
        if m and m.group(1).lower() not in MECHANISMS:
            key = m.group(1).lower()
            if key in spf.modifiers:
                spf.problems.append(f"{key}= is given twice")
            spf.modifiers[key] = m.group(2)
            continue
        q = "+"
        if part[:1] in "+-~?":
            q, part = part[0], part[1:]
        mech, sep, value = part.partition(":")
        if not sep and "/" in mech and mech.split("/")[0].lower() in ("a", "mx"):
            mech, value = mech.split("/", 1)[0], "/" + mech.split("/", 1)[1]
        mech = mech.lower()
        if mech not in MECHANISMS:
            spf.problems.append(f"{part!r} isn't an SPF mechanism")
            continue
        if mech in ("ip4", "ip6"):
            try:
                net = ipaddress.ip_network(value, strict=False)
                if net.version != int(mech[-1]):
                    raise ValueError
            except ValueError:
                spf.problems.append(f"{mech}:{value} isn't a valid IPv{mech[-1]} address or network")
        elif mech in ("include", "exists") and not value:
            spf.problems.append(f"{mech} needs a domain: {mech}:example.com")
        spf.terms.append((q, mech, value))
    return spf


def spf_findings(spf: Spf, records: int = 1) -> list[Finding]:
    """What's good and bad about an SPF record (``records``: how many the domain has)."""
    out: list[Finding] = []
    if records > 1:
        out.append(Finding("bad", f"{records} SPF records: there must be only one, or receivers treat SPF as "
                                  "broken (permerror)"))
    out += [Finding("bad", p) for p in spf.problems]
    if any(p.startswith("it doesn't start") for p in spf.problems):
        return out
    q = spf.all
    if q == "+":
        out.append(Finding("bad", "+all lets anyone in the world send mail as this domain"))
    elif q == "?":
        out.append(Finding("warn", "?all is neutral: mail from anywhere else isn't marked as failing"))
    elif q == "~":
        out.append(Finding("info", "~all soft-fails mail from anywhere else (usually delivered, marked "
                                   "suspicious; DMARC decides)"))
    elif q == "-":
        out.append(Finding("good", "-all: mail from anywhere else fails"))
    elif "redirect" not in spf.modifiers:
        out.append(Finding("warn", "no all at the end, so anything not listed is neutral"))
    if any(m == "ptr" for _q, m, _v in spf.terms):
        out.append(Finding("warn", "ptr is deprecated: slow, unreliable, and some receivers ignore it"))
    if spf.lookups > 10:
        out.append(Finding("bad", f"{spf.lookups} lookups: more than 10 makes SPF fail (permerror)"))
    if not spf.terms and "redirect" not in spf.modifiers and not spf.problems:
        out.append(Finding("info", "it lists no senders"))
    return out


def expand_spf(domain: str, ask: Callable[[str, str], list[str]], depth: int = 0,
               seen: set[str] | None = None) -> dict[str, Any]:
    """Follow an SPF record through its includes and redirect, counting the DNS lookups the
    whole thing costs (more than 10 breaks it) and the ones that find nothing (more than 2 breaks
    it). ``ask(name, type)`` returns the TXT strings (or other answers) for a name.

    Returns ``{"domain", "record", "lookups", "void", "children": [...], "problems"}``."""
    seen = set() if seen is None else seen            # the domains on the way here (a loop if one comes back)
    node: dict[str, Any] = {"domain": domain, "record": None, "lookups": 0, "void": 0, "children": [],
                            "problems": []}
    if domain.lower() in seen:
        node["problems"].append(f"{domain} includes itself (a loop)")
        return node
    seen = seen | {domain.lower()}
    if depth > 10:
        node["problems"].append("includes nest too deep")
        return node
    try:
        txts = [t for t in ask(domain, "TXT") if t.lower().startswith("v=spf1")]
    except Exception as e:                                   # noqa: BLE001 - shown, not raised
        node["problems"].append(f"couldn't look up {domain}: {e}")
        return node
    if not txts:
        node["void"] += 1
        node["problems"].append(f"{domain} has no SPF record")
        return node
    if len(txts) > 1:
        node["problems"].append(f"{domain} has {len(txts)} SPF records")
    spf = parse_spf(txts[0])
    node["record"] = txts[0]
    for q, mech, value in spf.terms:
        if not MECHANISMS.get(mech):
            continue
        node["lookups"] += 1
        if mech == "include":
            child = expand_spf(value, ask, depth + 1, seen)
            node["children"].append(child)
            node["lookups"] += child["lookups"]
            node["void"] += child["void"]
        elif mech in ("a", "mx"):
            target = value.split("/")[0] if value and not value.startswith("/") else domain
            try:
                got = ask(target, "MX" if mech == "mx" else "A")
            except Exception:                                # noqa: BLE001
                got = []
            if not got:
                node["void"] += 1
            if mech == "mx" and len(got) > 10:
                node["problems"].append(f"{target} has {len(got)} MX hosts: SPF looks at only 10")
    if "redirect" in spf.modifiers:
        node["lookups"] += 1
        child = expand_spf(spf.modifiers["redirect"], ask, depth + 1, seen)
        node["children"].append(child)
        node["lookups"] += child["lookups"]
        node["void"] += child["void"]
    return node


# ---------------------------------------------------------------- DMARC
def parse_tags(text: str) -> tuple[dict[str, str], list[str]]:
    """``k=v; k=v`` tags (DMARC, DKIM, MTA-STS...): the tags, and any problems reading them."""
    tags: dict[str, str] = {}
    problems: list[str] = []
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        k, sep, v = part.partition("=")
        if not sep:
            problems.append(f"{part!r} isn't a tag=value pair")
            continue
        k = k.strip().lower()
        if k in tags:
            problems.append(f"{k}= is given twice")
        tags[k] = v.strip()
    return tags, problems


@dataclass
class Dmarc:
    """A DMARC record: its ``tags`` (``p``, ``sp``, ``pct``, ``rua``...) and ``problems``."""
    text: str
    tags: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def policy(self) -> str | None:
        return self.tags.get("p")


DMARC_TAGS = {"v", "p", "sp", "pct", "rua", "ruf", "adkim", "aspf", "fo", "rf", "ri", "np", "t", "psd"}


def parse_dmarc(text: str) -> Dmarc:
    """Take a DMARC record apart (it should start ``v=DMARC1``)."""
    tags, problems = parse_tags(text)
    d = Dmarc(text, tags, problems)
    if not text.strip().lower().replace(" ", "").startswith("v=dmarc1"):
        d.problems.append("it doesn't start with v=DMARC1")
    if "p" not in tags:
        d.problems.append("there's no p= (policy), so receivers ignore the record")
    for k in ("p", "sp", "np"):
        if k in tags and tags[k].lower() not in ("none", "quarantine", "reject"):
            d.problems.append(f"{k}={tags[k]} isn't none, quarantine or reject")
    for k in ("adkim", "aspf"):
        if k in tags and tags[k].lower() not in ("r", "s"):
            d.problems.append(f"{k}={tags[k]} isn't r (relaxed) or s (strict)")
    if "pct" in tags and not (tags["pct"].isdigit() and 0 <= int(tags["pct"]) <= 100):
        d.problems.append(f"pct={tags['pct']} isn't 0 to 100")
    for k in ("rua", "ruf"):
        for uri in (u.strip() for u in tags.get(k, "").split(",") if u.strip()):
            if not re.match(r"(?i)(mailto:[^@\s]+@[^@\s]+|https?://)", uri):
                d.problems.append(f"{k}: {uri!r} isn't a mailto: address")
    for k in sorted(set(tags) - DMARC_TAGS):
        d.problems.append(f"{k}= isn't a DMARC tag")
    return d


def _report_domains(dmarc: Dmarc) -> list[str]:
    out = []
    for k in ("rua", "ruf"):
        for uri in dmarc.tags.get(k, "").split(","):
            m = re.match(r"(?i)\s*mailto:[^@]+@([^!\s]+)", uri)
            if m:
                out.append(m.group(1).lower().rstrip("."))
    return out


def dmarc_findings(dmarc: Dmarc | None, domain: str = "", records: int = 1, inherited: str = "") -> list[Finding]:
    """What's good and bad about a DMARC record (None: there isn't one). ``inherited`` names the
    organisational domain a subdomain's policy came from."""
    if dmarc is None:
        return [Finding("bad", "no DMARC record: nothing tells receivers what to do with mail that fails SPF and "
                               "DKIM, so spoofed mail is usually delivered")]
    out: list[Finding] = []
    if records > 1:
        out.append(Finding("bad", f"{records} DMARC records: there must be only one, or receivers ignore them all"))
    if inherited:
        out.append(Finding("info", f"none of its own: {inherited}'s applies"))
    out += [Finding("bad", p) for p in dmarc.problems]
    p = (dmarc.tags.get("sp") if inherited and "sp" in dmarc.tags else dmarc.policy or "").lower()
    if p == "none":
        out.append(Finding("warn", "p=none only watches: mail that fails is still delivered (fine while you read "
                                   "the reports, then move to quarantine or reject)"))
    elif p == "quarantine":
        out.append(Finding("good", "p=quarantine: mail that fails goes to spam"))
    elif p == "reject":
        out.append(Finding("good", "p=reject: mail that fails is refused"))
    if "pct" in dmarc.tags and dmarc.tags["pct"].isdigit() and int(dmarc.tags["pct"]) < 100 and p != "none":
        out.append(Finding("warn", f"pct={dmarc.tags['pct']}: the policy applies to only {dmarc.tags['pct']}% of "
                                   "failing mail"))
    if not dmarc.tags.get("rua"):
        out.append(Finding("info", "no rua=: you won't get reports of who sends mail as you"))
    org = domain.lower().rstrip(".")
    outside = [d for d in _report_domains(dmarc) if org and d != org and not d.endswith("." + org)]
    if outside:
        out.append(Finding("info", "reports go to " + ", ".join(sorted(set(outside))) +
                           f", which must publish {org}._report._dmarc.<that domain> to accept them"))
    if dmarc.tags.get("sp", "").lower() == "none" and p in ("quarantine", "reject") and not inherited:
        out.append(Finding("warn", "sp=none leaves subdomains unprotected"))
    return out


# ------------------------------------------------------------------ DKIM
@dataclass
class Dkim:
    """A DKIM key record: its ``tags``, the key's type and size, and ``problems``."""
    text: str
    selector: str = ""
    tags: dict[str, str] = field(default_factory=dict)
    key_type: str = "rsa"
    bits: int | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def revoked(self) -> bool:
        return "p" in self.tags and not self.tags["p"]

    @property
    def testing(self) -> bool:
        return "y" in [f.strip() for f in self.tags.get("t", "").split(":")]


def _der(data: bytes, pos: int) -> tuple[int, bytes, int]:
    """One DER element: (tag, contents, where the next starts)."""
    tag = data[pos]
    n = data[pos + 1]
    pos += 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(data[pos:pos + k], "big")
        pos += k
    return tag, data[pos:pos + n], pos + n


def rsa_bits(key: bytes) -> int | None:
    """The size of an RSA public key in bits, from its DER bytes (SubjectPublicKeyInfo or a bare
    PKCS#1 key), or None if it isn't one."""
    try:
        tag, body, _ = _der(key, 0)
        if tag != 0x30:
            return None
        first_tag, first, after = _der(body, 0)
        if first_tag == 0x30:                                # SubjectPublicKeyInfo: algorithm, then a BIT STRING
            bt, bits, _ = _der(body, after)
            if bt != 0x03:
                return None
            tag, body, _ = _der(bits[1:], 0)
            first_tag, first, _ = _der(body, 0)
        if first_tag != 0x02:
            return None
        n = int.from_bytes(first, "big")
        return n.bit_length()
    except (IndexError, ValueError):
        return None


def parse_dkim(text: str, selector: str = "") -> Dkim:
    """Take a DKIM key record apart, and work out how big its key is."""
    tags, problems = parse_tags(text)
    d = Dkim(text, selector, tags, tags.get("k", "rsa").lower(), problems=problems)
    if "v" in tags and tags["v"] != "DKIM1":
        d.problems.append(f"v={tags['v']} should be DKIM1")
    if "p" not in tags:
        d.problems.append("there's no p= (the public key)")
        return d
    if not tags["p"]:
        return d
    try:
        raw = base64.b64decode(tags["p"] + "=" * (-len(tags["p"]) % 4), validate=True)
    except ValueError:
        d.problems.append("p= isn't valid Base64")
        return d
    if d.key_type == "ed25519":
        d.bits = 256 if len(raw) == 32 else None
        if d.bits is None:
            d.problems.append("an Ed25519 key should be 32 bytes")
    elif d.key_type == "rsa":
        d.bits = rsa_bits(raw)
        if d.bits is None:
            d.problems.append("p= isn't an RSA public key")
    else:
        d.problems.append(f"k={d.key_type} isn't rsa or ed25519")
    return d


def dkim_findings(d: Dkim) -> list[Finding]:
    """What's good and bad about a DKIM key."""
    name = f"{d.selector}: " if d.selector else ""
    out = [Finding("bad", name + p) for p in d.problems]
    if d.revoked:
        out.append(Finding("info", name + "revoked (p= is empty): mail signed with it fails"))
    elif d.bits is not None:
        if d.key_type == "ed25519":
            out.append(Finding("good", name + "an Ed25519 key"))
        elif d.bits < 1024:
            out.append(Finding("bad", f"{name}a {d.bits}-bit RSA key is weak enough to be broken; use 2048"))
        elif d.bits < 2048:
            out.append(Finding("warn", f"{name}a {d.bits}-bit RSA key: still accepted, but 2048 is recommended"))
        else:
            out.append(Finding("good", f"{name}a {d.bits}-bit RSA key"))
    if d.testing:
        out.append(Finding("warn", name + "t=y: in testing, so receivers may ignore its signatures"))
    return out


# -------------------------------------------------------------- the lot
@dataclass
class MailReport:
    """A domain's mail set-up: each part's ``records`` and ``findings``, by section (``MX``,
    ``SPF``, ``DMARC``, ``DKIM``, ``MTA-STS``, ``TLS-RPT``, ``BIMI``)."""
    domain: str
    sections: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def findings(self) -> list[Finding]:
        return [f for s in self.sections.values() for f in s["findings"]]

    @property
    def worst(self) -> str:
        levels = [f.level for f in self.findings] or ["good"]
        return max(levels, key=_LEVELS.index)

    def text(self) -> str:
        lines = [f"Mail for {self.domain}"]
        for title, sec in self.sections.items():
            lines.append("")
            lines.append(title)
            lines += [f"  {r}" for r in sec["records"]]
            lines += [f"  {f}" for f in sec["findings"]]
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {"domain": self.domain, "worst": self.worst,
                "sections": {k: {"records": v["records"], "findings": [{"level": f.level, "text": f.text}
                                                                       for f in v["findings"]]}
                             for k, v in self.sections.items()}}


def _txt(answer: Any) -> list[str]:
    return ["".join(r.data["strings"]) for r in answer.records("TXT")]


def check_mail(domain: str, server: str | None = None, selectors: Sequence[str] = (),
               ask: Callable[[str, str], Any] | None = None, timeout: float = 3.0) -> MailReport:
    """Check a domain's mail set-up over DNS. ``selectors`` are DKIM selectors to look for (as
    well as the common ones); ``ask(name, type)`` returns a :class:`~hearthglyph.bench.dns.Answer`
    (tests pass their own)."""
    from concurrent.futures import ThreadPoolExecutor

    from .dns import DnsError, query, to_ascii
    domain = to_ascii(domain).rstrip(".")
    if ask is None:
        def ask(name: str, rtype: str) -> Any:                    # noqa: E306
            return query(name, rtype, server, timeout)
    rep = MailReport(domain)
    wanted = [(domain, "MX"), (domain, "TXT"), (f"_dmarc.{domain}", "TXT"), (f"_mta-sts.{domain}", "TXT"),
              (f"_smtp._tls.{domain}", "TXT"), (f"default._bimi.{domain}", "TXT")]
    sels = list(dict.fromkeys([*selectors, *DKIM_SELECTORS]))
    wanted += [(f"{s}._domainkey.{domain}", "TXT") for s in sels]

    def one(q: tuple[str, str]) -> tuple[tuple[str, str], Any]:
        try:
            return q, ask(*q)
        except DnsError as e:
            return q, e
    with ThreadPoolExecutor(max_workers=12) as pool:
        got = dict(pool.map(one, wanted))

    def txt_of(name: str) -> list[str] | None:
        a = got.get((name, "TXT"))
        return None if a is None or isinstance(a, Exception) else _txt(a)

    # MX
    mx = got[(domain, "MX")]
    sec: dict[str, Any] = {"records": [], "findings": []}
    if isinstance(mx, Exception):
        sec["findings"].append(Finding("warn", f"couldn't look up MX: {mx}"))
    else:
        recs = sorted(mx.records("MX"), key=lambda r: r.data["preference"])
        sec["records"] = [r.text for r in recs]
        if mx.rcode == "NXDOMAIN":
            sec["findings"].append(Finding("bad", f"{domain} doesn't exist"))
        elif any(r.data["exchange"] == "." for r in recs):
            sec["findings"].append(Finding("info", "a null MX: this domain says it receives no mail"))
        elif not recs:
            sec["findings"].append(Finding("warn", "no MX records: mail is sent to the domain's own address, if any"))
        else:
            sec["findings"].append(Finding("good", f"{len(recs)} mail server{'s' if len(recs) != 1 else ''}"))
    rep.sections["MX"] = sec
    # SPF
    sec = {"records": [], "findings": []}
    txts = txt_of(domain)
    spfs = [t for t in txts or [] if t.lower().startswith("v=spf1")]
    sec["records"] = spfs
    if txts is None:
        sec["findings"].append(Finding("warn", "couldn't look up its TXT records"))
    elif not spfs:
        sec["findings"].append(Finding("bad", "no SPF record: anyone can claim to send its mail"))
    else:
        spf = parse_spf(spfs[0])
        sec["findings"] += spf_findings(spf, len(spfs))

        def ask_txt(name: str, rtype: str) -> list[str]:
            a = ask(name, rtype)
            return _txt(a) if rtype == "TXT" else [r.text for r in a.records(rtype)]
        tree = expand_spf(domain, ask_txt)
        sec["tree"] = tree
        if tree["lookups"] > 10 and spf.lookups <= 10:
            sec["findings"].append(Finding("bad", f"{tree['lookups']} lookups counting its includes: more than 10 "
                                                  "makes SPF fail (permerror)"))
        elif tree["lookups"]:
            sec["findings"].append(Finding("info" if tree["lookups"] <= 8 else "warn",
                                           f"{tree['lookups']} of the 10 lookups SPF allows, counting includes"))
        if tree["void"] > 2:
            sec["findings"].append(Finding("bad", f"{tree['void']} lookups find nothing: more than 2 makes SPF fail"))
        for child in tree["children"]:
            for p in child["problems"]:
                sec["findings"].append(Finding("warn", p))
    rep.sections["SPF"] = sec
    # DMARC (a subdomain falls back to its organisational domain's)
    sec = {"records": [], "findings": []}
    dm = [t for t in txt_of(f"_dmarc.{domain}") or [] if t.lower().replace(" ", "").startswith("v=dmarc1")]
    inherited = ""
    if not dm:
        from .suffixes import split_domain
        org = split_domain(domain)[1] if domain.count(".") > 1 else ""
        if org and org != domain:
            try:
                found = [t for t in _txt(ask(f"_dmarc.{org}", "TXT")) if t.lower().replace(" ", "").startswith("v=dmarc1")]
            except DnsError:
                found = []
            if found:
                dm, inherited = found, org
    sec["records"] = dm
    sec["findings"] = dmarc_findings(parse_dmarc(dm[0]) if dm else None, inherited or domain, len(dm), inherited)
    rep.sections["DMARC"] = sec
    # DKIM
    sec = {"records": [], "findings": []}
    for s in sels:
        keys = [t for t in txt_of(f"{s}._domainkey.{domain}") or [] if "p=" in t]
        for k in keys[:1]:
            d = parse_dkim(k, s)
            sec["records"].append(f"{s}: " + (k if len(k) < 70 else k[:67] + "…"))
            sec["findings"] += dkim_findings(d)
    if not sec["records"]:
        sec["findings"].append(Finding("info", f"no keys under the {len(sels)} usual selectors (DKIM keys can "
                                               "only be found by name; a signed message's header gives it)"))
    rep.sections["DKIM"] = sec
    # MTA-STS, TLS reporting and BIMI
    for title, name, prefix, missing, present in (
            ("MTA-STS", f"_mta-sts.{domain}", "v=stsv1", "no MTA-STS: senders may deliver mail unencrypted if "
             "someone in between strips TLS", "MTA-STS is set up (the policy itself is at "
             f"https://mta-sts.{domain}/.well-known/mta-sts.txt)"),
            ("TLS-RPT", f"_smtp._tls.{domain}", "v=tlsrptv1", "no TLS reporting: you won't hear when encrypted "
             "delivery fails", "TLS failures are reported"),
            ("BIMI", f"default._bimi.{domain}", "v=bimi1", "no BIMI logo (optional: a brand logo shown beside "
             "mail that passes DMARC)", "a BIMI logo is published")):
        txts = [t for t in txt_of(name) or [] if t.lower().replace(" ", "").startswith(prefix)]
        found_tags = parse_tags(txts[0])[0] if txts else {}
        fs: list[Finding] = []
        if txts:
            fs.append(Finding("good", present))
            if title == "TLS-RPT" and "rua" not in found_tags:
                fs.append(Finding("warn", "no rua= to send reports to"))
        elif missing:
            fs.append(Finding("info", missing))
        rep.sections[title] = {"records": txts, "findings": fs}
    return rep
