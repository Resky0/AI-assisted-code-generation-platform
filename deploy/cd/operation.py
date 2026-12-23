"""Host environment exclusive lock, consumed requests and intent-first operation log (T030).

All state lives in a host-restricted directory independent of the four business volumes.
External actions persist an INTENT entry before running and a RESULT entry afterwards.
On restart, any unclosed INTENT forces site reconciliation; an unclosed open-write intent
becomes UNKNOWN and once writeOpenState is OPEN it can never be reset to CLOSED.
"""
import json
import os
import re
from pathlib import Path

from . import jcs
from . import request as rq
from .records import require

WRITE_STATES = ("CLOSED", "OPEN", "UNKNOWN")
TERMINALS = ("SUCCEEDED", "BLOCKED", "FAILED_RESTORED", "MANUAL_REQUIRED")
PHASES = ("ADMITTED", "PREFLIGHT", "DRAINING", "FROZEN", "ORIGINAL_VERIFY", "SWITCHING",
          "TARGET_VERIFY", "ROUTE_VERIFY", "OPENING_WRITE", "RECOVERING", "CLOSED", "MANUAL")
_OP_ID = re.compile(r"[1-9][0-9]{0,19}-[1-9][0-9]{0,19}")


def _atomic_write(path, data):
    tmp = path.with_name(path.name + ".tmp")
    raw = jcs.canonical(data)
    with tmp.open("wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _append_line(path, entry):
    raw = jcs.canonical(entry) + b"\n"
    with path.open("ab") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def _read_lines(path):
    if not path.is_file():
        return []
    return [jcs.loads(line) for line in path.read_bytes().splitlines() if line]


def validate_entry(row):
    keys = {"schemaVersion", "createdAt", "source", "operationId", "sequence", "entryType",
            "phase", "fromVersion", "toVersion", "observedVersion", "attribution", "startedAt",
            "deadlineAt", "writeOpenState", "recoveryCount", "nextOwner", "requestDigest", "terminal"}
    require(type(row) is dict and set(row) == keys, "operation fields")
    require(type(row["schemaVersion"]) is int and row["schemaVersion"] == 1, "operation schema")
    rq.parse_time(row["createdAt"], "operation createdAt")
    require(type(row["source"]) is str and row["source"].strip() not in ("", "UNKNOWN"), "operation source")
    require(type(row["operationId"]) is str and _OP_ID.fullmatch(row["operationId"]), "operation id")
    require(type(row["sequence"]) is int and row["sequence"] >= 1, "operation sequence")
    require(row["entryType"] in ("INTENT", "RESULT"), "operation entry type")
    require(row["phase"] in PHASES, "operation phase")
    rq._match(rq._RELEASE, row["fromVersion"], "from version")
    rq._match(rq._RELEASE, row["toVersion"], "to version")
    require(row["observedVersion"] == "UNKNOWN" or rq._RELEASE.fullmatch(row["observedVersion"]),
            "observed version")
    require(type(row["attribution"]) is str and row["attribution"].strip() != "", "attribution")
    rq.parse_time(row["startedAt"], "startedAt")
    rq.parse_time(row["deadlineAt"], "deadlineAt")
    require(row["writeOpenState"] in WRITE_STATES, "writeOpenState")
    require(type(row["recoveryCount"]) is int and 0 <= row["recoveryCount"] <= 1, "recoveryCount")
    require(type(row["nextOwner"]) is str and row["nextOwner"].strip() != "", "nextOwner")
    rq._match(rq._HEX, row["requestDigest"], "requestDigest")
    require(row["terminal"] is None or row["terminal"] in TERMINALS, "terminal")
    return row


class OperationStore:
    def __init__(self, root_dir, environment, *, source="cd-host-executor"):
        require(environment in rq.ENVIRONMENTS, "unknown environment")
        self.root = Path(root_dir).resolve()
        self.environment = environment
        self.source = source
        self.ops_dir = self.root / "ops"
        self.lock_file = self.root / f"lock-{environment}.json"
        self.consumed_file = self.root / f"consumed-{environment}.json"
        self.ops_dir.mkdir(parents=True, exist_ok=True)
        if not self.consumed_file.is_file():
            _atomic_write(self.consumed_file, {})

    def _consumed(self):
        return jcs.loads(self.consumed_file.read_bytes())

    def _op_file(self, operation_id):
        require(type(operation_id) is str and _OP_ID.fullmatch(operation_id), "operation id")
        return self.ops_dir / f"{operation_id}.jsonl"

    def history(self, operation_id):
        rows = _read_lines(self._op_file(operation_id))
        for i, row in enumerate(rows, start=1):
            validate_entry(row)
            require(row["sequence"] == i, "operation sequence gap")
        return rows

    def current_lock(self):
        if not self.lock_file.is_file():
            return None
        return jcs.loads(self.lock_file.read_bytes())

    def _ever_opened(self, rows):
        return any(r["writeOpenState"] == "OPEN" for r in rows)

    def _unclosed_intent(self, rows):
        return bool(rows) and rows[-1]["entryType"] == "INTENT"

    def admit(self, req, *, started_at, deadline_at, next_owner):
        """Consume request once under exclusive environment lock. Replays return existing record."""
        req = rq.validate(req)
        require(req["environment"]["name"] == self.environment, "wrong store environment")
        op_id = req["requestId"]
        consumed = self._consumed()
        if op_id in consumed:
            require(consumed[op_id] == req["digest"], "request digest conflict")
            rows = self.history(op_id)
            require(rows, "consumed operation missing history")
            return "ALREADY_ACCEPTED", rows[-1]

        # Exclusive lock file creation prevents two operations entering concurrently.
        lock_doc = dict(operationId=op_id, requestDigest=req["digest"], startedAt=started_at,
                        environment=self.environment)
        try:
            with self.lock_file.open("xb") as handle:
                handle.write(jcs.canonical(lock_doc))
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError:
            raise ValueError("environment lock busy") from None

        try:
            consumed[op_id] = req["digest"]
            _atomic_write(self.consumed_file, consumed)
            entry = validate_entry(dict(
                schemaVersion=1,
                createdAt=started_at,
                source=self.source,
                operationId=op_id,
                sequence=1,
                entryType="RESULT",
                phase="ADMITTED",
                fromVersion=req["expectedBaseline"]["version"],
                toVersion=req["target"]["releaseId"],
                observedVersion=req["expectedBaseline"]["version"],
                attribution="accepted",
                startedAt=started_at,
                deadlineAt=deadline_at,
                writeOpenState="CLOSED",
                recoveryCount=0,
                nextOwner=next_owner,
                requestDigest=req["digest"],
                terminal=None,
            ))
            _append_line(self._op_file(op_id), entry)
            return "ACCEPTED", entry
        except Exception:
            try:
                self.lock_file.unlink()
            except OSError:
                pass
            raise

    def record_intent(self, operation_id, phase, *, at, write_opening=False, attribution="intent",
                      next_owner=None):
        """Persist intent BEFORE executing an external mutation."""
        lock = self.current_lock()
        require(lock is not None and lock["operationId"] == operation_id, "lock not held")
        rows = self.history(operation_id)
        require(rows and rows[-1]["terminal"] is None, "operation already finished")
        require(not self._unclosed_intent(rows), "previous intent unclosed; reconcile first")
        prev = rows[-1]
        if write_opening:
            write_state = "OPEN" if prev["writeOpenState"] == "OPEN" else "UNKNOWN"
        else:
            write_state = prev["writeOpenState"]
        entry = validate_entry(dict(
            prev,
            createdAt=at,
            sequence=prev["sequence"] + 1,
            entryType="INTENT",
            phase=phase,
            attribution=attribution,
            writeOpenState=write_state,
            nextOwner=next_owner or prev["nextOwner"],
        ))
        _append_line(self._op_file(operation_id), entry)
        return entry

    def record_result(self, operation_id, phase, *, at, observed_version, attribution,
                      write_open_state=None, terminal=None, next_owner=None, increment_recovery=False):
        lock = self.current_lock()
        require(lock is not None and lock["operationId"] == operation_id, "lock not held")
        rows = self.history(operation_id)
        require(rows and rows[-1]["terminal"] is None, "operation already finished")
        prev = rows[-1]
        next_write = prev["writeOpenState"] if write_open_state is None else write_open_state
        require(next_write in WRITE_STATES, "writeOpenState")
        if self._ever_opened(rows):
            require(next_write != "CLOSED", "cannot reset writeOpenState after OPEN")
        rec_count = prev["recoveryCount"] + (1 if increment_recovery else 0)
        require(rec_count <= 1, "at most one automatic recovery allowed")
        entry = validate_entry(dict(
            prev,
            createdAt=at,
            sequence=prev["sequence"] + 1,
            entryType="RESULT",
            phase=phase,
            observedVersion=observed_version,
            attribution=attribution,
            writeOpenState=next_write,
            recoveryCount=rec_count,
            nextOwner=next_owner or prev["nextOwner"],
            terminal=terminal,
        ))
        _append_line(self._op_file(operation_id), entry)
        if terminal in ("SUCCEEDED", "BLOCKED", "FAILED_RESTORED"):
            self.lock_file.unlink()
        return entry

    def recover_after_restart(self):
        """After restart, detect any unclosed operation or dangling intent and require inspection."""
        lock = self.current_lock()
        if lock is None:
            return None
        op_id = lock["operationId"]
        rows = self.history(op_id)
        if not rows:
            return dict(operationId=op_id, needsReconciliation=True, observedVersion="UNKNOWN",
                        writeOpenState="UNKNOWN", phase="MANUAL")
        last = rows[-1]
        dangling = last["entryType"] == "INTENT"
        write_state = last["writeOpenState"]
        if dangling and last["phase"] == "OPENING_WRITE" and write_state != "OPEN":
            write_state = "UNKNOWN"
        observed = "UNKNOWN" if dangling else last["observedVersion"]
        return dict(
            operationId=op_id,
            needsReconciliation=dangling or last["terminal"] in (None, "MANUAL_REQUIRED"),
            danglingIntent=dangling,
            phase=last["phase"],
            observedVersion=observed,
            writeOpenState=write_state,
            terminal=last["terminal"],
            nextOwner=last["nextOwner"],
        )

    def status(self, operation_id):
        rows = self.history(operation_id)
        require(rows, "operation not found")
        last = rows[-1]
        dangling = last["entryType"] == "INTENT"
        return dict(
            operationId=last["operationId"],
            sequence=last["sequence"],
            phase=last["phase"],
            observedVersion="UNKNOWN" if dangling else last["observedVersion"],
            attribution=last["attribution"],
            writeOpenState=last["writeOpenState"],
            recoveryCount=last["recoveryCount"],
            terminal=last["terminal"],
            nextOwner=last["nextOwner"],
            needsReconciliation=dangling or last["terminal"] == "MANUAL_REQUIRED",
        )
