"""A compact public suffix list: the endings under which people register names (``com``,
``co.uk``, ``github.io``), so ``shop.example.co.uk`` is seen as ``example.co.uk``.

This is a small, hand-picked list of the suffixes seen most often, not the whole Public Suffix
List (about 10,000 rules). Anything not listed is treated as a one-label suffix, which is right
for most names. For exact results, download https://publicsuffix.org/list/public_suffix_list.dat
and pass it to :func:`load_suffixes`.
"""
from __future__ import annotations

import os
from pathlib import Path

from ..errors import StorageError

__all__ = ["SUFFIXES", "load_suffixes", "split_domain"]

_TWO_PART = """
ac.uk co.uk gov.uk ltd.uk me.uk net.uk nhs.uk org.uk plc.uk police.uk sch.uk
com.au edu.au gov.au id.au net.au org.au asn.au
co.nz govt.nz net.nz org.nz ac.nz school.nz
co.jp ne.jp or.jp ac.jp go.jp gr.jp lg.jp ed.jp
co.kr or.kr ne.kr go.kr ac.kr re.kr
com.cn net.cn org.cn gov.cn edu.cn ac.cn
com.hk net.hk org.hk edu.hk gov.hk
com.tw net.tw org.tw edu.tw gov.tw idv.tw
com.sg net.sg org.sg edu.sg gov.sg
com.my net.my org.my edu.my gov.my
co.id or.id ac.id go.id web.id
co.in net.in org.in firm.in gen.in ind.in ac.in gov.in edu.in nic.in res.in
com.pk net.pk org.pk edu.pk gov.pk
com.br net.br org.br gov.br edu.br art.br blog.br
com.ar net.ar org.ar gob.ar edu.ar
com.mx net.mx org.mx gob.mx edu.mx
com.co net.co org.co gov.co edu.co
com.pe net.pe org.pe gob.pe
com.ve co.ve com.uy com.py com.bo com.ec gob.ec
co.za org.za gov.za ac.za net.za web.za
com.ng gov.ng org.ng edu.ng
co.ke or.ke go.ke ac.ke
com.eg gov.eg edu.eg
co.il org.il ac.il gov.il net.il
com.tr net.tr org.tr gov.tr edu.tr bel.tr
com.sa net.sa org.sa gov.sa edu.sa
com.ua net.ua org.ua gov.ua in.ua kiev.ua
com.ru net.ru org.ru msk.ru spb.ru
com.pl net.pl org.pl gov.pl edu.pl waw.pl
co.at or.at gv.at ac.at
com.es org.es gob.es edu.es nom.es
com.pt gov.pt org.pt edu.pt
com.gr gov.gr edu.gr org.gr
com.vn net.vn org.vn gov.vn edu.vn
co.th in.th ac.th go.th or.th
com.ph net.ph org.ph gov.ph edu.ph
"""

_HOSTING = """
github.io gitlab.io pages.dev workers.dev netlify.app vercel.app web.app firebaseapp.com appspot.com
herokuapp.com azurewebsites.net cloudapp.net blob.core.windows.net azureedge.net trafficmanager.net
cloudfront.net s3.amazonaws.com elasticbeanstalk.com amplifyapp.com
blogspot.com wordpress.com wixsite.com weebly.com squarespace.com webflow.io carrd.co
glitch.me repl.co replit.app onrender.com fly.dev railway.app deno.dev surge.sh
ngrok.io ngrok-free.app ngrok.app trycloudflare.com loca.lt serveo.net
duckdns.org no-ip.org ddns.net hopto.org zapto.org sytes.net myftp.org dynu.net freedns.org
000webhostapp.com sharepoint.com myshopify.com
"""

#: Every multi-label suffix in the compact list.
SUFFIXES: set[str] = set(_TWO_PART.split()) | set(_HOSTING.split())
#: Hosting and dynamic-DNS suffixes: anyone can get a name under them, quickly and for free.
FREE_HOSTING: set[str] = set(_HOSTING.split())


def load_suffixes(path: "str | os.PathLike[str]") -> int:
    """Add the rules from a Public Suffix List file (``public_suffix_list.dat``); returns how many.

    :raises StorageError: if it can't be read
    """
    try:
        text = Path(path).read_text("utf-8")
    except OSError as e:
        raise StorageError(f"couldn't read {path}", cause=e, hint=str(e)) from e
    n = 0
    for line in text.splitlines():
        rule = line.strip().split(" ")[0]
        if not rule or rule.startswith("//") or rule.startswith("!"):
            continue
        rule = rule.lstrip("*.").lower()
        try:
            rule = rule.encode("idna").decode("ascii")
        except UnicodeError:
            pass
        if "." in rule:
            SUFFIXES.add(rule)
            n += 1
    return n


def split_domain(host: str) -> tuple[str, str, str]:
    """``(subdomain, registered name, suffix)`` for an ASCII host name:
    ``shop.example.co.uk`` → ``("shop", "example.co.uk", "co.uk")``."""
    labels = host.lower().rstrip(".").split(".")
    if len(labels) < 2:
        return "", host, ""
    if ".".join(labels) in SUFFIXES:                       # a bare suffix, like co.uk
        return "", host, ".".join(labels)
    suffix_len = 1
    for n in range(len(labels) - 1, 1, -1):              # the longest listed suffix wins
        if ".".join(labels[-n:]) in SUFFIXES:
            suffix_len = n
            break
    if suffix_len >= len(labels):
        return "", host, ".".join(labels)
    suffix = ".".join(labels[-suffix_len:])
    registered = ".".join(labels[-suffix_len - 1:])
    sub = ".".join(labels[:-suffix_len - 1])
    return sub, registered, suffix
