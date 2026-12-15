"""hearthglyph url: taking URLs apart, undoing disguises, lookalikes, warning signs, reports, the
screens and the command line. Everything is offline."""
from __future__ import annotations

import csv
import io
import json

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import suffixes
from hearthglyph.bench.suffixes import load_suffixes, split_domain
from hearthglyph.bench.url import (WELL_KNOWN, UrlError, assess, assess_many, defang, extract_urls, lookalike,
                                   parse_ip, refang, report_csv, report_json, report_markdown, skeleton)
from hearthglyph.bench.url_ui import UrlListScene, UrlScene, own_domains, save_own_domains
from hearthglyph.term import App, Store


def ids(url, **kw):
    return {s.id for s in assess(url, **kw).signs}


# ------------------------------------------------------------------ the pieces
def test_defang_and_refang():
    assert defang("https://a.b.example.com/x.y?q=1") == "hxxps[://]a[.]b[.]example[.]com/x.y?q=1"
    assert defang("javascript:alert(document.cookie)") == "javascript[:]alert(document.cookie)"
    for fanged in ["hxxps[://]a[.]b(.)c[dot]com/x", "hxxps://a[.]b[.]c.com/x", "https[:]//a.b{.}c.com/x",
                   "hXXps://a.b.c[.]com/x", "h**ps://a.b.c.com/x"]:
        assert refang(fanged) == "https://a.b.c.com/x", fanged
    url = "https://user@shop.example.co.uk:8443/a.b?x=1#top"
    assert refang(defang(url)) == url


def test_finding_urls_in_text():
    text = ("Please log in at hxxps://evil[.]com/a, or https://ok.example.org/b. Also paypal-secure.com/login "
            "and hxxp[://]x[.]ru/p (thanks). Duplicate: https://ok.example.org/b")
    assert extract_urls(text) == ["hxxps://evil[.]com/a", "https://ok.example.org/b", "paypal-secure.com/login",
                                  "hxxp[://]x[.]ru/p"]
    assert extract_urls("nothing to see") == []


@pytest.mark.parametrize("host,want", [
    ("192.168.1.1", ("192.168.1.1", False)), ("3232235777", ("192.168.1.1", True)),
    ("0xC0A80101", ("192.168.1.1", True)), ("0300.0250.1.1", ("192.168.1.1", True)),
    ("0xc0.0xa8.1.1", ("192.168.1.1", True)), ("127.1", ("127.0.0.1", True)), ("10.1.258", ("10.1.1.2", True)),
    ("[::1]", ("::1", False)), ("999.1.1.1", None), ("example.com", None), ("4294967296", None), ("1..2", None),
])
def test_ip_addresses_in_every_disguise(host, want):
    assert parse_ip(host) == want


def test_split_domain_and_the_suffix_list(tmp_path, monkeypatch):
    assert split_domain("shop.example.co.uk") == ("shop", "example.co.uk", "co.uk")
    assert split_domain("a.b.example.com") == ("a.b", "example.com", "com")
    assert split_domain("ethicsyber.github.io") == ("", "ethicsyber.github.io", "github.io")
    assert split_domain("localhost") == ("", "localhost", "")
    assert split_domain("co.uk") == ("", "co.uk", "co.uk")
    monkeypatch.setattr(suffixes, "SUFFIXES", set(suffixes.SUFFIXES))
    assert split_domain("x.example.kawasaki.jp")[1] == "kawasaki.jp"
    psl = tmp_path / "psl.dat"
    psl.write_text("// comment\ncom\n*.kawasaki.jp\n!city.kawasaki.jp\nexample.jp\n公司.cn\n", "utf-8")
    assert load_suffixes(psl) == 3
    assert split_domain("x.example.kawasaki.jp") == ("x", "example.kawasaki.jp", "kawasaki.jp")
    with pytest.raises(Exception):
        load_suffixes(tmp_path / "missing.dat")


def test_skeletons_and_lookalikes():
    assert skeleton("pаypa1") == "paypal" and skeleton("rnicrosoft") == "microsoft" and skeleton("gооgle") == "google"
    assert skeleton("café") == "cafe"
    cases = {"paypa1.com": "look-alike", "gooogle.com": "one letter", "micorsoft.com": "one letter",
             "paypal.co": "same name", "paypal-secure.com": "other words", "xn--pple-43d.com": "look-alike"}
    for domain, words in cases.items():
        host = domain.encode().decode() if not domain.startswith("xn--") else "аpple.com"
        found = lookalike(host, WELL_KNOWN)
        assert found and words in found[1], (domain, found)
    for real in ("paypal.com", "www.paypal.com", "google.com", "mail.google.com", "example.org", "x.com"):
        assert lookalike(real, WELL_KNOWN) is None, real
    assert lookalike("contoso-portal.com", ["contoso.com"])[0] == "contoso.com"


