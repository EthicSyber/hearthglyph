"""Decoding and encoding, step by step: Base64 and its relatives, hex, percent-encoding, XOR,
compression, hashes, JWTs, timestamps and more, chained into recipes.

    from hearthglyph.bench.decode import Recipe, magic

    r = Recipe.parse("from_base64 | gunzip | from_hex")
    r.run(b"H4sIAAAAAAAA...").output
    magic(b"NTA2YzYxNjk2ZTIwNzQ2NTc4NzQ=").recipe       # from_base64 | from_hex

Everything works on bytes. Text is UTF-8 unless a step says otherwise (``utf16le`` etc).
A step that can't do its job raises :class:`DecodeError`, which says why.
"""
from __future__ import annotations

import base64
import binascii
import bz2
import datetime as _dt
import email.header
import gzip
import hashlib
import hmac
import html
import json
import lzma
import math
import quopri
import re
import string
import urllib.parse
import uuid
import zlib
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from ..errors import HearthKeyError, HearthValueError

__all__ = ["DecodeError", "Op", "OPS", "op", "Step", "Recipe", "RecipeResult", "StepResult", "magic", "Magic",
           "entropy", "printable_ratio", "readability", "strings", "file_type", "SIGNATURES", "xor_candidates",
           "timestamps", "describe", "as_text", "jwt_parts"]


class DecodeError(HearthValueError):
    """A step couldn't work on its input (the message says why)."""


# ======================================================================== helpers
def as_text(data: bytes, limit: int | None = None) -> str:
    """Bytes as readable text: UTF-8 where it is, ``\\xNN`` for bytes that aren't."""
    if limit is not None:
        data = data[:limit]
    return data.decode("utf-8", errors="backslashreplace")


def _text(data: bytes, what: str = "text") -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise DecodeError(f"the input isn't UTF-8 {what} (byte {e.start} is 0x{data[e.start]:02x})") from e


def _clean(data: bytes) -> str:
    return re.sub(r"\s+", "", _text(data))


def _key(value: str, fmt: str) -> bytes:
    if fmt == "hex":
        try:
            return bytes.fromhex(re.sub(r"[\s:]|0x", "", value))
        except ValueError as e:
            raise DecodeError(f"the key {value!r} isn't hex") from e
    if fmt == "base64":
        try:
            return base64.b64decode(value + "=" * (-len(value) % 4))
        except binascii.Error as e:
            raise DecodeError(f"the key {value!r} isn't Base64") from e
    return value.encode("utf-8")


# ======================================================================== the operations
@dataclass
class Op:
    """One operation.

    :ivar id: its name in recipes (``"from_base64"``)
    :ivar title: what it's called on screen (``"From Base64"``)
    :ivar group: a heading ("Encoding", "Compression"...)
    :ivar run: ``run(data, **params) -> bytes``
    :ivar params: its settings and their defaults
    :ivar hint: a sentence about it
    :ivar magic: tried by :func:`magic` when the input might suit it
    :ivar fits: a quick test of whether the input could be this (for :func:`magic`)
    """
    id: str
    title: str
    group: str
    run: Callable[..., bytes]
    params: dict[str, Any] = field(default_factory=dict)
    hint: str = ""
    magic: bool = False
    fits: Callable[[bytes], bool] | None = None

    def __call__(self, data: bytes, **params: Any) -> bytes:
        unknown = set(params) - set(self.params)
        if unknown:
            raise DecodeError(f"{self.id} has no setting {', '.join(sorted(unknown))}",
                              hint=f"its settings: {', '.join(self.params) or 'none'}")
        merged = {**self.params, **params}
        for k, default in self.params.items():           # settings typed as text arrive as text
            v = merged[k]
            if isinstance(default, bool) and isinstance(v, str):
                merged[k] = v.lower() in ("1", "true", "yes", "on")
            elif isinstance(default, int) and not isinstance(default, bool) and isinstance(v, str):
                try:
                    merged[k] = int(v, 0)
                except ValueError as e:
                    raise DecodeError(f"{k} must be a whole number, not {v!r}") from e
        try:
            out = self.run(bytes(data), **merged)
        except DecodeError:
            raise
        except (ValueError, TypeError, binascii.Error, zlib.error, OSError, EOFError, lzma.LZMAError,
                UnicodeError, IndexError, KeyError, OverflowError) as e:
            raise DecodeError(f"{self.title}: {e}") from e
        return out


OPS: dict[str, Op] = {}


def _add(id: str, title: str, group: str, run: Callable[..., bytes], hint: str = "", magic: bool = False,
         fits: Callable[[bytes], bool] | None = None, **params: Any) -> None:
    OPS[id] = Op(id, title, group, run, params, hint, magic, fits)


def op(id: str) -> Op:
    """The operation called ``id`` (also accepts its title, ignoring case and spaces).

    :raises HearthKeyError: with the closest names if there's no such operation
    """
    if id in OPS:
        return OPS[id]
    want = re.sub(r"[\s_-]+", "", id.lower())
    for o in OPS.values():
        if re.sub(r"[\s_-]+", "", o.title.lower()) == want or o.id.replace("_", "") == want:
            return o
    import difflib
    near = difflib.get_close_matches(id, list(OPS), n=3, cutoff=0.5)
    raise HearthKeyError(f"there's no operation called {id!r}", key=id,
                         hint=f"did you mean {', '.join(near)}?" if near else "see `hearthglyph decode --list`")


def _charset(pattern: str, min_len: int = 4) -> Callable[[bytes], bool]:
    rx = re.compile(pattern)

    def fits(data: bytes) -> bool:
        s = data.strip()
        return len(s) >= min_len and rx.fullmatch(s.decode("latin-1")) is not None
    return fits


