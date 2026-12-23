"""Restricted RFC 8785 (JCS) for jcs-v1 request digests.

The jcs-v1 domain has no floating point numbers: large identifiers travel as decimal
strings, so ES6 number formatting is never needed. Everything outside the domain is
rejected instead of being approximated. Keys sort by UTF-16 code units (RFC 8785 3.2.3).
"""
import hashlib
import json

MAX_INT = 2**53 - 1
MAX_DEPTH = 16
_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _fail(reason):
    raise ValueError("jcs: " + reason)


def _string(text):
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        _fail("lone surrogate")
    out = []
    for ch in text:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif ch < " ":
            out.append("\\u%04x" % ord(ch))
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _key(name):
    if type(name) is not str:
        _fail("non-string key")
    try:
        return name.encode("utf-16-be")
    except UnicodeEncodeError:
        _fail("lone surrogate")


def _emit(value, out, depth):
    if depth > MAX_DEPTH:
        _fail("too deep")
    if value is None:
        out.append("null")
    elif value is True:
        out.append("true")
    elif value is False:
        out.append("false")
    elif type(value) is int:
        if not -MAX_INT <= value <= MAX_INT:
            _fail("integer outside the exact range")
        out.append(str(value))
    elif type(value) is str:
        out.append(_string(value))
    elif type(value) is list:
        out.append("[")
        for i, item in enumerate(value):
            if i:
                out.append(",")
            _emit(item, out, depth + 1)
        out.append("]")
    elif type(value) is dict:
        out.append("{")
        for i, name in enumerate(sorted(value, key=_key)):
            if i:
                out.append(",")
            out.append(_string(name))
            out.append(":")
            _emit(value[name], out, depth + 1)
        out.append("}")
    else:
        _fail("unsupported type " + type(value).__name__)


def canonical(value):
    out = []
    _emit(value, out, 0)
    return "".join(out).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _pairs(pairs):
    row = {}
    for name, value in pairs:
        if name in row:
            _fail("duplicate key")
        row[name] = value
    return row


def _reject(token):
    _fail("number outside the jcs-v1 domain: " + token[:16])


def loads(raw):
    """Parse received bytes. Duplicate keys, floats, NaN and BOM are refused."""
    if type(raw) is not bytes or raw.startswith(b"\xef\xbb\xbf"):
        _fail("expected UTF-8 bytes without BOM")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _fail("invalid UTF-8")
    try:
        value = json.loads(text, object_pairs_hook=_pairs, parse_float=_reject, parse_constant=_reject)
    except json.JSONDecodeError:
        _fail("malformed JSON")
    canonical(value)
    return value