# ------------------------------------------------------------------ assessments
@pytest.mark.parametrize("url", [
    "https://www.google.com/search?q=hearthglyph", "https://github.com/EthicSyber/hearthglyph",
    "https://login.microsoftonline.com/common/oauth2/v2.0/authorize", "https://accounts.google.com/signin",
    "https://www.bbc.co.uk/news", "https://en.wikipedia.org/wiki/URL", "https://docs.python.org/3/library/",
    "https://ethicsyber.github.io/", "https://cdn.example.co.uk:8443/a", "https://www.paypal.com/signin",
])
def test_ordinary_sites_stay_ordinary(url):
    a = assess(url)
    assert a.verdict == "looks ordinary" and a.score < 20, [str(s) for s in a.signs]


@pytest.mark.parametrize("url,expect", [
    ("http://3232235777/admin", {"ip_host", "disguised_ip", "not_https"}),
    ("https://www.amazon.com@evil.example/signin", {"userinfo", "userinfo_brand"}),
    ("https://xn--pple-43d.com/", {"unicode_host", "mixed_scripts", "lookalike"}),
    ("https://micorsoft.com/office365", {"lookalike"}),
    ("https://secure-login.microsoft.com.verify-account.duckdns.org/owa/",
     {"brand_in_subdomain", "free_hosting", "lure_words"}),
    ("https://bit.ly/3xYzAbC", {"shortener"}),
    ("https://example.com/files/invoice.pdf.exe", {"double_extension"}),
    ("https://example.com/setup.msi", {"program_download"}),
    ("javascript:alert(1)", {"script_scheme"}),
    ("data:text/html;base64,PGgxPkhpPC9oMT4=", {"script_scheme", "data_html"}),
    ("https://a.b.c.d.e.example.com/", {"many_subdomains"}),
    ("https://example.com:2083/", {"odd_port"}),
    ("https://invoice.zip/", {"odd_tld"}),
    ("https://kq3x9zv7bw2tq8.com/", {"random_name"}),
    ("https://my-very-long-hyphen-name.com/", {"hyphens"}),
    ("https://%65%76%69%6c.com/", {"encoded_host"}),
    ("https://example.com/a?next=https%3A%2F%2Fevil.example%2F", {"redirect"}),
    ("https://example.com/%2541%2542", {"layered_encoding"}),
    ("https://example.com/" + "a" * 220, {"long_url"}),
    ("hxxps://paypa1.com.account-verify[.]top/login?next=https%3A%2F%2Fevil.example",
     {"brand_in_subdomain", "odd_tld", "redirect", "lure_words"}),
])
def test_warning_signs(url, expect):
    got = ids(url)
    assert expect <= got, got


def test_scores_verdicts_and_details():
    a = assess("hxxps://paypa1.com.account-verify[.]top/login?next=https%3A%2F%2Fevil.example%2Fsteal")
    assert a.verdict == "suspicious" and a.score >= 50 and a.domain == "account-verify.top"
    assert a.nested == ["https://evil.example/steal"] and "defanged" in a.notes[0]
    assert a.query == [("next", "https://evil.example/steal")]
    assert assess("https://example.com/?u=" + "aHR0cHM6Ly9oaWRkZW4uZXhhbXBsZS9wYXRo").nested == \
        ["https://hidden.example/path"]                                  # a Base64-wrapped address
    a = assess("example.org/page")
    assert a.url == "http://example.org/page" and any("assumed" in n for n in a.notes)
    a = assess("http://10.0.0.5/")
    assert any("private address" in n for n in a.notes)
    assert any("this computer itself" in n for n in assess("http://127.0.0.1/").notes)
    assert any("documentation" in n for n in assess("http://203.0.113.9/").notes)
    assert not any("address" in n for n in assess("http://8.8.8.8/").notes)
    assert assess("https://example.com/").score == 0
    a = assess("https://x.example/?" + "&".join(f"k{i}=v" for i in range(80)))
    assert a.score <= 100 and a.verdict in ("looks ordinary", "worth a closer look")
    assert "lure_words" not in ids("https://example.com/login")         # a sign-in page on its own is fine
    assert any("sign-in or payment words" in n for n in assess("https://example.com/login").notes)


def test_your_own_domains_count_most():
    assert "lookalike_own" in ids("https://contoso-login.com", own=["contoso.com"])
    assert assess("https://contoso-login.com", own=["contoso.com"]).score >= 45
    assert ids("https://mail.contoso.com/", own=["contoso.com"]) == set()
    assert "brand_in_subdomain" in ids("https://contoso.sign-in.example/", own=["contoso.com"])


def test_things_that_arent_urls():
    for bad in ["", "   ", "mailto:someone@example.com", "http://"]:
        with pytest.raises(UrlError):
            assess(bad)
    assert assess("localhost:8080/x").port == 8080
    assert assess_many(["", "https://a.example/", "https://a.example/", "mailto:x@y"])[0].domain == "a.example"