# ---------------------------------------------------------------- Base64 and friends
def _from_base64(data: bytes, alphabet: str = "auto") -> bytes:
    s = _clean(data)
    if alphabet == "auto":
        alphabet = "url" if ("-" in s or "_" in s) and "+" not in s and "/" not in s else "standard"
    s = s.rstrip("=")
    if len(s) % 4 == 1:
        raise DecodeError("that's not a whole number of Base64 characters (one too many)")
    s += "=" * (-len(s) % 4)
    if alphabet == "url":
        s = s.replace("-", "+").replace("_", "/")
    if not re.fullmatch(r"[A-Za-z0-9+/]*=*", s):
        bad = next(ch for ch in s if not (ch.isalnum() or ch in "+/="))
        raise DecodeError(f"{bad!r} isn't a Base64 character")
    return base64.b64decode(s, validate=True)


def _to_base64(data: bytes, alphabet: str = "standard", padding: bool = True) -> bytes:
    out = base64.urlsafe_b64encode(data) if alphabet == "url" else base64.b64encode(data)
    return out if padding else out.rstrip(b"=")


_add("from_base64", "From Base64", "Encoding", _from_base64, "standard, URL-safe or without padding (worked out)",
     magic=True, fits=_charset(r"[A-Za-z0-9+/_\-\s]+=*\s*"), alphabet="auto")
_add("to_base64", "To Base64", "Encoding", _to_base64, alphabet="standard", padding=True)


def _from_base32(data: bytes, hex_alphabet: bool = False) -> bytes:
    s = _clean(data).upper().rstrip("=")
    s += "=" * (-len(s) % 8)
    return base64.b32hexdecode(s) if hex_alphabet else base64.b32decode(s)


_add("from_base32", "From Base32", "Encoding", _from_base32, magic=True,
     fits=_charset(r"[A-Z2-7]+=*", 8), hex_alphabet=False)
_add("to_base32", "To Base32", "Encoding", lambda d, hex_alphabet=False:
     base64.b32hexencode(d) if hex_alphabet else base64.b32encode(d), hex_alphabet=False)

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _from_base58(data: bytes) -> bytes:
    s = _clean(data)
    n = 0
    for ch in s:
        i = _B58.find(ch)
        if i < 0:
            raise DecodeError(f"{ch!r} isn't a Base58 character")
        n = n * 58 + i
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\x00" * (len(s) - len(s.lstrip("1"))) + body


