"""Parser mínimo de tablas Lua, el formato en que Lightroom Classic guarda los ajustes de revelado.

Ejemplo de entrada:  s = { Exposure2012 = -0.49, Look = { Name = "Adobe Color" }, ToneCurve = { 0, 0, 255, 255 } }
"""

from __future__ import annotations

import re
import zlib
from typing import Any

_TOKEN = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<comment>--[^\n]*)
  | (?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
  | (?P<num>-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<sym>[{}\[\]=,;])
    """,
    re.VERBOSE,
)

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "'": "'", "\\": "\\"}


def _unescape(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt.isdigit():
                m = re.match(r"\d{1,3}", s[i + 1 :])
                out.append(chr(int(m.group(0))))
                i += 1 + len(m.group(0))
                continue
            out.append(_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens, pos = [], 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"Carácter inesperado en la posición {pos}: {text[pos:pos + 20]!r}")
        pos = m.end()
        kind = m.lastgroup
        if kind in ("ws", "comment"):
            continue
        tokens.append((kind, m.group(0)))
    return tokens


class _Parser:
    def __init__(self, tokens: list[tuple[str, str]]):
        self.t = tokens
        self.i = 0

    def peek(self, offset: int = 0):
        j = self.i + offset
        return self.t[j] if j < len(self.t) else (None, None)

    def take(self, value: str | None = None):
        tok = self.peek()
        if value is not None and tok[1] != value:
            raise ValueError(f"Se esperaba {value!r} y llegó {tok[1]!r}")
        self.i += 1
        return tok

    def value(self) -> Any:
        kind, val = self.peek()
        if val == "{":
            return self.table()
        self.take()
        if kind == "str":
            return _unescape(val[1:-1])
        if kind == "num":
            f = float(val)
            return int(f) if re.fullmatch(r"-?\d+", val) else f
        if kind == "name":
            return {"true": True, "false": False, "nil": None}.get(val, val)
        raise ValueError(f"Valor inesperado {val!r}")

    def table(self) -> Any:
        self.take("{")
        keyed: dict[Any, Any] = {}
        array: list[Any] = []
        while self.peek()[1] != "}":
            kind, val = self.peek()
            if kind == "name" and self.peek(1)[1] == "=":
                self.take()
                self.take("=")
                keyed[val] = self.value()
            elif val == "[":
                self.take("[")
                key = self.value()
                self.take("]")
                self.take("=")
                keyed[key] = self.value()
            else:
                array.append(self.value())
            if self.peek()[1] in (",", ";"):
                self.take()
        self.take("}")
        if keyed:
            for idx, v in enumerate(array, start=1):
                keyed.setdefault(idx, v)
            return keyed
        return array


def parse_lua_table(text: str) -> Any:
    """Convierte 's = { ... }' (o solo '{ ... }') en dict/list de Python."""
    tokens = _tokenize(text)
    p = _Parser(tokens)
    if len(tokens) >= 2 and tokens[0][0] == "name" and tokens[1][1] == "=":
        p.i = 2
    return p.value()


def decode_settings_blob(raw: Any) -> str | None:
    """Los ajustes pueden venir como texto plano o comprimidos (4 bytes de longitud + zlib)."""
    if raw is None:
        return None
    if isinstance(raw, str):
        if raw.lstrip().startswith(("s =", "s=", "{")):
            return raw
        raw = raw.encode("latin-1", errors="ignore")
    if isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
        for start in (4, 0):
            try:
                return zlib.decompress(data[start:]).decode("utf-8", errors="replace")
            except zlib.error:
                continue
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None
    return None


def parse_settings(raw: Any) -> dict:
    text = decode_settings_blob(raw)
    if not text:
        return {}
    try:
        result = parse_lua_table(text)
    except ValueError:
        return {}
    return result if isinstance(result, dict) else {}