# ------------------------------------------------------------------ reports
def test_reports():
    items = assess_many(["https://github.com/", "http://3232235777/x", "https://micorsoft.com/"])
    rows = list(csv.DictReader(io.StringIO(report_csv(items))))
    assert [int(r["score"]) for r in rows] == sorted((int(r["score"]) for r in rows), reverse=True)
    assert rows[0]["defanged"].startswith("hxxp[://]") and "IP address" in rows[0]["signs"]
    data = json.loads(report_json(items))
    assert data[0]["ip"] == "192.168.1.1" and {"score", "verdict", "signs", "nested"} <= set(data[0])
    md = report_markdown(items, "Inbox check")
    assert md.startswith("# Inbox check") and "| Score | Verdict | URL | Main reason |" in md
    assert "https://" not in md and "hxxps[://]micorsoft[.]com" in md            # nothing clickable
    assert "Checked offline" in md and "## `hxxp[://]3232235777/x`" in md
    assert "Warning signs:" in assess("http://3232235777/").text()


# ------------------------------------------------------------------ screens
@pytest.fixture
def store():
    return Store("hg-url-test")


def test_the_url_screen(store):
    sc = UrlScene("", own=["contoso.com"], store=store)
    app = App(sc, headless=(110, 30))
    app.keymap.standard()
    shot = app.step()
    assert "nothing is visited or looked up" in shot
    app.feed(*"hxxps://contoso-login[.]com/verify?next=https%3A%2F%2Fevil.example", "enter")
    shot = app.step()
    assert "SUSPICIOUS" in shot and "it imitates your domain" in shot and "hidden URL" in shot
    assert "contoso-login.com" in shot and "evil[.]example" in shot and "https://evil" not in shot
    app.feed("ctrl+d")
    app.step()
    assert app.clipboard == "hxxps[://]contoso-login[.]com/verify?next=https%3A%2F%2Fevil.example"
    app.feed("ctrl+y")
    app.step()
    assert app.clipboard.startswith("URL ") and "Warning signs" in app.clipboard
    app.feed("ctrl+o", "ctrl+u", *"contoso.com, fabrikam.com", "enter")
    app.step()
    assert own_domains(store) == ["contoso.com", "fabrikam.com"] and sc.own == ["contoso.com", "fabrikam.com"]
    app.feed("ctrl+u", *"mailto:x@y", "enter")
    assert "isn't a web address" in app.step()
    app.feed("escape")
    app.step()
    assert not app.running


def test_the_list_screen_opens_rows_and_saves_reports(store, tmp_path):
    save_own_domains(["Contoso.com", " contoso.com "], store)
    assert own_domains(store) == ["contoso.com"]
    urls = ["https://github.com/", "http://3232235777/x", "https://contoso-login.com/"]
    sc = UrlListScene(urls, store=store, title="inbox")
    app = App(sc, headless=(120, 20))
    app.keymap.standard()
    shot = app.step()
    assert "inbox · 3 rows" in shot
    assert shot.index("3232235777") < shot.index("contoso-login") < shot.index("github")   # worst first
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, UrlScene) and "3232235777" in app.scene.input.value
    app.feed("escape")
    app.step()
    assert app.scene is sc
    for name, check in [("r.md", "# inbox"), ("r.csv", "score,verdict"), ("r.json", '"score"')]:
        app.feed("ctrl+e")
        app.step()
        picker = app.scene
        picker.go(tmp_path)
        picker.name.value = name
        picker._save()
        app.step()
        assert check in (tmp_path / name).read_text("utf-8") and app.scene is sc
    empty = App(UrlListScene([], store=store), headless=(60, 8))
    assert "no URLs" in empty.step()


# ------------------------------------------------------------------ command line
def test_cli(tmp_path, capsys):
    mail = tmp_path / "mail.txt"
    mail.write_text("verify at hxxps://paypa1.com.account-verify[.]top/login and https://github.com/x", "utf-8")
    assert main(["url", str(mail), "--format", "text"]) == 0
    out = capsys.readouterr().out
    assert out.index("paypa1") < out.index("github") and "worth a closer look" in out
    assert main(["url", "https://www.amazon.com@evil.example/", "--format", "text"]) == 0
    assert "this really goes to evil.example" in capsys.readouterr().out
    assert main(["url", "https://contoso-login.com", "--own", "contoso.com", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["signs"][0]["id"] == "lookalike_own"
    assert main(["url", str(mail), "--format", "csv"]) == 0
    assert capsys.readouterr().out.startswith("score,verdict")
    assert main(["url", str(mail), "--format", "markdown"]) == 0
    assert "Checked offline" in capsys.readouterr().out
    assert main(["url", "https://a.example.com/x", "--defang"]) == 0
    assert capsys.readouterr().out.strip() == "hxxps[://]a[.]example[.]com/x"
    assert main(["url", "hxxps://a[.]example[.]com/x", "--refang"]) == 0
    assert capsys.readouterr().out.strip() == "https://a.example.com/x"
    assert main(["url", "mailto:x@y", "--format", "text"]) == 1
    with pytest.raises(SystemExit):
        main(["url", "a", "b"])