def _to_base58(data: bytes) -> bytes:
    n = int.from_bytes(data, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return ("1" * (len(data) - len(data.lstrip(b"\x00"))) + out).encode()


_add("from_base58", "From Base58", "Encoding", _from_base58, "the Bitcoin alphabet", magic=True,
     fits=_charset(r"[1-9A-HJ-NP-Za-km-z]+", 6))
_add("to_base58", "To Base58", "Encoding", _to_base58)


def _from_base85(data: bytes, variant: str = "auto") -> bytes:
    s = data.strip()
    if variant == "auto":
        variant = "ascii85" if s.startswith(b"<~") or s.endswith(b"~>") or b"z" in s and b"{" not in s else "base85"
    if variant == "ascii85":
        return base64.a85decode(s, adobe=s.startswith(b"<~"), ignorechars=b" \t\n\r\v")
    return base64.b85decode(re.sub(rb"\s+", b"", s))


_add("from_base85", "From Base85", "Encoding", _from_base85, "Ascii85 (<~ ~>) or Base85 (Git, ZeroMQ-like)",
     magic=True, fits=lambda d: d.strip().startswith(b"<~") and d.strip().endswith(b"~>"), variant="auto")
_add("to_base85", "To Base85", "Encoding", lambda d, variant="ascii85":
     base64.a85encode(d, adobe=True) if variant == "ascii85" else base64.b85encode(d), variant="ascii85")


# ---------------------------------------------------------------- hex, binary, numbers
def _from_hex(data: bytes) -> bytes:
    s = _text(data)
    s = re.sub(r"0x|\\x|%|[\s:,;\-]", "", s, flags=re.I)
    if len(s) % 2:
        raise DecodeError(f"hex needs pairs of digits; there are {len(s)}")
    try:
        return bytes.fromhex(s)
    except ValueError as e:
        bad = next((ch for ch in s if ch not in string.hexdigits), "?")
        raise DecodeError(f"{bad!r} isn't a hex digit") from e


_add("from_hex", "From Hex", "Encoding", _from_hex, "spaces, colons, 0x and \\x are fine", magic=True,
     fits=_charset(r"(?:(?:0x|\\x)?[0-9a-fA-F]{2}[\s:,\-]?)+", 4))
_add("to_hex", "To Hex", "Encoding", lambda d, separator="": d.hex(separator).encode() if separator else
     d.hex().encode(), separator="")


def _from_binary(data: bytes) -> bytes:
    s = re.sub(r"[\s,]", "", _text(data))
    if not s or set(s) - {"0", "1"}:
        raise DecodeError("binary is only 0s and 1s")
    if len(s) % 8:
        raise DecodeError(f"binary needs groups of 8 bits; there are {len(s)} bits")
    return bytes(int(s[i:i + 8], 2) for i in range(0, len(s), 8))


_add("from_binary", "From Binary", "Encoding", _from_binary, magic=True, fits=_charset(r"[01\s]+", 8))
_add("to_binary", "To Binary", "Encoding", lambda d, separator=" ":
     separator.join(f"{b:08b}" for b in d).encode(), separator=" ")


def _from_numbers(base: int) -> Callable[[bytes], bytes]:
    def run(data: bytes) -> bytes:
        parts = [p for p in re.split(r"[\s,;\\]+", _text(data).strip()) if p]
        if not parts:
            raise DecodeError("there are no numbers")
        vals = []
        for p in parts:
            try:
                v = int(p, base)
            except ValueError as e:
                raise DecodeError(f"{p!r} isn't a base-{base} number") from e
            if not 0 <= v <= 0x10FFFF:
                raise DecodeError(f"{p} is too big for a character")
            vals.append(v)
        if all(v < 256 for v in vals):
            return bytes(vals)
        return "".join(chr(v) for v in vals).encode("utf-8")
    return run


_add("from_decimal", "From Decimal", "Encoding", _from_numbers(10), "character codes like 72 105",
     magic=True, fits=_charset(r"\d{1,3}(?:[\s,;]+\d{1,3})+", 5))
_add("to_decimal", "To Decimal", "Encoding", lambda d, separator=" ": separator.join(str(b) for b in d).encode(),
     separator=" ")
_add("from_octal", "From Octal", "Encoding", _from_numbers(8), "like 110 151 or \\110\\151", magic=True,
     fits=_charset(r"\\?[0-7]{3}(?:[\s,;\\]+[0-7]{3})+", 7))
_add("to_octal", "To Octal", "Encoding", lambda d, separator=" ": separator.join(f"{b:03o}" for b in d).encode(),
     separator=" ")


# ---------------------------------------------------------------- web and mail encodings
def _from_percent(data: bytes, plus_as_space: bool = True) -> bytes:
    s = _text(data)
    return (urllib.parse.unquote_plus if plus_as_space else urllib.parse.unquote)(s, errors="surrogateescape") \
        .encode("utf-8", "surrogateescape")


_add("url_decode", "URL Decode", "Web", _from_percent, "percent-encoding (%41) and + for spaces", magic=True,
     fits=lambda d: re.search(rb"%[0-9a-fA-F]{2}", d) is not None, plus_as_space=True)
_add("url_encode", "URL Encode", "Web", lambda d, safe="", all_chars=False:
     ("".join(f"%{b:02X}" for b in d) if all_chars else urllib.parse.quote(d, safe=safe)).encode(),
     safe="", all_chars=False)
_add("html_decode", "HTML Entity Decode", "Web", lambda d: html.unescape(_text(d)).encode("utf-8"),
     "&amp; &#65; &#x41;", magic=True, fits=lambda d: re.search(rb"&(#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);", d) is not None)
_add("html_encode", "HTML Entity Encode", "Web", lambda d, all_chars=False:
     ("".join(f"&#{ord(c)};" for c in _text(d)) if all_chars else html.escape(_text(d))).encode(), all_chars=False)
_add("from_quoted_printable", "From Quoted-Printable", "Web", lambda d: quopri.decodestring(d),
     "email bodies: =41=42 and soft line breaks", magic=True,
     fits=lambda d: re.search(rb"=[0-9A-F]{2}", d) is not None and re.search(rb"%[0-9a-fA-F]{2}", d) is None)
_add("to_quoted_printable", "To Quoted-Printable", "Web", lambda d: quopri.encodestring(d))


def _from_mime_header(data: bytes) -> bytes:
    s = _text(data)
    if "=?" not in s:
        raise DecodeError("there's no =?charset?B/Q?...?= word in it")
    return str(email.header.make_header(email.header.decode_header(s))).encode("utf-8")


_add("from_mime_header", "Decode Email Header", "Web", _from_mime_header, "RFC 2047: =?UTF-8?B?...?=", magic=True,
     fits=lambda d: re.search(rb"=\?[\w-]+\?[BbQq]\?", d) is not None)


def _from_uu(data: bytes) -> bytes:
    lines = _text(data).splitlines()
    if lines and lines[0].startswith("begin"):
        lines = lines[1:]
    out = bytearray()
    for ln in lines:
        if ln.strip() in ("end", "`", ""):
            continue
        out += binascii.a2b_uu(ln)
    return bytes(out)


def _to_uu(data: bytes, name: str = "data.bin") -> bytes:
    body = b"".join(binascii.b2a_uu(data[i:i + 45]) for i in range(0, len(data), 45))
    return b"begin 644 " + name.encode() + b"\n" + body + b"`\nend\n"


_add("from_uuencode", "From UUencode", "Encoding", _from_uu, magic=True,
     fits=lambda d: d.lstrip().startswith(b"begin ") and b"\nend" in d)
_add("to_uuencode", "To UUencode", "Encoding", _to_uu, name="data.bin")


def _unescape(data: bytes) -> bytes:
    s = _text(data)
    out = re.sub(r"\\u\{([0-9a-fA-F]{1,6})\}|\\U([0-9a-fA-F]{8})|\\u([0-9a-fA-F]{4})",
                 lambda m: chr(int(m.group(1) or m.group(2) or m.group(3), 16)), s)
    raw = out.encode("utf-8")
    simple = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"0": b"\x00", b"\\": b"\\", b'"': b'"', b"'": b"'",
              b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v"}

    def one(m: re.Match) -> bytes:
        g = m.group(1)
        if g[:1] in (b"x", b"X"):
            return bytes([int(g[1:], 16)])
        if g[:1].isdigit() and len(g) == 3:
            return bytes([int(g, 8) & 0xFF])
        return simple.get(g, b"\\" + g)
    return re.sub(rb"\\(x[0-9a-fA-F]{2}|[0-7]{3}|.)", one, raw, flags=re.S)


_add("unescape", "Unescape", "Encoding", _unescape, "\\x41 \\u00e9 \\n and friends, as in code", magic=True,
     fits=lambda d: re.search(rb"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4})", d) is not None)
def _escape(data: bytes, all_bytes: bool = False) -> bytes:
    if all_bytes:
        return "".join(f"\\x{b:02x}" for b in data).encode()
    named = {"\n": "\\n", "\t": "\\t", "\r": "\\r", "\\": "\\\\", "\x00": "\\0"}
    out = []
    text = data.decode("utf-8", "surrogateescape")
    for ch in text:
        o = ord(ch)
        if ch in named:
            out.append(named[ch])
        elif 0xDC80 <= o <= 0xDCFF:                    # a byte that wasn't UTF-8
            out.append(f"\\x{o - 0xDC00:02x}")
        elif o < 0x20 or o == 0x7F:
            out.append(f"\\x{o:02x}")
        elif o < 0x7F:
            out.append(ch)
        elif o <= 0xFFFF:
            out.append(f"\\u{o:04x}")
        else:
            out.append(f"\\U{o:08x}")
    return "".join(out).encode("ascii")


_add("escape", "Escape", "Encoding", _escape, "\\n, \\u00e9 and \\x00 for anything that isn't plain ASCII",
     all_bytes=False)


def _punydecode(data: bytes) -> bytes:
    s = _text(data).strip()
    labels = []
    for lab in s.split("."):
        if lab.lower().startswith("xn--"):
            try:
                labels.append(lab[4:].encode("ascii").decode("punycode"))
            except UnicodeError as e:
                raise DecodeError(f"{lab!r} isn't valid punycode") from e
        else:
            labels.append(lab)
    if labels == s.split("."):
        raise DecodeError("there's no xn-- label in it")
    return ".".join(labels).encode("utf-8")


def _punyencode(data: bytes) -> bytes:
    return ".".join(lab if lab.isascii() else "xn--" + lab.encode("punycode").decode("ascii")
                    for lab in _text(data).strip().split(".")).encode()


_add("from_punycode", "From Punycode", "Web", _punydecode, "xn--bcher-kva.example → bücher.example", magic=True,
     fits=lambda d: re.search(rb"(^|\.)xn--[a-z0-9-]+", d.lower()) is not None)
_add("to_punycode", "To Punycode", "Web", _punyencode)


def _text_encoding(codec: str, direction: str) -> Callable[[bytes], bytes]:
    def run(data: bytes) -> bytes:
        if direction == "decode":
            return data.decode(codec).encode("utf-8")
        return _text(data).encode(codec)
    return run


for _c, _name in (("utf-16-le", "UTF-16LE"), ("utf-16-be", "UTF-16BE"), ("latin-1", "Latin-1"),
                  ("cp1252", "Windows-1252")):
    _add(f"from_{_c.replace('-', '')}", f"From {_name}", "Text", _text_encoding(_c, "decode"))
    _add(f"to_{_c.replace('-', '')}", f"To {_name}", "Text", _text_encoding(_c, "encode"))
OPS["from_utf16le"].magic = True
OPS["from_utf16le"].fits = lambda d: len(d) >= 4 and len(d) % 2 == 0 and d[1::2].count(0) >= len(d) // 2 * 0.8


# ---------------------------------------------------------------- ciphers and text tricks
def _rot(data: bytes, shift: int = 13) -> bytes:
    def turn(c: int) -> int:
        if 65 <= c <= 90:
            return (c - 65 + shift) % 26 + 65
        if 97 <= c <= 122:
            return (c - 97 + shift) % 26 + 97
        return c
    return bytes(turn(c) for c in data)


_add("rot13", "ROT13 / Caesar", "Cipher", _rot, "shift letters (13 undoes itself)", shift=13)
_add("rot47", "ROT47", "Cipher", lambda d: bytes((33 + (c - 33 + 47) % 94) if 33 <= c <= 126 else c for c in d))


def _xor(data: bytes, key: str = "", key_format: str = "text") -> bytes:
    k = _key(key, key_format)
    if not k:
        raise DecodeError("XOR needs a key", hint='e.g. key="secret", or key="4f" with key_format="hex"')
    return bytes(b ^ k[i % len(k)] for i, b in enumerate(data))


_add("xor", "XOR", "Cipher", _xor, "with a key (text, hex or Base64)", key="", key_format="text")


def xor_candidates(data: bytes, top: int = 5) -> list[tuple[int, float, bytes]]:
    """Every single-byte XOR key ranked by how readable the result is: ``[(key, score, result)]``."""
    sample = data[:4096]
    scored = []
    for k in range(256):
        out = bytes(b ^ k for b in sample)
        scored.append((k, readability(out), out))
    scored.sort(key=lambda t: -t[1])
    return [(k, s, bytes(b ^ k for b in data)) for k, s, _ in scored[:top]]


def _xor_find(data: bytes) -> bytes:
    if not data:
        raise DecodeError("there's nothing to XOR")
    k, score, out = xor_candidates(data, 1)[0]
    if score < 0.5:
        raise DecodeError("no single-byte key gives readable text")
    return out


_add("xor_find", "XOR: find a one-byte key", "Cipher", _xor_find, "tries all 256 keys, keeps the most readable",
     magic=True, fits=lambda d: len(d) >= 8 and file_type(d) is None and entropy(d) < 6.5
     and re.fullmatch(rb"[A-Za-z0-9+/=_\-\s]+", d.strip()) is None and readability(d) < 0.8)
def _extract(data: bytes, pattern: str = "", all_matches: bool = False) -> bytes:
    if not pattern:
        raise DecodeError("Extract needs a pattern", hint='e.g. pattern="[A-Za-z0-9+/=]{20,}"')
    try:
        rx = re.compile(pattern.encode("utf-8"), re.S)
    except re.error as e:
        raise DecodeError(f"that pattern doesn't work: {e}") from e
    found = [m.group(1) if rx.groups else m.group(0) for m in rx.finditer(data)]
    if not found:
        raise DecodeError("the pattern matches nothing")
    return b"\n".join(found) if all_matches else found[0]


_B64_RUN = re.compile(rb"[A-Za-z0-9+/]{24,}={0,2}|[A-Za-z0-9_\-]{24,}")
_HEX_RUN = re.compile(rb"(?:[0-9a-fA-F]{2}){16,}")


def _extract_encoded(kind: str) -> Callable[[bytes], bytes]:
    rx = _B64_RUN if kind == "base64" else _HEX_RUN

    def run(data: bytes) -> bytes:
        runs = rx.findall(data)
        if not runs:
            raise DecodeError(f"there's no long {kind} run in it")
        return max(runs, key=len)
    return run


def _embedded(rx: "re.Pattern[bytes]") -> Callable[[bytes], bool]:
    def fits(d: bytes) -> bool:
        m = rx.search(d)
        return m is not None and len(m.group(0)) < len(d.strip()) - 2       # inside something else
    return fits


_add("extract", "Extract (regex)", "Text", _extract, "the first match (or all, one per line); a group if it has one",
     pattern="", all_matches=False)
_add("extract_base64", "Extract Base64", "Text", _extract_encoded("base64"),
     "the longest Base64-looking run, from inside code or a log line", magic=True, fits=_embedded(_B64_RUN))
_add("extract_hex", "Extract Hex", "Text", _extract_encoded("hex"), "the longest run of hex pairs", magic=True,
     fits=_embedded(_HEX_RUN))
_add("reverse", "Reverse", "Text", lambda d: _text(d)[::-1].encode("utf-8"))
_add("strip", "Trim spaces", "Text", lambda d: d.strip())
_add("lower", "Lower case", "Text", lambda d: _text(d).lower().encode("utf-8"))
_add("upper", "Upper case", "Text", lambda d: _text(d).upper().encode("utf-8"))


# ---------------------------------------------------------------- compression
def _gunzip(data: bytes) -> bytes:
    if data[:2] != b"\x1f\x8b":
        raise DecodeError("this isn't gzip (it doesn't start 1f 8b)")
    return gzip.decompress(data)


def _inflate(data: bytes, wrapper: str = "auto") -> bytes:
    if wrapper == "auto":
        wrapper = "zlib" if len(data) > 1 and data[0] & 0x0F == 8 and (data[0] * 256 + data[1]) % 31 == 0 else "raw"
    return zlib.decompress(data, 15 if wrapper == "zlib" else -15)


_add("gunzip", "Gunzip", "Compression", _gunzip, magic=True, fits=lambda d: d[:2] == b"\x1f\x8b")
_add("gzip", "Gzip", "Compression", lambda d, level=9: gzip.compress(d, level, mtime=0), level=9)
_add("inflate", "Inflate (zlib/deflate)", "Compression", _inflate, "zlib streams, or raw deflate", magic=True,
     fits=lambda d: len(d) > 2 and d[0] == 0x78 and (d[0] * 256 + d[1]) % 31 == 0, wrapper="auto")
_add("deflate", "Deflate (zlib)", "Compression", lambda d, level=9: zlib.compress(d, level), level=9)
_add("bunzip2", "Bunzip2", "Compression", lambda d: bz2.decompress(d), magic=True, fits=lambda d: d[:3] == b"BZh")
_add("bzip2", "Bzip2", "Compression", lambda d: bz2.compress(d))
_add("unxz", "Unxz / LZMA", "Compression", lambda d: lzma.decompress(d), magic=True,
     fits=lambda d: d[:6] == b"\xfd7zXZ\x00" or d[:3] == b"\x5d\x00\x00")
_add("xz", "Xz", "Compression", lambda d: lzma.compress(d))


# ---------------------------------------------------------------- hashes
_HASHES = ["md5", "sha1", "sha224", "sha256", "sha384", "sha512", "sha3_256", "sha3_512", "blake2b", "blake2s"]
for _h in _HASHES:
    _add(_h, _h.upper().replace("_", "-").replace("BLAKE2", "BLAKE2"), "Hash",
         (lambda name: lambda d: hashlib.new(name, d).hexdigest().encode())(_h))
_add("crc32", "CRC32", "Hash", lambda d: f"{zlib.crc32(d):08x}".encode())
_add("adler32", "Adler-32", "Hash", lambda d: f"{zlib.adler32(d):08x}".encode())


def _hmac(data: bytes, key: str = "", key_format: str = "text", algorithm: str = "sha256") -> bytes:
    if algorithm not in hashlib.algorithms_available:
        raise DecodeError(f"there's no hash called {algorithm!r}")
    return hmac.new(_key(key, key_format), data, algorithm).hexdigest().encode()


_add("hmac", "HMAC", "Hash", _hmac, "a keyed hash", key="", key_format="text", algorithm="sha256")


# ---------------------------------------------------------------- structured
def jwt_parts(token: str) -> tuple[dict, dict, str]:
    """A JWT's header and claims (NOT verified) and its signature as Base64url text.

    :raises DecodeError: if it isn't three Base64url parts with JSON in the first two
    """
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise DecodeError(f"a JWT has three parts separated by dots; this has {len(parts)}")
    try:
        header, claims = (json.loads(_from_base64(p.encode(), "url")) for p in parts[:2])
    except (ValueError, DecodeError) as e:
        raise DecodeError("the first two parts of a JWT should be Base64url JSON") from e
    return header, claims, parts[2]


def _jwt(data: bytes) -> bytes:
    header, claims, sig = jwt_parts(_text(data))
    notes = {}
    for k in ("exp", "iat", "nbf", "auth_time"):
        v = claims.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            try:
                notes[k] = _dt.datetime.fromtimestamp(v, _dt.timezone.utc).isoformat()
            except (OverflowError, OSError, ValueError):
                pass
    out = {"header": header, "claims": claims, "times": notes or None,
           "signature": f"{sig[:16]}… NOT VERIFIED - anyone can make a token like this"}
    return json.dumps({k: v for k, v in out.items() if v is not None}, indent=2, ensure_ascii=False).encode()


_add("jwt", "JWT Decode (not verified)", "Structured", _jwt, "shows the header and claims; never trusts them",
     magic=True, fits=_charset(r"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]*", 10))


def _json_pretty(data: bytes, indent: int = 2, sort_keys: bool = False) -> bytes:
    try:
        obj = json.loads(_text(data))
    except ValueError as e:
        raise DecodeError(f"this isn't JSON: {e}") from e
    return json.dumps(obj, indent=indent or None, sort_keys=sort_keys, ensure_ascii=False).encode()


_add("json_pretty", "JSON Pretty", "Structured", _json_pretty, indent=2, sort_keys=False)
_add("json_minify", "JSON Minify", "Structured", lambda d: json.dumps(json.loads(_text(d)), separators=(",", ":"),
                                                                       ensure_ascii=False).encode())


def _powershell(data: bytes) -> bytes:
    s = _text(data).strip()
    m = re.search(r"-(?:e|ec|en|enc|enco|encod|encode|encoded|encodedc\w*)\s+[\"']?([A-Za-z0-9+/=]{8,})", s, re.I)
    blob = m.group(1) if m else s
    raw = _from_base64(blob.encode())
    try:
        return raw.decode("utf-16-le").encode("utf-8")
    except UnicodeDecodeError as e:
        raise DecodeError("that Base64 isn't UTF-16 text, which -EncodedCommand always is") from e


_add("powershell", "PowerShell -EncodedCommand", "Structured", _powershell,
     "the Base64 UTF-16 script after -enc (a whole command line is fine)", magic=True,
     fits=lambda d: re.search(rb"-e(nc\w*)?\s+[A-Za-z0-9+/=]{8,}", d, re.I) is not None)


def _uuid(data: bytes) -> bytes:
    try:
        u = uuid.UUID(_text(data).strip().strip("{}"))
    except ValueError as e:
        raise DecodeError("this isn't a UUID") from e
    info: dict[str, Any] = {"uuid": str(u), "version": u.version, "variant": u.variant}
    when = None
    if u.version == 1:
        when = _dt.datetime(1582, 10, 15, tzinfo=_dt.timezone.utc) + _dt.timedelta(microseconds=u.time // 10)
        info["node (MAC)"] = ":".join(f"{(u.node >> s) & 0xFF:02x}" for s in range(40, -1, -8))
    elif u.version == 6:
        t = ((u.int >> 64) & 0xFFFFFFFFFFFF0000) >> 4 | ((u.int >> 64) & 0x0FFF)
        when = _dt.datetime(1582, 10, 15, tzinfo=_dt.timezone.utc) + _dt.timedelta(microseconds=t // 10)
    elif u.version == 7:
        when = _dt.datetime.fromtimestamp((u.int >> 80) / 1000, _dt.timezone.utc)
    if when is not None:
        info["made at"] = when.isoformat()
    return json.dumps(info, indent=2).encode()


_add("uuid", "UUID Inspect", "Structured", _uuid, "version, variant, and when v1/v6/v7 ones were made", magic=True,
     fits=_charset(r"\{?[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}\}?", 32))


# ---------------------------------------------------------------- timestamps
_EPOCHS = {
    "Unix seconds": (_dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc), 1),
    "Unix milliseconds": (_dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc), 1e-3),
    "Unix microseconds": (_dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc), 1e-6),
    "Unix nanoseconds": (_dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc), 1e-9),
    "Windows FILETIME": (_dt.datetime(1601, 1, 1, tzinfo=_dt.timezone.utc), 1e-7),
    "WebKit / Chrome": (_dt.datetime(1601, 1, 1, tzinfo=_dt.timezone.utc), 1e-6),
    "Apple (Cocoa)": (_dt.datetime(2001, 1, 1, tzinfo=_dt.timezone.utc), 1),
}


