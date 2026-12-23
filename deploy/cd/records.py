"""Shared envelope. Domain modules validate their own payloads."""
from datetime import datetime, timezone

KINDS = {"BuildEvidence", "Release", "Baseline", "Request", "Review",
         "Operation", "Snapshot", "Verification"}


def require(condition, code="invalid record"):
    if not condition:
        raise ValueError(code)


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate(row, kind):
    require(kind in KINDS and type(row) is dict and
            set(row) == {"kind", "schemaVersion", "createdAt", "source", "data"})
    require(row["kind"] == kind and type(row["schemaVersion"]) is int and row["schemaVersion"] == 1)
    require(type(row["source"]) is str and row["source"].strip() not in ("", "UNKNOWN"))
    stamp = row["createdAt"]
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    require(type(stamp) is str and datetime.strptime(stamp, fmt).strftime(fmt) == stamp)
    data = row["data"]
    require(type(data) is dict and data)
    if data.get("state") == "UNKNOWN":
        require(not data.get("success") and data.get("result") not in ("PASS", "SUCCEEDED"))
    return row


def record(kind, source, data):
    return validate(dict(kind=kind, schemaVersion=1, createdAt=utc(), source=source, data=data), kind)
