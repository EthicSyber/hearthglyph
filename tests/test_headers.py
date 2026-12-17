"""The headers workbench: reading the route, the checks, the identities and the warning signs."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from hearthglyph.bench.dns import Answer, Message, Record
from hearthglyph.bench.headers import (HeaderError, analyse, network_findings, parse_auth_results, parse_received)
from hearthglyph.term import App

NOW = datetime(2026, 12, 16, 18, 0, tzinfo=timezone.utc)

PHISH = """\
Delivered-To: alex@example.com
Received: by 2002:a05:6a10:1234 with SMTP id abc123; Wed, 16 Dec 2026 09:14:07 -0800 (PST)
Authentication-Results: mx.example.com;
       dkim=none;
       spf=softfail (example.com: domain of billing@paypa1-secure.top does not designate 203.0.113.9 as permitted sender) smtp.mailfrom=billing@paypa1-secure.top;
       dmarc=fail (p=NONE sp=NONE dis=NONE) header.from=paypa1-secure.top
Received: from mail.paypa1-secure.top (unknown [203.0.113.9])
        by mx.example.com with ESMTP id x9si123
        for <alex@example.com>; Wed, 16 Dec 2026 09:14:05 -0800 (PST)
Received: from [192.168.1.20] (helo=localhost)
        by mail.paypa1-secure.top with esmtpa (Exim 4.96); Wed, 16 Dec 2026 17:13:58 +0000
From: "service@paypal.com" <billing@paypa1-secure.top>
Reply-To: paypal.resolution.center@gmail.com
To: alex@example.com
Subject: =?UTF-8?Q?Urgent=3A_your_account_is_suspended?=
Date: Wed, 16 Dec 2026 17:13:50 +0000
Message-ID: <20261216171350.1234@localhost>
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="b1"

--b1
Content-Type: text/html; charset=utf-8

<p>Please <a href="http://198.51.100.7/paypal.com/login.php">https://www.paypal.com/signin</a> now.</p>
--b1
Content-Type: application/octet-stream; name="invoice.pdf.exe"
Content-Disposition: attachment; filename="invoice.pdf.exe"
Content-Transfer-Encoding: base64

TVqQAAMAAAAEAAAA//8AALgAAAA=
--b1--
"""

GOOD = """\
Received: from mail-sor-f41.google.com (mail-sor-f41.google.com. [209.85.220.41])
        by mx.example.com with SMTPS id t3sor1;
        Wed, 16 Dec 2026 08:01:02 -0800 (PST)
        (version=TLS1_3 cipher=TLS_AES_256_GCM_SHA384 bits=256/256)
Authentication-Results: mx.example.com;
       dkim=pass header.i=@github.com header.s=pf2023 header.b=AbCd;
       spf=pass (example.com: domain of noreply@github.com designates 192.30.252.201 as permitted sender) smtp.mailfrom=noreply@github.com;
       dmarc=pass (p=REJECT sp=REJECT dis=NONE) header.from=github.com
DKIM-Signature: v=1; a=rsa-sha256; c=relaxed/relaxed; d=github.com; s=pf2023;
        h=from:to:subject:date; bh=xyz=; b=abc=
Received: from github.com (hubbernetes-node-1.ac4-iad.github.net [10.52.1.2])
        by smtp.github.com (Postfix) with ESMTPA id 4F1;
        Wed, 16 Dec 2026 08:01:01 -0800 (PST)
