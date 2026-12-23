"""US2 approval contract tests (T021). No GitHub, SSH, engine or network access."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import _cd
from cd import baseline as bl
from cd import jcs
from cd import request as rq
from cd import review as rv
from cd_drill import execute
from cd_lab import t02
from cd_lab.fixtures import Lab
from cd_lab.t02 import (ENV_ID, INITIATOR, NOW, REVIEWER, approved, fields, host_baseline, policy,
                        run_identity, stage)

# RFC 8785 section 3.2.3 sorting sample: UTF-16 order puts U+1F600 before U+FB33.
RFC_SORT = ('{"\\u20ac":"Euro Sign","\\r":"Carriage Return","\\ufb33":"Hebrew Letter Dalet With Dagesh",'
            '"1":"One","\\ud83d\\ude00":"Emoji: Grinning Face","\\u0080":"Control",'
            '"\\u00f6":"Latin Small Letter O With Diaeresis"}')
RFC_SORT_BYTES = (b'{"\\r":"Carriage Return","1":"One","\xc2\x80":"Control",'
                  b'"\xc3\xb6":"Latin Small Letter O With Diaeresis","\xe2\x82\xac":"Euro Sign",'
                  b'"\xf0\x9f\x98\x80":"Emoji: Grinning Face","\xef\xac\xb3":"Hebrew Letter Dalet With Dagesh"}')
# RFC 8785 section 3.2.2 sample without the numbers member, which jcs-v1 excludes.
RFC_STRING = '{"string":"\\u20ac$\\u000F\\u000aA\'\\u0042\\u0022\\u005c\\\\\\"\\/","literals":[null,true,false]}'
RFC_STRING_BYTES = b'{"literals":[null,true,false],"string":"\xe2\x82\xac$\\u000f\\nA\'B\\"\\\\\\\\\\"/"}'
# Shared vector. Pre-audit, the approved job and the host must all reproduce this digest.
VECTOR_DIGEST = "f7ba31d087ddae219a751b4e69272b5e9f4e539b88b9ce9fcd349a091f0610c3"


def shuffled(raw):
    """Same request, different bytes: reversed keys, reversed sets, pretty printed."""
    def flip(value):
        if type(value) is dict:
            return {k: flip(value[k]) for k in reversed(list(value))}
        return [flip(v) for v in value] if type(value) is list else value
    row = flip(json.loads(raw))
    row["dataOperations"].reverse()
    return json.dumps(row, ensure_ascii=True, indent=2).encode()


class Jcs(unittest.TestCase):
    def test_rfc_vectors(self):
        self.assertEqual(jcs.canonical(jcs.loads(RFC_SORT.encode())), RFC_SORT_BYTES)
        self.assertEqual(jcs.canonical(jcs.loads(RFC_STRING.encode())), RFC_STRING_BYTES)

    def test_domain(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":1.0}', b'{"a":1e3}', b'{"a":NaN}', b'{"a":"\\ud800"}',
                    b'{"\\udc00":1}', b'\xef\xbb\xbf{}', b'{"a":9007199254740992}', b'{"a":"\xff"}', b'{'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                jcs.loads(raw)
        for value in (1.5, float("nan"), {1: "a"}, (1,), {"a": b"x"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                jcs.canonical(value)
        self.assertEqual(jcs.canonical({"b": [2, 1], "a": "中文"}), '{"a":"中文","b":[2,1]}'.encode())


class Requests(unittest.TestCase):
    def setUp(self):
        self.base = host_baseline()
        self.req = rq.build(fields(self.base))

    def test_shared_vector_and_three_parties(self):
        raw = rq.encode(self.req)
        self.assertEqual(self.req["digest"], VECTOR_DIGEST)
        preaudit, executor, host = rq.validate(self.req), rq.parse(raw), rq.parse(shuffled(raw))
        self.assertEqual({preaudit["digest"], executor["digest"], host["digest"]}, {VECTOR_DIGEST})
        self.assertEqual(rq.encode(host), raw)
        # The digest excludes itself and is a lowercase SHA-256 over the canonical remainder.
        body = {k: v for k, v in self.req.items() if k != "digest"}
        self.assertEqual(hashlib.sha256(jcs.canonical(body)).hexdigest(), VECTOR_DIGEST)

    def test_ordered_array_and_unknown_rule(self):
        row = json.loads(rq.encode(self.req))
        row["recoveryTarget"]["checks"].reverse()
        with self.assertRaises(ValueError):
            rq.parse(jcs.canonical(row))
        for change in (dict(digestRule="jcs-v2"), dict(extra=1), dict(schemaVersion=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                rq.parse(jcs.canonical(row | change))
        row = json.loads(rq.encode(self.req))
        row["environment"]["hostKeyVersion"] = "1"
        with self.assertRaises(ValueError):
            rq.parse(jcs.canonical(row))

    def test_data_scope(self):
        for key in rq.DATA_ITEM:
            ops = fields(self.base)["dataOperations"]
            del ops[0][key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                rq.build(fields(self.base, dataOperations=ops))
        ops = fields(self.base)["dataOperations"]
        for bad in (dict(scope="*"), dict(scope="all/rows"), dict(resource="file:/etc"), dict(access="write"),
                    dict(environment="production"), dict(resource="redis:quota", scope="prefix:quota")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rq.build(fields(self.base, dataOperations=[ops[0] | bad] + ops[1:]))
        for bad in ([], ops + [ops[0]], ops + [ops[0] | dict(scope="other-rows")]):
            with self.assertRaises(ValueError):
                rq.build(fields(self.base, dataOperations=bad))

    def test_actions(self):
        recover = rq.build(fields(self.base, action="recover"))
        self.assertIsNone(recover["recoveryTarget"])
        for change in (dict(incidentRef=None), dict(waivedChecks=[]),
                       dict(waivedChecks=[dict(probe="login.*", failure="HTTP_5XX")]),
                       dict(waivedChecks=[dict(probe="data.mysql", failure="HTTP_5XX")])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                rq.build(fields(self.base, action="recover", **change))
        for change in (dict(recoveryTarget=None), dict(waivedChecks=[dict(probe="login.a", failure="TIMEOUT")]),
                       dict(target="A"),
                       dict(maintenanceWindow=dict(start=t02.START, end="2026-12-24T03:05:00Z")),
                       dict(expiresAt="2026-12-24T03:30:00Z"), dict(initiator=dict(id="501", login="a b"))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                rq.build(fields(self.base, **change))

    def test_summary_is_redacted(self):
        text = json.dumps(rq.summary(self.req), ensure_ascii=False)
        self.assertIn(self.req["digest"], text)
        for marker in ("lab-host.internal", "/var/lib", "private"):
            self.assertNotIn(marker, text)
        for item in self.req["dataOperations"]:
            self.assertIn(item["resource"], text)


class Baselines(unittest.TestCase):
    def test_baseline_rules(self):
        base = host_baseline()
        exported = bl.export(base)
        self.assertNotIn("private", exported)
        with self.assertRaises(ValueError):
            bl.validate(base)
        req = rq.build(fields(base))
        bl.check_request(req, exported)
        for broken in (None, bl.export(host_baseline(operationState="OPEN")),
                       bl.export(host_baseline(operationState="UNKNOWN")),
                       bl.export(host_baseline(health=dict(at=t02.CREATED, result="UNKNOWN"))),
                       bl.export(host_baseline(hostKeyVersion=2)), bl.export(host_baseline(generation=2)),
                       bl.export(host_baseline(volumeFingerprint="sha256:" + "0" * 64)),
                       bl.export(host_baseline(config=t02.config("B")))):
            with self.assertRaises(ValueError):
                bl.check_request(req, broken)

    def test_round_trip_invalidates(self):
        base = host_baseline()
        req = rq.build(fields(base))
        b = bl.advance(base, t02.release("B"), t02.config("B"), req["requestId"], NOW)
        a = bl.advance(b, t02.release("A"), t02.config("A"), "900001-4250", NOW)
        self.assertEqual((a["stableVersion"], a["generation"]), (base["stableVersion"], 3))
        with self.assertRaises(ValueError):
            bl.check_request(req, bl.export(a))


class Reviews(unittest.TestCase):
    def setUp(self):
        self.base, self.audit, self.req, self.raw, self.archive = stage()
        self.bound = self.audit.bindings[self.req["requestId"]]

    def decide(self, approvals=None, pol=None, now=NOW, req=None, run=None):
        log = self.audit.snapshot("executor", now)
        return rv.decide(req or self.req, self.bound, run or run_identity(),
                         approved() if approvals is None else approvals, pol or policy(), log, now)

    def test_decisions(self):
        review = self.decide()
        self.assertEqual((review["decision"], review["revocation"], review["reviewerIds"]),
                         ("APPROVED", "VALID", [REVIEWER]))
        self.assertNotIn("approvedAt", review)
        self.assertEqual(review["collectedAt"], NOW)
        self.assertEqual(self.decide([])["decision"], "PENDING")
        self.assertEqual(self.decide(approved(env="78"))["decision"], "PENDING")
        self.assertEqual(self.decide(approved() + approved(t02.SECOND, "rejected"))["decision"], "REJECTED")
        expired = self.decide(now=t02.EXPIRES)
        self.assertEqual(expired["decision"], "EXPIRED")
        self.assertFalse(rv.allowed(self.req, expired, "credential", t02.EXPIRES))

    def test_identity_and_policy(self):
        for approvals in (approved("999"), approved(INITIATOR)):
            with self.subTest(approvals=approvals), self.assertRaises(ValueError):
                self.decide(approvals)
        with self.assertRaises(ValueError):
            self.decide(run=run_identity(attempt=2))
        for pol in (policy() | dict(version="policy-2"), policy() | dict(environmentId="78"),
                    policy() | dict(reviewers=[REVIEWER]), policy("personal"),
                    policy("personal") | dict(enabledRef=None)):
            with self.subTest(pol=pol), self.assertRaises(ValueError):
                self.decide(pol=pol)

    def test_personal_mode(self):
        base, audit, req, raw, archive = stage(mode="personal")
        bound = audit.bindings[req["requestId"]]
        log = audit.snapshot("host", NOW)
        review = rv.decide(req, bound, run_identity(), approved(INITIATOR), policy("personal"), log, NOW)
        self.assertEqual(review["decision"], "APPROVED")
        self.assertTrue(rv.allowed(req, review, "connect", NOW))
        self.assertEqual(rv.decide(req, bound, run_identity(), [], policy("personal"), log, NOW)["decision"],
                         "PENDING")
        with self.assertRaises(ValueError):
            rv.decide(req, bound, run_identity(), approved(INITIATOR), policy(), log, NOW)

    def test_revocation_by_stage(self):
        stages = rv.STAGES
        self.assertTrue(all(rv.allowed(self.req, self.decide(), s, NOW) for s in stages))
        self.audit.revoke("revocation", self.req, "SWITCH", REVIEWER)
        review = self.decide()
        self.assertEqual(review["revocation"], "SWITCH_REVOKED")
        self.assertEqual([s for s in stages if rv.allowed(self.req, review, s, NOW)], ["recover"])
        self.audit.revoke("revocation", self.req, "ALL", REVIEWER)
        self.audit.revoke("revocation", self.req, "SWITCH", REVIEWER)
        review = self.decide()
        self.assertEqual(review["revocation"], "ALL_REVOKED")
        self.assertFalse(any(rv.allowed(self.req, review, s, NOW) for s in stages))

    def test_switch_only_without_permit_is_total(self):
        base, audit, req, raw, archive = stage(action="recover")
        audit.revoke("revocation", req, "SWITCH", REVIEWER)
        log = audit.snapshot("host", NOW)
        review = rv.decide(req, audit.bindings[req["requestId"]], run_identity(), approved(), policy(), log, NOW)
        self.assertEqual(review["revocation"], "ALL_REVOKED")

    def test_unknown_revocation_state(self):
        def broken(change):
            audit = copy.deepcopy(self.audit)
            change(audit)
            log = audit.snapshot("executor", NOW)
            return rv.revocation_state(self.req, log, policy(), NOW)[0]
        cases = {
            "unreachable": lambda a: setattr(a, "available", False),
            "unhealthy": lambda a: setattr(a, "healthy", False),
            "pending": lambda a: a.revoke("revocation", self.req, "ALL", REVIEWER, status="PENDING"),
            "failed": lambda a: a.revoke("revocation", self.req, "SWITCH", REVIEWER, status="FAILED"),
            "operator": lambda a: a.revoke("revocation", self.req, "ALL", INITIATOR),
            "gap": lambda a: (a.revoke("revocation", self.req, "ALL", REVIEWER),
                              a.events[0].update(sequence=2)),
            "digest": lambda a: (a.revoke("revocation", self.req, "ALL", REVIEWER),
                                 a.events[0].update(digest="0" * 64)),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.assertEqual(broken(change), "UNKNOWN")
        stale = self.audit.snapshot("executor", "2026-12-24T03:09:54Z")
        self.assertEqual(rv.revocation_state(self.req, stale, policy(), NOW)[0], "UNKNOWN")
        future = self.audit.snapshot("executor", "2026-12-24T03:10:01Z")
        self.assertEqual(rv.revocation_state(self.req, future, policy(), NOW)[0], "UNKNOWN")
        state, ref = rv.revocation_state(self.req, self.audit.snapshot("host", NOW), policy(), NOW)
        self.assertEqual((state, ref), ("VALID", dict(version="d" * 40, checkedAt=NOW)))

    def test_no_cached_review_or_short_window(self):
        review = self.decide()
        self.assertFalse(rv.allowed(self.req, review, "connect", "2026-12-24T03:10:05Z"))
        early = self.decide(now="2026-12-24T02:59:00Z")
        self.assertTrue(rv.allowed(self.req, early, "connect", "2026-12-24T02:59:00Z"))
        self.assertFalse(rv.allowed(self.req, early, "switch", "2026-12-24T02:59:00Z"))
        late = self.decide(now="2026-12-24T03:50:01Z")
        self.assertFalse(rv.allowed(self.req, late, "switch", "2026-12-24T03:50:01Z"))

    def test_changed_content_after_approval(self):
        """T02-D and T02-E: every change needs a new request, the old binding never matches."""
        ops = fields(self.base)["dataOperations"]
        changes = (dict(dataOperations=ops[:-1]),
                   dict(maintenanceWindow=dict(start=t02.START, end="2026-12-24T04:30:00Z")),
                   dict(approvalPolicyVersion="policy-2"),
                   dict(recoveryTarget=fields(self.base)["recoveryTarget"] | dict(checks=["data", "containers"])))
        for change in changes:
            changed = rq.build(fields(self.base, **change))
            self.assertNotEqual(changed["digest"], self.req["digest"])
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                self.decide(req=changed)
        recover = rq.build(fields(self.base, action="recover"))
        wider = rq.build(fields(self.base, action="recover", waivedChecks=recover["waivedChecks"] + [
            dict(probe="frontend.home", failure="HTTP_5XX")]))
        self.assertNotEqual(recover["digest"], wider["digest"])
        replaced = rq.encode(rq.build(fields(self.base, target="C")))
        for raw, archive in ((replaced, self.archive), (self.raw, "880009"), (self.raw + b" ", self.archive)):
            with self.assertRaises(ValueError):
                rq.verify_binding(raw, self.bound, archive)
        self.assertEqual(rq.verify_binding(self.raw, self.bound, self.archive)["digest"], self.req["digest"])


class Drill(unittest.TestCase):
    def test_t02(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab = Lab(Path(tmp))
            metrics = t02.run(lab)
            lab.clean(lab.volumes)
        self.assertEqual(metrics, {"count": 21, "blocked": 27})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(execute(root, "prepare", "all"), 0)
            self.assertEqual(execute(root, "run", "T02"), 0)
            self.assertEqual(execute(root, "report", "T02"), 0)


class PreAuditAndTransport(unittest.TestCase):
    def test_prepare_deployment_and_summary(self):
        import prepare_deployment as prep
        from cd_lab import approval_flow as af
        with tempfile.TemporaryDirectory() as tmp:
            world = af.LabWorld(Path(tmp))
            req, raw, archive, bound = world.prepare_and_bind()
            md = prep.render_summary(req, bound)
            for expected in (archive, req["digest"], "backup-read", "isolated-restore",
                             "reconcile-read", "probe-write", "明确排除业务数据自动恢复"):
                self.assertIn(expected, md)
            # Deploy rejects non-main SHA; rollback rejects non-history release.
            bad_rel = dict(world.releases[t02.release("B")], sourceSha="0" * 40)
            with self.assertRaises(ValueError):
                prep.prepare(
                    preaudit_reader=world, release_record=bad_rel, main_sha=t02.SHAS["B"],
                    stable_history={t02.release("A")}, action="deploy",
                    environment=dict(id=t02.ENV_ID, name="cd-lab", hostAlias="lab-host", hostKeyVersion=1),
                    initiator=dict(id=t02.INITIATOR, login="lab-initiator"),
                    source=dict(repositoryId=t02.RID, runId="5001", workflow=rq.WORKFLOW, sha=t02.SHAS["B"], attempt=1),
                    window=dict(start=t02.START, end=t02.END),
                    maintenance=dict(reason="x", impact="x", risk="x", unlockScope="x"),
                    expires_at=t02.EXPIRES, created_at=t02.CREATED,
                )

    def test_ssh_client_hardening_and_key_cleanup(self):
        from cd import ssh_client as ssh
        from cd_lab import approval_flow as af
        # Unknown fingerprint and wildcard known_hosts are refused before running SSH.
        called = []
        with tempfile.TemporaryDirectory() as tmp:
            for kh, fp in ((af.KNOWN_HOSTS, "SHA256:" + "z" * 43),
                           (f"* ssh-ed25519 {af.HOST_KEY_B64}\n", af.HOST_FP)):
                with self.assertRaises(ValueError):
                    ssh.send(
                        user="cd-submit", host="lab-host", private_key="secret-key",
                        known_hosts=kh, expected_fingerprint=fp, command="status",
                        payload={"operationId": "1-1", "oidcToken": "t"},
                        runner=lambda *a: called.append(a), temp_root=tmp,
                    )
            self.assertEqual(called, [])
            self.assertEqual(list(Path(tmp).iterdir()), [])
            # Exception during runner still wipes and removes temporary key directory.
            seen_key = []

            def boom(args, _payload, _timeout):
                key_path = Path(args[args.index("-i") + 1])
                seen_key.append(key_path)
                self.assertTrue(key_path.is_file())
                for flag in ("-T", "-x", "-a", "StrictHostKeyChecking=yes", "ForwardAgent=no",
                             "ForwardX11=no", "ClearAllForwardings=yes", "RequestTTY=no"):
                    self.assertIn(flag, args)
                self.assertEqual(args[-1], "cd-submit@lab-host")
                raise RuntimeError("transport dropped")

            with self.assertRaises(RuntimeError):
                ssh.send(
                    user="cd-submit", host="lab-host", private_key="secret-key",
                    known_hosts=af.KNOWN_HOSTS, expected_fingerprint=af.HOST_FP,
                    command="status", payload={"operationId": "1-1", "oidcToken": "t"},
                    runner=boom, temp_root=tmp,
                )
            self.assertFalse(seen_key[0].exists())
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_operation_store_lock_restart_and_write_open_invariants(self):
        from cd import operation as op
        with tempfile.TemporaryDirectory() as tmp:
            store = op.OperationStore(Path(tmp), "cd-lab")
            req = rq.build(fields(host_baseline()))
            status1, e1 = store.admit(req, started_at=NOW, deadline_at=t02.EXPIRES, next_owner="oncall")
            self.assertEqual((status1, e1["sequence"], e1["writeOpenState"]), ("ACCEPTED", 1, "CLOSED"))
            # Replay returns existing record; digest conflict is rejected.
            status2, e2 = store.admit(req, started_at=NOW, deadline_at=t02.EXPIRES, next_owner="oncall")
            self.assertEqual((status2, e2["sequence"]), ("ALREADY_ACCEPTED", 1))
            conflict = rq.build(fields(host_baseline(), target="C"))
            with self.assertRaises(ValueError):
                store.admit(conflict, started_at=NOW, deadline_at=t02.EXPIRES, next_owner="oncall")
            # Second concurrent operation blocked by exclusive lock.
            other = rq.build(fields(host_baseline(), source=dict(
                repositoryId=t02.RID, runId="9999", workflow=rq.WORKFLOW, sha=t02.SHAS["C"], attempt=1),
                requestId=t02.RID + "-9999"))
            with self.assertRaises(ValueError):
                store.admit(other, started_at=NOW, deadline_at=t02.EXPIRES, next_owner="oncall")
            # Unclosed open-write intent becomes UNKNOWN after restart.
            store.record_intent(req["requestId"], "OPENING_WRITE", at=NOW, write_opening=True)
            restarted = op.OperationStore(Path(tmp), "cd-lab")
            rec = restarted.recover_after_restart()
            self.assertTrue(rec["needsReconciliation"] and rec["danglingIntent"])
            self.assertEqual((rec["observedVersion"], rec["writeOpenState"]), ("UNKNOWN", "UNKNOWN"))
            # Once writeOpenState reaches OPEN, resetting back to CLOSED is forbidden.
            restarted.record_result(req["requestId"], "OPENING_WRITE", at=NOW,
                                    observed_version=req["target"]["releaseId"],
                                    attribution="opened", write_open_state="OPEN")
            with self.assertRaises(ValueError):
                restarted.record_result(req["requestId"], "CLOSED", at=NOW,
                                        observed_version=req["target"]["releaseId"],
                                        attribution="bad-reset", write_open_state="CLOSED")

    def test_oidc_and_receiver_cross_request_isolation(self):
        from cd import identity as idn
        from cd_lab import approval_flow as af
        with tempfile.TemporaryDirectory() as tmp:
            world = af.LabWorld(Path(tmp))
            req, raw, archive, _ = world.prepare_and_bind()
            # Valid audience CANNOT substitute for missing environment approval.
            world.approvals_map[req["source"]["runId"]] = []
            res = world.execute_via_ssh(raw, archive)
            self.assertEqual(res["status"], "BLOCKED")
            self.assertEqual(world.preflights, 0)
            # Wrong branch in OIDC token rejected on host.
            world.approvals_map[req["source"]["runId"]] = approved()
            bad_tok = world.make_token(req, branch="dev")
            res_branch = world.execute_via_ssh(raw, archive, token=bad_tok)
            self.assertEqual(res_branch["status"], "BLOCKED")
            self.assertEqual(world.preflights, 0)
            # Accept valid request, then reject cross-request status query & unknown fields.
            res_ok = world.execute_via_ssh(raw, archive)
            self.assertEqual(res_ok["status"], "ACCEPTED")
            other_req = rq.build(fields(world.base, source=dict(
                repositoryId=t02.RID, runId="7777", workflow=rq.WORKFLOW, sha=t02.SHAS["B"], attempt=1),
                requestId=t02.RID + "-7777"))
            with self.assertRaises(ValueError):
                world.receiver.handle_bytes(jcs.canonical({
                    "command": "status",
                    "payload": {"operationId": req["requestId"], "oidcToken": world.make_token(other_req)},
                }))
            with self.assertRaises(ValueError):
                world.receiver.handle_bytes(jcs.canonical({
                    "command": "status",
                    "payload": {"operationId": req["requestId"], "oidcToken": world.make_token(req), "extra": 1},
                }))
            # Separated read identity refuses wrong scope and failed renewal.
            ident = idn.ReadIdentity("ghcr", expires_at=100, now_fn=lambda: 100, renew_fn=lambda _s: 90)
            with self.assertRaises(ValueError):
                ident.read("revocation", lambda: None)
            with self.assertRaises(ValueError):
                ident.read("ghcr", lambda: None)

    def test_approval_flow_report_t02_a_to_f(self):
        from cd_lab import approval_flow as af
        with tempfile.TemporaryDirectory() as tmp:
            report = af.run_report(Path(tmp))
        self.assertEqual(tuple(report["subscenarios"]), af.SUBSCENARIOS)
        self.assertEqual((report["legalPreflights"], report["unauthorizedOps"]), (1, 0))
        for code in af.SUBSCENARIOS:
            entry = report["subscenarios"][code]
            self.assertEqual(entry["status"], "PASS")
            self.assertEqual(set(entry["partyChecks"]), {"preaudit", "executor", "host"})
            self.assertEqual(entry["unauthorizedOps"], 0)


if __name__ == "__main__":
    unittest.main()