def timestamps(value: "str | int | float") -> dict[str, str]:
    """Every reading of a timestamp that lands between 1980 and 2100: ``{kind: ISO time}``. ISO text
    is turned into the numbers instead (``{kind: number}``)."""
    if isinstance(value, str):
        v = value.strip()
        if re.fullmatch(r"-?\d+(\.\d+)?", v):
            value = float(v) if "." in v else int(v)
        elif re.fullmatch(r"0x[0-9a-fA-F]+", v):
            value = int(v, 16)
        else:
            try:
                when = _dt.datetime.fromisoformat(v.replace("Z", "+00:00").replace(" ", "T", 1))
            except ValueError as e:
                raise DecodeError(f"{value!r} isn't a number or an ISO time") from e
            if when.tzinfo is None:
                when = when.replace(tzinfo=_dt.timezone.utc)
            out = {}
            for kind, (epoch, unit) in _EPOCHS.items():
                n = (when - epoch).total_seconds() / unit
                out[kind] = str(int(round(n)))
            return out
    lo = _dt.datetime(1980, 1, 1, tzinfo=_dt.timezone.utc)
    hi = _dt.datetime(2100, 1, 1, tzinfo=_dt.timezone.utc)
    out = {}
    for kind, (epoch, unit) in _EPOCHS.items():
        try:
            when = epoch + _dt.timedelta(seconds=float(value) * unit)
        except (OverflowError, ValueError):
            continue
        if lo <= when < hi:
            out[kind] = when.isoformat().replace("+00:00", "Z")
    return out