From: GitHub <noreply@github.com>
To: alex@example.com
Subject: [GitHub] A new SSH key was added
Date: Wed, 16 Dec 2026 08:01:00 -0800
Message-ID: <abc@github.com>
"""


def _headers(**extra: str) -> str:
    """A plain, signed, passing message, with headers changed or added."""
    base = {"From": "Alex <alex@shop.test>", "To": "sam@example.com", "Subject": "Lunch?",
            "Date": "Wed, 16 Dec 2026 12:00:00 +0000", "Message-ID": "<1@shop.test>",
            "Authentication-Results": "mx.example.com; spf=pass smtp.mailfrom=shop.test; dkim=pass header.d=shop.test; "
                                      "dmarc=pass header.from=shop.test",
            "DKIM-Signature": "v=1; a=rsa-sha256; d=shop.test; s=s1; h=from:subject; bh=x; b=y"}
    base.update(extra)
    return "".join(f"{k}: {v}\n" for k, v in base.items() if v is not None) + "\n"


def _ids(a) -> set[str]:
    return {s.id for s in a.signs}


# ------------------------------------------------------------------ Received
@pytest.mark.parametrize("value, expect", [
    ("from mail-sor-f41.google.com (mail-sor-f41.google.com. [209.85.220.41]) by mx.google.com with SMTPS id t3; "
     "Wed, 16 Dec 2026 08:01:02 -0800 (PST)",
     {"from_host": "mail-sor-f41.google.com", "from_rdns": "mail-sor-f41.google.com.", "from_ip": "209.85.220.41",
      "by_host": "mx.google.com", "protocol": "SMTPS", "tls": True}),
    ("from mail.example.net (mail.example.net [198.51.100.4]) by mx.test (Postfix) with ESMTPS id 4XyZ "
     "for <a@b.test>; Tue, 15 Dec 2026 10:00:00 +0000 (UTC)",
     {"by_host": "mx.test", "protocol": "ESMTPS", "recipient": "a@b.test", "id": "4XyZ", "tls": True}),
    ("from [192.168.1.20] (helo=localhost) by smtp.test with esmtpa (Exim 4.96); Wed, 16 Dec 2026 17:13:58 +0000",
     {"from_host": "192.168.1.20", "from_ip": "192.168.1.20", "protocol": "esmtpa", "tls": False}),
    ("from host.test (unknown [IPv6:2001:db8::25]) by mx.test with ESMTP; Wed, 16 Dec 2026 17:13:58 +0000",
     {"from_ip": "2001:db8::25", "from_rdns": ""}),
    ("by 2002:a05:6a10:1234 with SMTP id abc123; Wed, 16 Dec 2026 09:14:07 -0800 (PST)",
     {"from_host": "", "by_host": "2002:a05:6a10:1234", "protocol": "SMTP"}),
])
def test_reading_received_headers(value, expect):
    h = parse_received(value)
    for k, v in expect.items():
        got = getattr(h, k)
        assert (got.rstrip(".") if isinstance(got, str) else got) == (v.rstrip(".") if isinstance(v, str) else v), k
    assert h.date is not None and h.date.tzinfo is not None


def test_a_received_header_with_no_date():
    assert parse_received("from a.test by b.test with SMTP").date is None


# ------------------------------------------------------------ the checks
def test_reading_authentication_results():
    rs = parse_auth_results("mx.google.com; dkim=pass header.i=@x.test header.s=s1 header.b=\"AbC\"; "
                            "spf=pass (google.com: domain of a@x.test designates 1.2.3.4 as permitted sender; "
                            "client-ip=1.2.3.4) smtp.mailfrom=a@x.test; dmarc=pass (p=REJECT) header.from=x.test")
    assert [(r.server, r.method, r.result) for r in rs] == [("mx.google.com", "dkim", "pass"),
                                                             ("mx.google.com", "spf", "pass"),
                                                             ("mx.google.com", "dmarc", "pass")]
    assert rs[0].props == {"header.i": "@x.test", "header.s": "s1", "header.b": "AbC"}
    assert "client-ip=1.2.3.4" in rs[1].comment and rs[2].comment == "p=REJECT"
    arc = parse_auth_results("i=1; mx.microsoft.com 1; spf=fail smtp.mailfrom=x.test")
    assert arc[0].server == "mx.microsoft.com" and arc[0].result == "fail"
    assert parse_auth_results("mx.test; none") == []
    ms = parse_auth_results("spf=pass (sender IP is 198.51.100.20) smtp.mailfrom=vendor.test; dkim=pass "
                            "(signature was verified) header.d=vendor.test;dmarc=pass action=none "
                            "header.from=vendor.test;compauth=pass reason=100")
    assert [(r.server, r.method, r.result) for r in ms] == [("", "spf", "pass"), ("", "dkim", "pass"),
                                                             ("", "dmarc", "pass"), ("", "compauth", "pass")]
    hop = parse_received("from mail.vendor.test (198.51.100.20) by BN1.mail.protection.outlook.com (10.13.2.110) "
                         "with Microsoft SMTP Server (version=TLS1_2, cipher=X) id 15.20.6; Wed, 16 Dec 2026 15:02:10 +0000")
    assert (hop.protocol, hop.tls, hop.from_ip) == ("SMTP", True, "198.51.100.20")


# ----------------------------------------------------------- whole messages
def test_a_phish():
    a = analyse(PHISH, own=["example.com"], now=NOW)
    assert a.verdict == "suspicious" and a.score == 100
    assert a.subject == "Urgent: your account is suspended" and a.from_addr == "billing@paypa1-secure.top"
    assert _ids(a) >= {"lookalike_sender", "display_address", "display_brand", "dmarc_fail", "spf_softfail",
                       "dkim_none", "reply_elsewhere", "double_extension", "link_mismatch", "lure_subject"}
    assert [h.by_host for h in a.hops] == ["mail.paypa1-secure.top", "mx.example.com", "2002:a05:6a10:1234"]
    assert [h.delay for h in a.hops] == [None, 7.0, 2.0] and a.total_delay == 9.0
    assert a.attachments == [{"name": "invoice.pdf.exe", "type": "application/octet-stream", "size": 20}]
    assert a.links == [("http://198.51.100.7/paypal.com/login.php", "https://www.paypal.com/signin")]
    assert any("Message-ID comes from localhost" in n for n in a.notes)
    text = a.text()
    assert "SUSPICIOUS  100/100" in text and "Route (3 hops)" in text and "+35" in text
    assert json.loads(json.dumps(a.to_dict()))["signs"][0]["id"]


def test_a_real_notification():
    a = analyse(GOOD, now=NOW)
    assert a.signs == [] and a.verdict == "looks ordinary"
    assert a.hops[-1].tls and a.hops[-1].from_ip == "209.85.220.41"
    assert a.result("dmarc").result == "pass" and a.dkim_signatures[0]["d"] == "github.com"
    assert "Nothing stands out." in a.text()


def test_headers_only_or_bytes_or_nothing():
    assert analyse(_headers().encode("utf-8"), now=NOW).from_addr == "alex@shop.test"
    assert not analyse(_headers(), now=NOW).has_body
    with pytest.raises(HeaderError, match="no email headers"):
        analyse("Hello there, how are you?")
    with pytest.raises(HeaderError):
        analyse("")


# ----------------------------------------------------------- one sign at a time
@pytest.mark.parametrize("extra, sign", [
    ({"From": '"PayPal Support" <help@shop.test>'}, "display_brand"),
    ({"From": '"accounts@bank.test" <x@shop.test>'}, "display_address"),
    ({"From": "Billing <billing@micr0soft.com>"}, "lookalike_sender"),
    ({"From": "Help <help@xn--pypal-4ve.com>"}, "unicode_sender"),
    ({"From": "Account Security Team <secure.team.2026@gmail.com>"}, "free_mail_business"),
    ({"Reply-To": "someone.else@gmail.com"}, "reply_elsewhere"),
    ({"Authentication-Results": "mx.test; spf=fail smtp.mailfrom=shop.test; dkim=pass; dmarc=pass"}, "spf_fail"),
    ({"Authentication-Results": "mx.test; spf=pass; dkim=fail; dmarc=pass"}, "dkim_fail"),
    ({"Authentication-Results": "mx.test; spf=neutral; dkim=none"}, "unauthenticated"),
    ({"DKIM-Signature": "v=1; d=bulkmailer.test; s=k1; h=from; bh=x; b=y",
      "Authentication-Results": "mx.test; spf=pass; dkim=pass header.d=bulkmailer.test"}, "dkim_unaligned"),
    ({"DKIM-Signature": "v=1; d=shop.test; s=s1; l=200; h=from; bh=x; b=y"}, "dkim_length"),
    ({"Date": "Wed, 23 Dec 2026 12:00:00 +0000"}, "future_date"),
    ({"From": None}, "no_sender"),
])
def test_signs(extra, sign):
    assert sign in _ids(analyse(_headers(**extra), own=["mybank.test"], now=NOW))


def test_own_domains_count_most():
    a = analyse(_headers(From="IT <it@rnybank.test>"), own=["mybank.test"], now=NOW)
    sign = next(s for s in a.signs if s.id == "lookalike_sender")
    assert sign.weight == 45 and "mybank.test" in sign.detail


def test_a_business_name_from_its_own_domain_is_fine():
    assert analyse(_headers(From="PayPal <service@paypal.com>", **{
        "Authentication-Results": "mx.test; spf=pass; dkim=pass header.d=paypal.com; dmarc=pass",
        "DKIM-Signature": "v=1; d=paypal.com; s=pp; h=from; bh=x; b=y"}), now=NOW).signs == []


def test_bounces_through_a_mailing_service_are_only_a_note():
    a = analyse(_headers(**{"Return-Path": "<bounce-123@mailer.test>"}), now=NOW)
    assert a.signs == [] and any("bounces go to mailer.test" in n for n in a.notes)


def test_stale_dates_and_hops_out_of_order():
    old = _headers(Date="Wed, 9 Dec 2026 12:00:00 +0000",
                   Received="from a.test (a.test [198.51.100.1]) by b.test with ESMTPS; Wed, 16 Dec 2026 12:00:00 +0000")
    assert "stale_date" in _ids(analyse(old, now=NOW))
    skew = ("Received: from b.test by c.test with SMTP; Wed, 16 Dec 2026 10:00:00 +0000\n"
            "Received: from a.test by b.test with SMTP; Wed, 16 Dec 2026 12:00:00 +0000\n") + _headers()
    assert any("before the one before it" in n for n in analyse(skew, now=NOW).notes)


def test_attachments_and_links():
    msg = (_headers(**{"MIME-Version": "1.0", "Content-Type": 'multipart/mixed; boundary="x"'}).rstrip("\n") + "\n\n"
           "--x\nContent-Type: text/plain\n\nSee http://bit.ly/abc and https://shop.test/menu\n"
           "--x\nContent-Type: application/vnd.ms-excel.sheet.macroEnabled.12\n"
           "Content-Disposition: attachment; filename=\"q4.xlsm\"\n\nxx\n"
           "--x\nContent-Type: text/html\nContent-Disposition: attachment; filename=\"Login.html\"\n\n<form></form>\n"
           "--x\nContent-Type: application/x-msdownload\nContent-Disposition: attachment; filename=\"setup.exe\"\n\nMZ\n"
           "--x--\n")
    a = analyse(msg, now=NOW)
    assert [x["name"] for x in a.attachments] == ["q4.xlsm", "Login.html", "setup.exe"]
    assert _ids(a) >= {"macro_attached", "html_attached", "program_attached"}
    assert [u for u, _ in a.links] == ["http://bit.ly/abc", "https://shop.test/menu"]


# ------------------------------------------------------------------ DNS
def _answer(name, txts):
    m = Message(qr=True, answers=[Record(name, "TXT", 60, {"strings": [t]}) for t in txts])
    return Answer(name, "TXT", "test", m, 1.0)


def test_checking_the_sender_over_dns():
    import base64
    key = base64.b64encode(bytes.fromhex("30819f300d06092a864886f70d010101050003818d0030818902818100" + "c3" * 128
                                         + "0203010001")).decode()
    zone = {"_dmarc.shop.test": ["v=DMARC1; p=none"], "s1._domainkey.shop.test": [f"v=DKIM1; k=rsa; p={key}"]}
    found = network_findings(analyse(_headers(), now=NOW), ask=lambda n, t: _answer(n, zone.get(n, [])))
    texts = [str(f) for f in found]
    assert any("shop.test: p=none only watches" in t for t in texts)
    assert any("shop.test s1: a 1024-bit RSA key" in t for t in texts)
    missing = network_findings(analyse(_headers(), now=NOW), ask=lambda n, t: _answer(n, []))
    assert any("no DMARC record" in str(f) for f in missing) and any("publishes no key for selector s1" in str(f)
                                                                     for f in missing)


# ------------------------------------------------------------------ screen
def test_the_screen():
    from hearthglyph.bench.headers_ui import HeadersScene
    sc = HeadersScene(checker=lambda a: [])
    app = App(sc, headless=(110, 34))
    assert "Show original" in app.step()
    sc.editor.text = PHISH
    app.feed("ctrl+r")
    shot = app.step()
    assert "SUSPICIOUS" in shot and "Urgent: your account is suspended" in shot and "invoice.pdf.exe" in shot
    app.feed("tab")
    assert "mail.paypa1-secure.top [203.0.113.9]" in app.step()
    app.feed("tab")
    assert "dmarc=fail" in app.step()
    app.feed("tab", "tab")
    shot = app.step()
    assert "Attachments" in shot and "hxxp[://]198[.]51[.]100[.]7" in shot
    app.feed("e")
    app.step()
    assert sc.editing
    app.feed("escape")
    app.step()
    assert not sc.editing


def test_the_screen_checks_the_sender_when_asked():
    from hearthglyph.bench.headers_ui import HeadersScene
    from hearthglyph.bench.mailauth import Finding
    sc = HeadersScene(GOOD, checker=lambda a: [Finding("good", f"{a.from_domain}: p=reject")])
    app = App(sc, headless=(110, 34))
    app.step()
    app.feed("ctrl+n")
    app.step()
    app.feed("enter")                                          # yes, check
    app.step()
    assert app.wait_until(lambda: sc.net is not None, 5)
    assert "github.com: p=reject" in app.step()


def test_the_screen_says_when_its_not_an_email():
    from hearthglyph.bench.headers_ui import HeadersScene
    sc = HeadersScene()
    app = App(sc, headless=(100, 20))
    sc.editor.text = "just some words"
    app.feed("ctrl+r")
    assert "no email headers" in app.step()


# ------------------------------------------------------------- command line
def test_the_command_line(tmp_path, capsys):
    from hearthglyph.__main__ import main
    (tmp_path / "phish.eml").write_text(PHISH, "utf-8")
    (tmp_path / "good.eml").write_text(GOOD, "utf-8")
    assert main(["headers", str(tmp_path / "good.eml")]) == 0
    assert "LOOKS ORDINARY" in capsys.readouterr().out
    assert main(["headers", str(tmp_path / "phish.eml"), "--format", "json", "--own", "example.com"]) == 1
    assert json.loads(capsys.readouterr().out)["verdict"] == "suspicious"
    with pytest.raises(SystemExit):
        main(["headers", str(tmp_path / "missing.eml")])