def _timestamp(data: bytes) -> bytes:
    found = timestamps(_text(data))
    if not found:
        raise DecodeError("no reading of that number lands between 1980 and 2100")
    width = max(len(k) for k in found)
    return "\n".join(f"{k:<{width}}  {v}" for k, v in found.items()).encode()


_add("timestamp", "Timestamp", "Structured", _timestamp,
     "a number as Unix s/ms/µs/ns, FILETIME, WebKit and Apple times (or an ISO time as each)", magic=True,
     fits=_charset(r"\d{9,19}(\.\d+)?", 9))


# ======================================================================== analysis
def entropy(data: bytes) -> float:
    """Shannon entropy in bits per byte (0: all the same, 8: looks random or encrypted)."""
    if not data:
        return 0.0
    n = len(data)
    return -sum(c / n * math.log2(c / n) for c in Counter(data).values())


def printable_ratio(data: bytes) -> float:
    """The share of the input that's readable text (letters, digits, punctuation, whitespace)."""
    if not data:
        return 0.0
    text = data.decode("utf-8", errors="replace")
    good = sum(1 for ch in text if ch.isprintable() or ch in "\n\r\t")
    return good / len(text) - text.count("\ufffd") / len(text)


_COMMON = set(b"etaoinshrdlu ETAOINSHRDLU")


def readability(data: bytes) -> float:
    """A score from 0 to about 1.2 for how much ``data`` looks like the end of the road: readable
    text (more so with spaces and common letters), JSON, or a known file type."""
    if not data:
        return 0.0
    if _strong_type(data):
        return 1.0
    p = printable_ratio(data)
    if p < 0.85:
        return p * 0.5
    sample = data[:2000]
    common = sum(1 for b in sample if b in _COMMON) / len(sample)
    spaces = sample.count(b" ") / len(sample)
    score = 0.6 * p + 0.5 * common + (0.15 if 0.05 < spaces < 0.3 else 0)
    try:
        json.loads(data)
        score += 0.2
    except ValueError:
        pass
    if re.fullmatch(rb"[A-Za-z0-9+/=_\-\s]{16,}", data.strip()):   # still looks encoded
        score -= 0.3
    return round(score, 4)


def strings(data: bytes, min_len: int = 4) -> list[str]:
    """Runs of readable ASCII at least ``min_len`` long, like the ``strings`` command."""
    return [m.decode("ascii") for m in re.findall(rb"[\x20-\x7e\t]{%d,}" % min_len, data)]


SIGNATURES: list[tuple[bytes, int, str]] = [
    (b"\x89PNG\r\n\x1a\n", 0, "PNG image"), (b"\xff\xd8\xff", 0, "JPEG image"), (b"GIF8", 0, "GIF image"),
    (b"%PDF-", 0, "PDF document"), (b"PK\x03\x04", 0, "ZIP archive (also docx, xlsx, jar, apk)"),
    (b"\x1f\x8b", 0, "gzip"), (b"BZh", 0, "bzip2"), (b"\xfd7zXZ\x00", 0, "xz"), (b"7z\xbc\xaf\x27\x1c", 0, "7-Zip"),
    (b"Rar!\x1a\x07", 0, "RAR archive"), (b"\x7fELF", 0, "ELF program (Linux)"),
    (b"MZ", 0, "Windows program (PE/DOS)"), (b"\xcf\xfa\xed\xfe", 0, "Mach-O program (macOS)"),
    (b"\xca\xfe\xba\xbe", 0, "Java class or universal Mach-O"), (b"SQLite format 3\x00", 0, "SQLite database"),
    (b"RIFF", 0, "RIFF (WAV, AVI or WebP)"), (b"OggS", 0, "Ogg media"), (b"ID3", 0, "MP3 audio"),
    (b"\x00asm", 0, "WebAssembly"), (b"ftyp", 4, "MP4 / QuickTime media"), (b"%!PS", 0, "PostScript"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", 0, "old Office document (doc, xls, msi)"),
    (b"-----BEGIN ", 0, "PEM (keys or certificates)"), (b"\x30\x82", 0, "DER (certificate or key)"),
    (b"<?xml", 0, "XML"), (b"{\\rtf", 0, "RTF document"), (b"\xef\xbb\xbf", 0, "UTF-8 text with a BOM"),
    (b"\xff\xfe", 0, "UTF-16LE text (or another little-endian file)"), (b"#!", 0, "a script (#!)"),
]


def file_type(data: bytes) -> str | None:
    """What kind of file the bytes start like (from :data:`SIGNATURES`), or None."""
    for sig, at, name in SIGNATURES:
        if data[at:at + len(sig)] == sig:
            return name
    return None


def _strong_type(data: bytes) -> bool:
    """A file header long enough not to happen by chance (2-byte ones like "MZ" do)."""
    for sig, at, _name in SIGNATURES:
        if data[at:at + len(sig)] == sig:
            return len(sig) >= 4 or (sig == b"\x1f\x8b" and data[2:3] == b"\x08")
    return False


def describe(data: bytes) -> dict[str, Any]:
    """Facts about some bytes: size, whether it's text, entropy, file type and what it looks like."""
    info: dict[str, Any] = {"bytes": len(data), "entropy": round(entropy(data), 2),
                            "printable": round(max(0.0, printable_ratio(data)), 3)}
    ft = file_type(data)
    if ft:
        info["file type"] = ft
    try:
        text = data.decode("utf-8")
        info["text"] = "UTF-8" if not text.isascii() else "ASCII"
        info["characters"] = len(text)
        info["lines"] = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
    except UnicodeDecodeError:
        info["text"] = None
    looks = [o.title for o in OPS.values() if o.magic and o.fits is not None and _safe_fits(o, data)]
    if looks:
        info["could be"] = looks
    if info["entropy"] > 7.5 and len(data) > 256 and not ft:
        info["note"] = "looks random: encrypted or already compressed"
    return info


def _safe_fits(o: Op, data: bytes) -> bool:
    try:
        return bool(o.fits(data[:65536]))                  # type: ignore[misc]
    except Exception:                                      # noqa: BLE001 - a fits() check must never break us
        return False


_add("strings", "Strings", "Analysis", lambda d, min_len=4: "\n".join(strings(d, min_len)).encode(),
     "readable runs, like the strings command", min_len=4)
_add("describe", "Describe", "Analysis", lambda d: json.dumps(describe(d), indent=2, ensure_ascii=False).encode(),
     "size, entropy, file type and what it could be")


# ======================================================================== recipes
@dataclass
class Step:
    """One step of a recipe: an operation, its settings, and whether it's switched on."""
    op: str
    params: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    @property
    def operation(self) -> Op:
        return op(self.op)

    def text(self) -> str:
        """The step as recipe text: ``xor key=secret``."""
        bits = [self.op] + [f"{k}={_quote(v)}" for k, v in self.params.items()]
        return ("# " if not self.enabled else "") + " ".join(bits)


def _quote(v: Any) -> str:
    s = str(v).lower() if isinstance(v, bool) else str(v)
    return s if s and re.fullmatch(r"[\w.:/+=@-]+", s) and "=" not in s else json.dumps(s)


@dataclass
class StepResult:
    """What one step made: ``output`` (None if it failed) or ``error``."""
    step: Step
    output: bytes | None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass
class RecipeResult:
    """Every step's result; ``output`` is the last good one."""
    input: bytes
    steps: list[StepResult]

    @property
    def output(self) -> bytes:
        for s in reversed(self.steps):
            if s.output is not None:
                return s.output
        return self.input

    @property
    def ok(self) -> bool:
        return all(s.ok for s in self.steps)

    @property
    def error(self) -> str | None:
        return next((s.error for s in self.steps if s.error), None)


class Recipe:
    """A chain of steps. Text form: steps separated by ``|`` or new lines, settings as
    ``name=value`` (quote values with spaces), and ``#`` before a step switches it off::

        from_base64 | xor key=4b key_format=hex | gunzip
    """

    def __init__(self, steps: Iterable[Step] = (), name: str = ""):
        self.steps = list(steps)
        self.name = name

    @classmethod
    def parse(cls, text: str, name: str = "") -> "Recipe":
        """Read recipe text.

        :raises HearthKeyError: for an unknown operation (with suggestions)
        :raises DecodeError: for a setting the operation doesn't have
        """
        import shlex
        steps = []
        for chunk in re.split(r"\|\n?|\n", text):
            chunk = chunk.strip()
            if not chunk:
                continue
            enabled = not chunk.startswith("#")
            words = shlex.split(chunk.lstrip("#").strip())
            if not words:
                continue
            o = op(words[0])
            params: dict[str, Any] = {}
            for w in words[1:]:
                if "=" not in w:
                    raise DecodeError(f"{w!r} should be name=value", hint=f"e.g. {o.id} " +
                                      " ".join(f"{k}={v}" for k, v in o.params.items()))
                k, v = w.split("=", 1)
                if k not in o.params:
                    raise DecodeError(f"{o.id} has no setting {k!r}",
                                      hint=f"its settings: {', '.join(o.params) or 'none'}")
                params[k] = v
            steps.append(Step(o.id, params, enabled))
        return cls(steps, name)

    def text(self, sep: str = " | ") -> str:
        """The recipe as text (what :meth:`parse` reads)."""
        return sep.join(s.text() for s in self.steps)

    def add(self, op_id: str, **params: Any) -> "Recipe":
        """Add a step (returns the recipe, for chaining)."""
        o = op(op_id)
        bad = set(params) - set(o.params)
        if bad:
            raise DecodeError(f"{o.id} has no setting {', '.join(sorted(bad))}")
        self.steps.append(Step(o.id, params))
        return self

    def run(self, data: "bytes | str") -> RecipeResult:
        """Run every step in turn. A step that fails stops the chain; its ``error`` says why."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        cur = bytes(data)
        out = []
        broken = False
        for s in self.steps:
            if broken or not s.enabled:
                out.append(StepResult(s, None if broken else cur, None if not broken else "an earlier step failed"))
                continue
            try:
                cur = s.operation(cur, **s.params)
                out.append(StepResult(s, cur))
            except (DecodeError, HearthKeyError) as e:
                out.append(StepResult(s, None, e.message))
                broken = True
        return RecipeResult(bytes(data), out)

    def to_json(self) -> dict[str, Any]:
        return {"name": self.name, "steps": [{"op": s.op, "params": s.params, "enabled": s.enabled}
                                             for s in self.steps]}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Recipe":
        steps = []
        for s in data.get("steps", []):
            o = op(s["op"])
            steps.append(Step(o.id, {k: v for k, v in dict(s.get("params", {})).items() if k in o.params},
                              bool(s.get("enabled", True))))
        return cls(steps, str(data.get("name", "")))

    def __len__(self) -> int:
        return len(self.steps)

    def __repr__(self) -> str:
        return f"Recipe({self.text()!r})"


# ======================================================================== magic
@dataclass
class Magic:
    """What :func:`magic` found: the recipe, its output, how readable that is, and the other
    paths it looked at (``tried``)."""
    recipe: Recipe
    output: bytes
    score: float
    tried: int = 0


def magic(data: "bytes | str", depth: int = 6, width: int = 4) -> Magic:
    """Peel off layers of encoding automatically: try every decoder that could fit, keep the
    few most readable results, and repeat, up to ``depth`` layers. Returns the most readable
    path found (an empty recipe if nothing helped).

    It only tries decoders whose input could fit (Base64 needs Base64 characters, gunzip needs
    the gzip header...), so it's quick, but like any guess it can be wrong: check the steps.
    """
    if isinstance(data, str):
        data = data.encode("utf-8")
    start = bytes(data)
    beam: list[tuple[float, list[Step], bytes]] = [(readability(start), [], start)]
    best = beam[0]
    seen = {start}
    tried = 0
    for _ in range(depth):
        nxt: list[tuple[float, list[Step], bytes]] = []
        for _score, steps, cur in beam:
            if _strong_type(cur) and file_type(cur) in ("PNG image", "JPEG image", "GIF image", "PDF document"):
                continue                                    # a real file: nothing more to peel
            fitting = [o for o in OPS.values() if o.magic and _safe_fits(o, cur)]
            if len(fitting) > 1:                       # XOR guessing is the last resort
                fitting = [o for o in fitting if o.id != "xor_find"]
            for o in fitting:
                tried += 1
                try:
                    out = o(cur)
                except (DecodeError, HearthKeyError):
                    continue
                if not out or out in seen or len(out) > 64 * 1024 * 1024:
                    continue
                seen.add(out)
                score = readability(out)
                if o.id == "xor_find" and (score < 1.0 or printable_ratio(out) < 0.95):
                    continue                                # only a guess: keep it only if it reads like language
                if len(out) < len(cur) and printable_ratio(out) >= 0.95:
                    score += 0.1 + 0.3 * (1 - len(out) / len(cur))     # shorter and clean: a layer came off
                nxt.append((score, steps + [Step(o.id)], out))
        if not nxt:
            break
        nxt.sort(key=lambda t: (-t[0], len(t[1])))
        beam = nxt[:width]
        if beam[0][0] > best[0] + 0.05 or (beam[0][0] >= best[0] and file_type(beam[0][2])):
            best = beam[0]
    if best[1] and best[0] < readability(start) + 0.05:
        best = (readability(start), [], start)
    return Magic(Recipe(best[1]), best[2], best[0], tried)
