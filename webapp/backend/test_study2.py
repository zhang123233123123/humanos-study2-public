"""Synthetic fixtures only. No real model, Feishu account, or existing SQLite files."""

import base64
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from backend.app.application.study2.contracts import *
from backend.app.application.study2.service import StudyService
from backend.app.application.study2.progress_draft import extract_progress
from backend.app.application.study2 import profiles, prompts
from backend.app.infrastructure.study2_runtime import verify_actor
from backend.app.infrastructure.study2_feishu import Feishu, send_due


def profile_raw():
    return {
        "confirmed": True,
        "answers": {
            "1a": {"status": "explicit", "value": ["morning"]},
            "1b": {"status": "no_preference"},
            "2": {"status": "explicit", "value": "effortful_first"},
            "3a": {"status": "explicit", "value": "45"},
            "3b": {"status": "explicit", "value": "split"},
            "4a": {"status": "explicit", "value": "scheduled"},
            "4b": {"status": "explicit", "value": "10_15"},
            "5": {"status": "explicit", "value": "concentrate"},
        },
    }


def at(clock):
    return "2026-12-09T" + clock + ":00+08:00"


def fixture():
    return {
        "tasks": [
            {
                "id": "t1",
                "title": "阅读",
                "remaining_minutes": 60,
                "target_minutes": 60,
                "deadline_at": at("21:00"),
                "priority": 2,
                "effort": 3,
                "depends_on": [],
            },
            {
                "id": "t2",
                "title": "写作",
                "remaining_minutes": 60,
                "target_minutes": 60,
                "deadline_at": at("21:00"),
                "priority": 2,
                "effort": 4,
                "depends_on": [],
            },
        ],
        "availability": [{"start_at": at("09:00"), "end_at": at("21:00")}],
        "fixed_events": [
            {"start_at": at("12:00"), "end_at": at("13:00"), "title": "午休"}
        ],
    }


class Clock:
    value = at("08:00")

    def __call__(self):
        return self.value


class FakeModel:
    """Injected deterministic model, never referenced by production runtime."""

    ask = True

    def __init__(self):
        self.calls = []

    def __call__(self, messages):
        self.calls.append(deepcopy(messages))
        if "state_uncertainty" in messages[0]["content"]:
            return {
                "state_uncertainty": self.ask,
                "actionable_options": True,
                "recommend_ask": self.ask,
                "reason": "合成测试判断",
            }
        c = json.loads(messages[1]["content"])
        start = max(instant(c["not_before"]), instant(c["availability"][0]["start_at"]))
        if c.get("current_state"):
            start += timedelta(minutes=20)
        blocks = []
        for t in c["tasks"]:
            end = start + timedelta(minutes=t["target_minutes"])
            blocks.append(
                {
                    "task_id": t["id"],
                    "start_at": start.isoformat(),
                    "end_at": end.isoformat(),
                }
            )
            start = end
        return {"blocks": blocks, "breaks": [], "explanation": "合成测试计划"}


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.model = FakeModel()
        self.s = StudyService(
            Path(self.tmp.name) / "test.sqlite",
            complete=self.model,
            researchers=["r"],
            clock=self.clock,
            allow_legacy_pilot=True,
        )
        p = {**DEFAULT_PROTOCOL, "status": "pilot"}
        self.call(
            "r",
            ["researcher", "protocol"],
            protocol=p,
            expected_revision=0,
            acknowledge_draft=True,
        )
        self.call("u", ["enrollments"], consent=True, timezone="Asia/Shanghai")
        self.call(
            "u", ["profile", "confirm"], profile=profile_raw(), expected_revision=0
        )
        self.day = self.call("u", ["days"])["id"]
        self.act("setup", setup=fixture())

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, actor, parts, **body):
        return self.s.mutate(actor, parts, {"idempotency_key": uid("req"), **body})

    def d(self):
        return self.s.get("u", ["days", self.day])

    def act(self, action, **body):
        return self.call(
            "u",
            ["days", self.day, action],
            expected_revision=self.d()["revision"],
            **body
        )

    def start(self):
        self.act("initial-plan")
        self.assertTrue(self.s.process_one())
        d = self.d()
        p = next(p for p in d["plans"] if p["status"] == "candidate")
        self.act("confirm-plan", plan_id=p["id"], plan=p["output"])
        return self.d()["nodes"][0]

    def completed(self):
        n = self.start()
        self.clock.value = at("10:00")
        self.act(
            "progress",
            node_id=n["id"],
            status="completed",
            remaining_minutes=0,
            stopped_at=at("10:00"),
        )
        self.s.process_one()
        return n

    def test_profile_source_and_validation(self):
        raw = profile_raw()
        raw["answers"]["3a"] = {
            "status": "explicit",
            "value": "other",
            "custom_minutes": 10,
        }
        self.assertEqual(
            profiles.confirm(raw)["schema_version"], "humanos-profile-v1.3"
        )
        for value in (9, 181, 10.5, True, None):
            raw["answers"]["3a"]["custom_minutes"] = value
            with self.assertRaises(StudyError):
                profiles.confirm(raw)
        raw["answers"]["3a"]["custom_minutes"] = 180
        self.assertEqual(
            profiles.confirm(raw)["planning_values"]["preferred_block_minutes"][
                "minutes"
            ],
            180,
        )

    def test_restart_marks_unknown_decision_failed_without_replay(self):
        node = self.start()
        self.clock.value = at("10:00")
        self.act(
            "progress",
            node_id=node["id"],
            status="completed",
            remaining_minutes=0,
            stopped_at=at("10:00"),
        )
        with self.s.repo.transaction() as db:
            job = next(
                j for j in self.s.repo.list(db, "job") if j["purpose"] == "decision"
            )
            job["status"] = "running"
            self.s.repo.save(db, job)
        calls = len(self.model.calls)
        restarted = StudyService(
            Path(self.tmp.name) / "test.sqlite",
            complete=self.model,
            researchers=["r"],
            clock=self.clock,
        )
        with restarted.repo.transaction() as db:
            self.assertEqual(restarted.repo.get(db, job["id"])["status"], "failed")
            self.assertEqual(restarted.repo.get(db, node["id"])["action"], "error")
        self.assertFalse(restarted.process_one())
        self.assertEqual(len(self.model.calls), calls)

    def test_hidden_break_not_forwarded(self):
        raw = profile_raw()
        raw["answers"]["4a"]["value"] = "self"
        p = profiles.confirm(raw)
        self.assertEqual(p["dimensions"]["P4"]["answers"]["4b"], {"status": "skipped"})
        self.assertNotIn("break_minutes", p["planning_values"])

    def test_task_dependent_not_silently_normalized(self):
        raw = profile_raw()
        raw["answers"]["2"] = {"status": "task_dependent", "note": ""}
        with self.assertRaises(StudyError):
            profiles.confirm(raw)

    def test_profile_draft_requires_reconfirmation(self):
        e = self.s.get("u", ["bootstrap"])["enrollment"]
        self.call(
            "u",
            ["profile", "draft"],
            expected_revision=e["revision"],
            profile=profile_raw(),
        )
        self.assertFalse(
            self.s.get("u", ["bootstrap"])["enrollment"]["profile_draft"]["confirmed"]
        )

    def test_candidate_is_not_active_and_confirm_idempotent(self):
        self.act("initial-plan")
        self.s.process_one()
        d = self.d()
        self.assertIsNone(d["active_plan_id"])
        self.assertFalse(d["nodes"])
        p = d["plans"][0]
        body = {
            "idempotency_key": "stable",
            "expected_revision": d["revision"],
            "plan_id": p["id"],
            "plan": p["output"],
        }
        a = self.s.mutate("u", ["days", self.day, "confirm-plan"], body)
        b = self.s.mutate("u", ["days", self.day, "confirm-plan"], body)
        self.assertEqual(a, b)
        self.assertEqual(len(self.d()["nodes"]), 2)
        body["plan"]["explanation"] = "changed"
        with self.assertRaises(StudyError):
            self.s.mutate("u", ["days", self.day, "confirm-plan"], body)

    def test_revision_conflict(self):
        with self.assertRaises(StudyError) as c:
            self.call(
                "u", ["days", self.day, "setup"], setup=fixture(), expected_revision=-1
            )
        self.assertEqual(c.exception.status, 409)

    def test_cross_user_and_researcher_auth(self):
        with self.assertRaises(KeyError):
            self.s.get("other", ["days", self.day])
        with self.assertRaises(StudyError):
            self.s.get("u", ["researcher", "export"])

    def test_expired_day_allows_only_review(self):
        n = self.start()
        self.clock.value = "2026-12-09T16:00:00+00:00"
        with self.assertRaises(StudyError):
            self.act("progress", node_id=n["id"], status="paused", remaining_minutes=30)
        with self.assertRaises(StudyError):
            self.act("setup", setup=fixture())
        self.act("review", answers=dict(e1=3, e2="na", e3=4, frequency=3, moment="没有"))
        day = self.call("u", ["days"])
        self.assertEqual(day["date"], "2026-12-10")
        self.assertIsNone(day["setup"])

    def test_job_expires_at_midnight(self):
        self.act("initial-plan")
        self.clock.value = "2026-12-10T00:00:00+08:00"
        self.assertTrue(self.s.process_one())
        self.assertEqual(self.d()["jobs"][0]["status"], "stale")
        self.assertFalse(self.d()["plans"])

    def test_stale_queued_result(self):
        self.act("initial-plan")
        self.act("setup", setup=fixture())
        self.s.process_one()
        self.assertEqual(self.d()["jobs"][0]["status"], "stale")
        self.assertEqual(len(self.model.calls), 0)

    def test_partial_task_completion_not_whole(self):
        raw = fixture()
        raw["tasks"][0]["remaining_minutes"] = 180
        self.act("setup", setup=raw)
        n = self.start()
        self.clock.value = at("10:00")
        self.act("progress", node_id=n["id"], status="completed", remaining_minutes=120)
        t = self.d()["setup"]["tasks"][0]
        self.assertEqual(t["remaining_minutes"], 120)
        self.assertEqual(t["target_minutes"], 0)
        self.assertEqual(self.d()["reminders"][0]["status"], "cancelled")

    def test_still_working_no_state_or_model(self):
        n = self.start()
        self.clock.value = at("10:00")
        self.act("progress", node_id=n["id"], status="still_working", extra_minutes=30)
        d = self.d()
        self.assertEqual(len(d["jobs"]), 1)
        new = [n for n in d["nodes"] if n["status"] == "pending"][0]
        self.assertEqual(instant(new["end_at"]).hour, 10)
        self.assertEqual(instant(new["end_at"]).minute, 30)
        self.assertFalse(any(n.get("action") == "state" for n in d["nodes"]))

    def test_still_working_conflict_rolls_back(self):
        raw = fixture()
        raw["fixed_events"].append({"start_at": at("11:00"), "end_at": at("12:00")})
        self.act("setup", setup=raw)
        n = self.start()
        self.clock.value = at("10:00")
        before = self.d()
        with self.assertRaises(StudyError):
            self.act(
                "progress", node_id=n["id"], status="still_working", extra_minutes=30
            )
        self.assertEqual(before["revision"], self.d()["revision"])
        self.assertEqual(before["setup"], self.d()["setup"])

    def test_participant_bootstrap_hides_protocol_but_researcher_can_audit(self):
        public = self.s.get("u", ["bootstrap"])
        self.assertNotIn("researcher_protocol", public)
        for protocol_view in (public["protocol"]["value"], public["enrollment"]["protocol"], self.d()["protocol"]):
            self.assertEqual(set(protocol_view), {"status", "total_days", "state_scale", "state_labels"})
        private = self.s.get("r", ["bootstrap"])
        self.assertIn("day_modes", private["researcher_protocol"]["value"])
        with self.assertRaises(StudyError):
            self.s.get("u", ["researcher", "export"])

    def test_participant_mutation_and_idempotent_replay_hide_protocol(self):
        payload = {"idempotency_key": "blind-enrollment", "consent": True, "timezone": "Asia/Shanghai"}
        first = self.s.mutate("new_participant", ["enrollments"], payload)
        second = self.s.mutate("new_participant", ["enrollments"], payload)
        self.assertEqual(first, second)
        self.assertNotIn("day_modes", first["protocol"])
        payload = {"idempotency_key": "blind-existing-day"}
        first = self.s.mutate("u", ["days"], payload)
        self.assertEqual(first, self.s.mutate("u", ["days"], payload))
        self.assertNotIn("mode", first)
        self.assertNotIn("day_modes", first["protocol"])

    def test_blind_results_hide_decision_inputs_jobs_and_model_explanations(self):
        n = self.completed()
        self.act("state-response", node_id=n["id"], energy=1, focus=2, stress=4)
        self.s.process_one()
        with self.s.repo.transaction() as db:
            plans = self.s.repo.list(db, "plan", "u")
            for plan in plans:
                plan["output"]["explanation"] = "PRIVATE_CONDITION_SENTINEL"
                self.s.repo.save(db, plan)
            jobs = self.s.repo.list(db, "job", "u")
            jobs[0]["error"] = "PRIVATE_PROMPT_SENTINEL"
            self.s.repo.save(db, jobs[0])
        public = self.d()
        raw = json.dumps(public)
        for hidden in ("PRIVATE_CONDITION_SENTINEL", "PRIVATE_PROMPT_SENTINEL", '"mode"', '"condition"', '"mapping"', '"condition_plans"', '"planning_context"', '"decision_id"', '"day_modes"', '"difference_minutes"', '"purpose"'):
            self.assertNotIn(hidden, raw)
        self.assertEqual(set(public["comparisons"][0]["options"]), {"X", "Y"})
        self.assertTrue(public["comparisons"][0]["options"]["X"]["blocks"])
        private = json.dumps(self.s.get("r", ["researcher", "export"]))
        self.assertIn("PRIVATE_CONDITION_SENTINEL", private)
        self.assertIn("PRIVATE_PROMPT_SENTINEL", private)
        self.assertIn('"condition_plans"', private)

    def test_dense_pair_and_shared_context(self):
        n = self.completed()
        self.assertEqual(
            next(x for x in self.d()["nodes"] if x["id"] == n["id"])["action"], "state"
        )
        self.act("state-response", node_id=n["id"], energy=1, focus=2, stress=4)
        self.s.process_one()
        d = self.d()
        self.assertEqual(len(d["comparisons"]), 1)
        pair = self.model.calls[-2:]
        facts = [json.loads(m[1]["content"]) for m in pair]
        no = next(x for x in facts if "current_state" not in x)
        yes = next(x for x in facts if "current_state" in x)
        del yes["current_state"]
        self.assertEqual(no, yes)
        self.assertEqual(pair[0][0], pair[1][0])
        self.assertNotIn("current_state", json.loads(self.model.calls[1][1]["content"]))
        public = json.dumps(d["comparisons"])
        self.assertNotIn("mapping", public)
        self.assertNotIn("condition_plans", public)

    def test_shadow_does_not_learn_unasked_state(self):
        self.model.ask = False
        n = self.completed()
        self.act("state-response", node_id=n["id"], energy=1, focus=2, stress=4)
        with self.s.repo.transaction() as db:
            d = self.s.repo.get(db, self.day)
            self.assertIsNotNone(d["latest_state_id"])
            self.assertIsNone(d["shadow_state_id"])

    def test_skipped_state_is_not_midpoint(self):
        n = self.completed()
        self.act("state-response", node_id=n["id"], skipped=True)
        self.s.process_one()
        with self.s.repo.transaction() as db:
            s = self.s.repo.list(db, "state")[0]
            self.assertTrue(s["skipped"])
            self.assertNotIn("energy", s)
        self.assertFalse(self.d()["comparisons"])

    def test_selective_no_ask_still_generates_suggestion(self):
        self.model.ask = False
        with self.s.repo.transaction() as db:
            d = self.s.repo.get(db, self.day)
            d["mode"] = "selective"
            self.s.repo.save(db, d)
        n = self.completed()
        self.assertNotEqual(
            next(x for x in self.d()["nodes"] if x["id"] == n["id"])["action"], "state"
        )
        self.s.process_one()
        d = self.d()
        self.assertTrue(
            any(
                p["status"] == "candidate" and p["base_revision"] == d["revision"]
                for p in d["plans"]
            )
        )

    def test_comparison_selection_then_confirmation(self):
        n = self.completed()
        self.act("state-response", node_id=n["id"], energy=1, focus=2, stress=4)
        self.s.process_one()
        d = self.d()
        c = d["comparisons"][0]
        ratings = {
            label: {k: 4 for k in ("appropriate", "state_fit", "feasible")}
            for label in ("X", "Y")
        }
        self.act("comparison", comparison_id=c["id"], ratings=ratings, draft=True)
        self.assertEqual(self.d()["revision"], d["revision"])
        self.act(
            "comparison",
            comparison_id=c["id"],
            ratings=ratings,
            choice="X",
            reason="这份计划更适合我当前的真实情况",
        )
        d = self.d()
        p = next(
            x
            for x in d["plans"]
            if x["status"] == "candidate" and x["base_revision"] == d["revision"]
        )
        self.assertNotEqual(d["active_plan_id"], p["id"])
        self.act("confirm-plan", plan_id=p["id"], plan=p["output"])
        self.assertEqual(
            self.d()["comparisons"][0]["final_plan_id"], self.d()["active_plan_id"]
        )

    def test_decision_failure_not_false_skip(self):
        n = self.start()
        self.clock.value = at("10:00")
        self.act("progress", node_id=n["id"], status="completed", remaining_minutes=0)
        self.s.complete = lambda _: (_ for _ in ()).throw(StudyError("HTTP 402", 502))
        self.s.process_one()
        self.assertEqual(self.d()["jobs"][-1]["status"], "failed")
        with self.s.repo.transaction() as db:
            self.assertEqual(self.s.repo.list(db, "decision"), [])

    def test_daily_na_and_unmarked(self):
        self.start()
        self.act(
            "review",
            answers={
                "e1": "na",
                "e2": 3,
                "e3": 4,
                "frequency": 3,
                "moment": "没有",
                "task_marks": {},
            },
        )
        self.assertEqual(self.d()["status"], "closed")
        self.assertTrue(all(r["status"] == "cancelled" for r in self.d()["reminders"]))
        export = self.s.get("r", ["researcher", "export"])
        s = export["records"]["survey"][0]
        self.assertEqual(s["answers"]["e1"], "na")
        self.assertEqual(s["answers"]["task_marks"], {})

    def test_withdraw_cancels(self):
        self.start()
        self.call("u", ["withdraw"])
        self.assertTrue(all(r["status"] == "cancelled" for r in self.d()["reminders"]))

    def test_production_no_fake_success_without_model(self):
        self.s.complete = None
        with self.assertRaises(StudyError) as c:
            self.act("initial-plan")
        self.assertEqual(c.exception.status, 503)
        self.assertEqual(self.d()["jobs"], [])


class TextDraftTest(unittest.TestCase):
    def test_only_supported_fields_with_evidence(self):
        source = "我还在写，开会用了15分钟，还需要30分钟。"
        result = dict(status="still_working", status_quote="还在写", minutes=30,
                      minutes_quote="还需要30分钟", energy=1, focus=2, stress=5, node_id="other")
        self.assertEqual(extract_progress(source, lambda _: {"output": result}),
                         {"status": "still_working", "extra_minutes": 30})
        for n, quote in [(15, "开会用了15分钟"), (40, "还需要40分钟"), (True, "还需要30分钟")]:
            bad = dict(result, minutes=n, minutes_quote=quote)
            self.assertEqual(extract_progress(source, lambda _: bad), {"status": "still_working"})

    def test_never_guess_missing_or_ambiguous_status(self):
        result = dict(status="completed", status_quote="已完成", minutes=0)
        for source in ["有点累，还需要30分钟", "已完成还是暂停？"]:
            self.assertEqual(extract_progress(source, lambda _: result), {})
        self.assertEqual(extract_progress("这段已完成", lambda _: result), {"status": "completed"})

    def test_invalid_response_has_no_fake_draft(self):
        with self.assertRaises(StudyError):
            extract_progress("今天不做了", lambda _: {"output": {"invalid_json_response": "error"}})


class ConstraintsTest(unittest.TestCase):
    def context(self):
        return setup(fixture(), "2026-12-09", "Asia/Shanghai")

    def test_capacity_union_not_double_count(self):
        c = self.context()
        c["availability"].append({"start_at": at("09:00"), "end_at": at("10:00")})
        c["fixed_events"].append({"start_at": at("12:15"), "end_at": at("12:45")})
        self.assertEqual(precheck(c)["capacity_minutes"], 660)

    def test_day_boundary_uses_participant_timezone(self):
        f = fixture()
        f["tasks"][0]["deadline_at"] = "2026-12-09T15:59:00+00:00"
        setup(f, "2026-12-09", "Asia/Shanghai")
        for key, field in (("tasks", "deadline_at"), ("availability", "end_at"),
                           ("fixed_events", "end_at")):
            with self.subTest(key=key), self.assertRaises(StudyError):
                f = fixture()
                f[key][0][field] = "2026-12-09T16:00:00+00:00"
                setup(f, "2026-12-09", "Asia/Shanghai")

    def test_multiday_workload_rejected(self):
        f = fixture()
        f["tasks"][0]["remaining_minutes"] = 1441
        with self.assertRaises(StudyError):
            setup(f, "2026-12-09", "Asia/Shanghai")

    def test_deadline_capacity(self):
        c = self.context()
        for t in c["tasks"]:
            t["deadline_at"] = at("10:00")
        self.assertTrue(precheck(c)["errors"])

    def test_dependencies(self):
        f = fixture()
        f["tasks"][0]["depends_on"] = ["t2"]
        f["tasks"][1]["depends_on"] = ["t1"]
        with self.assertRaises(StudyError):
            setup(f, "2026-12-09", "Asia/Shanghai")

    def test_cross_day_rejected(self):
        c = self.context()
        p = {
            "blocks": [
                {
                    "task_id": "t1",
                    "start_at": "2026-12-10T09:00:00+08:00",
                    "end_at": "2026-12-10T10:00:00+08:00",
                }
            ]
        }
        self.assertTrue(validate_plan(c, p))

    def test_user_cannot_confirm_incomplete_work(self):
        self.assertTrue(validate_plan(self.context(), {"blocks": [], "breaks": []}))

    def test_difference_boundary_and_explanation_only(self):
        a = {
            "blocks": [
                {"task_id": "t", "start_at": at("09:00"), "end_at": at("10:00")}
            ],
            "breaks": [],
        }
        b = deepcopy(a)
        b["explanation"] = "different"
        self.assertFalse(difference(a, b, 10, "Asia/Shanghai")["material"])
        for delta, expected in ((9, False), (10, True), (11, True)):
            b = deepcopy(a)
            for k in ("start_at", "end_at"):
                b["blocks"][0][k] = (
                    instant(b["blocks"][0][k]) + timedelta(minutes=delta)
                ).isoformat()
            self.assertEqual(
                difference(a, b, 10, "Asia/Shanghai")["material"], expected
            )

    def test_missing_proxy_secret_and_wrong_signature(self):
        for secret in ("", "x" * 32):
            with self.assertRaises(StudyError):
                verify_actor({}, "POST", "/api/study2", b"", secret)


class FeishuTest(unittest.TestCase):
    call = WorkflowTest.call
    act = WorkflowTest.act
    d = WorkflowTest.d
    start = WorkflowTest.start
    tearDown = WorkflowTest.tearDown

    def setUp(self):
        WorkflowTest.setUp(self)
        self.env = {
            "HUMANOS_FEISHU_APP_ID": "cli_test",
            "HUMANOS_FEISHU_APP_SECRET": "test_secret",
            "HUMANOS_FEISHU_ENCRYPT_KEY": "test_encrypt",
            "HUMANOS_FEISHU_VERIFICATION_TOKEN": "test_token",
            "HUMANOS_FEISHU_TENANT_KEY": "tenant_test",
            "HUMANOS_STUDY2_PUBLIC_URL": "https://example.test",
        }
        self.f = Feishu(self.env)
        self.s.feishu = self.f

    def event(self, code, event_id="evt1", open_id="ou_test"):
        return {
            "schema": "2.0",
            "header": {
                "token": "test_token",
                "app_id": "cli_test",
                "tenant_key": "tenant_test",
                "event_id": event_id,
                "event_type": "im.message.receive_v1",
            },
            "event": {
                "message": {
                    "chat_type": "p2p",
                    "message_type": "text",
                    "content": json.dumps({"text": code}),
                },
                "sender": {"sender_type": "user", "sender_id": {"open_id": open_id}},
            },
        }

    def encrypted(self, data, timestamp=None):
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.primitives.padding import PKCS7

        iv = b"0" * 16
        pad = PKCS7(128).padder()
        raw = encode(data).encode()
        padded = pad.update(raw) + pad.finalize()
        encrypt = Cipher(
            algorithms.AES(hashlib.sha256(b"test_encrypt").digest()), modes.CBC(iv)
        ).encryptor()
        body = encode(
            {
                "encrypt": base64.b64encode(
                    iv + encrypt.update(padded) + encrypt.finalize()
                ).decode()
            }
        ).encode()
        ts = timestamp or str(int(time.time()))
        nonce = "nonce"
        sig = hashlib.sha256((ts + nonce + "test_encrypt").encode() + body).hexdigest()
        return {
            "X-Lark-Request-Timestamp": ts,
            "X-Lark-Request-Nonce": nonce,
            "X-Lark-Signature": sig,
        }, body

    def bind(self):
        code = self.call("u", ["feishu", "binding"])["code"]
        h, b = self.encrypted(self.event(code))
        self.f.receive(self.s, h, b)
        return h, b

    def test_url_verification_before_tenant_configuration(self):
        self.env.pop("HUMANOS_FEISHU_TENANT_KEY")
        h, b = self.encrypted({"type": "url_verification", "token": "test_token", "challenge": "verify_test"})
        self.assertEqual(self.f.receive(self.s, h, b), {"challenge": "verify_test"})
        self.assertFalse(self.f.configured)

    def test_url_verification_rejects_wrong_token_and_plaintext(self):
        self.env.pop("HUMANOS_FEISHU_TENANT_KEY")
        data = {"type": "url_verification", "token": "wrong", "challenge": "verify_test"}
        h, b = self.encrypted(data)
        with self.assertRaises(StudyError):
            self.f.receive(self.s, h, b)
        data["token"] = "test_token"
        with self.assertRaises(StudyError):
            self.f.receive(self.s, {}, encode(data).encode())

    def test_regular_event_still_requires_tenant_configuration(self):
        self.env.pop("HUMANOS_FEISHU_TENANT_KEY")
        h, b = self.encrypted(self.event("unused"))
        with self.assertRaises(StudyError):
            self.f.receive(self.s, h, b)
        with self.s.repo.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM study2_feishu_events").fetchone()[0], 0)

    def test_trusted_binding_replay_and_bad_signature(self):
        h, b = self.bind()
        self.assertEqual(self.s.get("u", ["bootstrap"])["binding"]["status"], "bound")
        self.f.receive(self.s, h, b)
        with self.s.repo.transaction() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM study2_feishu_events").fetchone()[0], 1
            )
        h["X-Lark-Signature"] = "bad"
        with self.assertRaises(StudyError):
            self.f.receive(self.s, h, b)

    def test_expired_binding(self):
        code = self.call("u", ["feishu", "binding"])["code"]
        self.clock.value = at("08:11")
        h, b = self.encrypted(self.event(code))
        self.f.receive(self.s, h, b)
        self.assertEqual(
            self.s.get("u", ["bootstrap"])["binding"]["status"], "awaiting_message"
        )

    def test_guided_entry_resumes_and_requires_receipt_before_first_day(self):
        actor = "new"
        self.call(actor, ["enrollments"], consent=True, timezone="Asia/Shanghai", guided=True)
        with self.assertRaises(StudyError):
            self.call(actor, ["profile", "confirm"], profile=profile_raw(), expected_revision=0)
        background = dict(stage="本科生", major="数学", frequency="经常", methods=["日历"])
        with self.assertRaises(StudyError):
            self.call(actor, ["background"], **{**background, "methods": ["日历", "不做计划"]}, expected_revision=0)
        self.call(actor, ["background"], **background, expected_revision=0)
        self.assertEqual(self.s.get(actor, ["bootstrap"])["enrollment"]["background"], background)
        self.call(actor, ["profile", "confirm"], profile=profile_raw(), expected_revision=1)
        with self.assertRaises(StudyError):
            self.call(actor, ["days"])
        code = self.call(actor, ["feishu", "binding"])["code"]
        self.f.receive(self.s, *self.encrypted(self.event(code)))
        self.f.send = lambda *args: "test"
        self.call(actor, ["feishu", "test"])
        self.assertTrue(send_due(self.s))
        with self.assertRaises(StudyError):
            self.call(actor, ["instructions"], expected_revision=2)
        self.call(actor, ["feishu", "confirm-test"])
        self.call(actor, ["instructions"], expected_revision=2)
        self.assertTrue(self.s.get(actor, ["bootstrap"])["enrollment"]["instructions_at"])
        self.assertEqual(self.call(actor, ["days"])["status"], "setup")

    def test_active_binding_protected_and_withdrawal_releases_it(self):
        self.bind()
        self.call("new", ["enrollments"], consent=True, timezone="Asia/Shanghai")
        code = self.call("new", ["feishu", "binding"])["code"]
        self.f.receive(self.s, *self.encrypted(self.event(code, "another")))
        self.assertEqual(self.s.get("new", ["bootstrap"])["binding"]["status"], "awaiting_message")
        self.call("u", ["withdraw"])
        self.assertEqual(self.s.get("u", ["bootstrap"])["binding"]["status"], "released")
        self.f.receive(self.s, *self.encrypted(self.event(code, "again")))
        self.assertEqual(self.s.get("new", ["bootstrap"])["binding"]["status"], "bound")

    def test_due_card_without_probe_and_one_notification(self):
        self.bind()
        sent = []
        def post(path, body, token):
            sent.append(body)
            return {"data": {"message_id": "om_test"}}
        self.f.post = post
        self.f.access_token = lambda: "fake"
        self.call("u", ["feishu", "test"])
        self.assertTrue(send_due(self.s))
        self.call("u", ["feishu", "confirm-test"])
        node = self.start()
        self.clock.value = at("09:59")
        self.assertFalse(send_due(self.s))
        self.clock.value = at("10:00")
        self.assertTrue(send_due(self.s))
        self.assertFalse(send_due(self.s))
        self.assertEqual(len(sent), 2)
        test_card = json.loads(sent[0]["content"])
        self.assertEqual(test_card["elements"][1]["actions"][0]["url"], "https://example.test/app/study2")
        self.assertEqual(sent[1]["msg_type"], "interactive")
        card = json.loads(sent[1]["content"])
        self.assertEqual(card["schema"], "2.0")
        intro, *buttons = card["body"]["elements"]
        self.assertIn("09:00–10:00", intro["text"]["content"])
        values = [btn["behaviors"][0]["value"] for btn in buttons]
        self.assertEqual([v["branch"] for v in values], ["completed","still_working","paused"])
        self.assertTrue(all(v["action"] == "choose" for v in values))
        for private in ("https://", "阅读", "dense"):
            self.assertNotIn(private, sent[1]["content"])
        result = self.click(buttons[0], mid="om_test")
        self.assertEqual(result["card"]["data"]["body"]["elements"][1]["tag"], "form")

    def click(self, button, fields=None, event_id="click", oid="ou_test", mid="om_progress"):
        event = self.event("", event_id)
        event["header"]["event_type"] = "card.action.trigger"
        event["event"] = {
            "operator": {"open_id": oid, "tenant_key": "tenant_test"},
            "context": {"open_message_id": mid},
            "action": {"value": button["behaviors"][0]["value"], "form_value": fields or {}},
        }
        return self.f.receive(self.s, *self.encrypted(event))

    def native(self, index):
        from backend.app.infrastructure import study2_cards as cards
        self.bind()
        sent = []
        def post(path, body, token):
            sent.append(json.loads(body["content"]))
            return {"data": {"message_id": "om_progress"}}
        self.f.post = post
        self.f.access_token = lambda: "fake"
        self.call("u", ["feishu", "test"])
        send_due(self.s)
        self.call("u", ["feishu", "confirm-test"])
        probe = cards.probe(self.env, "ou_test")["body"]["elements"][1]["elements"][-1]
        self.assertEqual(self.click(probe)["toast"]["type"], "error")
        self.assertEqual(self.click(probe, {"check":"1"}, "verify")["toast"]["type"], "success")
        self.start()
        self.clock.value = at("10:00")
        self.assertTrue(send_due(self.s))
        for private in ("阅读", "dense", "https://", "ou_test"):
            self.assertNotIn(private, encode(sent[-1]))
        button = sent[-1]["body"]["elements"][index]
        result = self.click(button, event_id="choose")
        return result["card"]["data"]["body"]["elements"][1]["elements"][-1]

    def test_card_timestamp_units_and_authentication(self):
        data = self.event("", "wire")
        data["header"]["event_type"] = "card.action.trigger"
        data["event"] = {"operator": {"open_id": "unbound"}}
        for unit in (1, 1000):
            ts = str(int(time.time() * unit))
            headers, raw = self.encrypted(data, ts)
            result = self.f.receive(self.s, headers, raw)
            self.assertIn("已绑定", result["toast"]["content"])
            headers["X-Lark-Signature"] = "0" * 64
            with self.assertRaises(StudyError):
                self.f.receive(self.s, headers, raw)
            stale = str(int((time.time() - 360) * unit))
            with self.assertRaises(StudyError):
                self.f.receive(self.s, *self.encrypted(data, stale))

    def test_signed_card_text_timestamp(self):
        data = self.event("", "wire")
        data["header"].update(event_type="card.action.trigger", create_time=str(int(time.time()*1000)))
        data["event"] = {"operator": {"open_id": "unbound"}}
        def stamp(delta):
            return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time()+delta)) + ".123456789 +0000 UTC m=+123456.123456789"
        self.assertEqual(len(stamp(0)), 59)
        for ts in (stamp(0), "opaque-time"):
            headers, raw = self.encrypted(data, ts)
            self.assertIn("已绑定", self.f.receive(self.s, headers, raw)["toast"]["content"])
            headers["X-Lark-Request-Timestamp"] += "0"
            with self.assertRaises(StudyError):
                self.f.receive(self.s, headers, raw)
        for ts in (stamp(-400), stamp(400)):
            with self.assertRaises(StudyError):
                self.f.receive(self.s, *self.encrypted(data, ts))
        data["header"]["create_time"] = str(int(time.time()-600))
        with self.assertRaises(StudyError):
            self.f.receive(self.s, *self.encrypted(data, "opaque-time"))

    def test_real_card_submission_confirms_callback(self):
        from backend.app.infrastructure import study2_cards as cards
        submit = self.native(1)
        with self.s.repo.transaction() as db:
            db.execute("DELETE FROM study2_feishu_events WHERE id=?", (cards.marker(self.env),))
        self.clock.value = at("08:59")
        self.assertIn("尚未到", self.click(submit, {"remaining_minutes":"0"})["toast"]["content"])
        with self.s.repo.transaction() as db:
            self.assertFalse(cards.ready(db, self.env))
        self.clock.value = at("10:00")
        self.assertEqual(self.click(submit, {"remaining_minutes":"0"}, "actual")["toast"]["type"], "success")
        with self.s.repo.transaction() as db:
            self.assertTrue(cards.ready(db, self.env))

    def test_native_completed(self):
        submit = self.native(1)
        fields = {"remaining_minutes":"0"}
        for args in ({"oid":"other"}, {"mid":"wrong"}):
            self.assertEqual(self.click(submit, fields, **args)["toast"]["type"], "error")
        self.assertEqual(self.click(submit)["toast"]["type"], "error")
        self.assertEqual(self.click(submit, fields)["toast"]["type"], "success")
        self.assertEqual(self.click(submit, fields)["toast"]["type"], "info")
        self.assertEqual(self.click(submit, fields, "other")["toast"]["type"], "error")
        with self.s.repo.transaction() as db:
            self.assertEqual(len(self.s.repo.list(db, "progress")), 1)

    def test_native_continue(self):
        submit = self.native(2)
        self.assertEqual(self.click(submit, {"extra_minutes":"0"})["toast"]["type"], "error")
        self.assertEqual(self.click(submit, {"extra_minutes":"30"})["toast"]["type"], "success")
        self.assertEqual(self.click(submit, {"extra_minutes":"30"}, "again")["toast"]["type"], "error")

    def test_native_pause(self):
        submit = self.native(3)
        fields = {"remaining_minutes":"30", "stopped_at":"09:55", "reason":"休息", "today_remaining_minutes":"10"}
        self.assertEqual(self.click(submit, dict(fields, **{"from":"10:10"}))["toast"]["type"], "error")
        self.assertEqual(self.click(submit, fields)["toast"]["type"], "success")
        with self.s.repo.transaction() as db:
            self.assertEqual(self.s.repo.list(db, "progress")[0]["reason"], "休息")

    def test_native_late_requires_time(self):
        submit = self.native(1)
        self.clock.value = at("20:00")
        fields = {"remaining_minutes": "0"}
        self.assertIn("实际完成时间", self.click(submit, fields)["toast"]["content"])
        fields["stopped_at"] = "09:56"
        self.assertEqual(self.click(submit, fields)["toast"]["type"], "success")

    def test_native_stale_form_reopens_choices(self):
        submit = self.native(1)
        submit["behaviors"][0]["value"]["revision"] -= 1
        result = self.click(submit, {"remaining_minutes": "0"})
        self.assertEqual(result["toast"]["type"], "warning")
        self.assertEqual(len(result["card"]["data"]["body"]["elements"]), 4)
        with self.s.repo.transaction() as db:
            self.assertFalse(self.s.repo.list(db, "progress"))

    def test_native_expired(self):
        submit = self.native(1)
        self.clock.value = "2026-12-10T00:00:00+08:00"
        self.assertEqual(self.click(submit, {"remaining_minutes":"0"})["toast"]["type"], "error")
        with self.s.repo.transaction() as db:
            self.assertFalse(self.s.repo.list(db, "progress"))

    def test_api_accepted_not_delivery(self):
        self.bind()
        self.f.send = lambda *args: "om_test"
        self.call("u", ["feishu", "test"])
        self.assertTrue(send_due(self.s))
        self.assertFalse(send_due(self.s))
        self.assertEqual(self.s.get("u", ["bootstrap"])["binding"]["status"], "bound")
        self.call("u", ["feishu", "confirm-test"])
        self.assertEqual(
            self.s.get("u", ["bootstrap"])["binding"]["status"], "confirmed"
        )

    def test_due_report_race_and_dedup(self):
        self.bind()
        self.f.send = lambda *args: "om_test"
        self.call("u", ["feishu", "test"])
        send_due(self.s)
        self.call("u", ["feishu", "confirm-test"])
        n = self.start()
        self.clock.value = at("09:59")
        self.act("progress", node_id=n["id"], status="completed", remaining_minutes=0)
        self.clock.value = at("10:00")
        self.assertFalse(send_due(self.s))

    def test_last_minute_reminder_cancelled_after_midnight(self):
        self.bind()
        self.f.send = lambda *args: "om_test"
        self.call("u", ["feishu", "test"])
        send_due(self.s)
        self.call("u", ["feishu", "confirm-test"])
        self.start()
        with self.s.repo.transaction() as db:
            for r in self.s.repo.list(db, "reminder", "u"):
                if r.get("day_id"):
                    r["due_at"] = at("23:59")
                    self.s.repo.save(db, r)
        self.clock.value = "2026-12-10T00:00:00+08:00"
        self.assertFalse(send_due(self.s))
        self.assertEqual({r["status"] for r in self.d()["reminders"]}, {"cancelled"})

    def test_send_timeout_is_unknown_not_retry(self):
        self.bind()
        self.f.send = lambda *args: (_ for _ in ()).throw(TimeoutError())
        self.call("u", ["feishu", "test"])
        send_due(self.s)
        with self.s.repo.transaction() as db:
            self.assertEqual(self.s.repo.list(db, "reminder")[0]["status"], "unknown")
        self.assertFalse(send_due(self.s))


class AdditionalWorkflowTest(unittest.TestCase):
    setUp = WorkflowTest.setUp
    tearDown = WorkflowTest.tearDown
    call = WorkflowTest.call
    d = WorkflowTest.d
    act = WorkflowTest.act
    start = WorkflowTest.start
    completed = WorkflowTest.completed

    def test_manual_plan_edit_requires_confirmation(self):
        self.start()
        old = self.d()["active_plan_id"]
        self.act("edit-plan")
        d = self.d()
        self.assertEqual(d["active_plan_id"], old)
        plan = next(
            p
            for p in d["plans"]
            if p["status"] == "candidate" and p["base_revision"] == d["revision"]
        )
        self.act("confirm-plan", plan_id=plan["id"], plan=plan["output"])
        self.assertNotEqual(self.d()["active_plan_id"], old)

    def test_proposed_setup_does_not_replace_active_plan(self):
        self.start()
        old = self.d()["setup"]
        changed = deepcopy(old)
        changed["tasks"][0]["title"] = "changed title"
        self.act("setup", setup=changed)
        self.assertEqual(self.d()["setup"], old)
        self.assertEqual(
            self.d()["proposed_setup"]["tasks"][0]["title"], "changed title"
        )
        self.act("edit-plan")
        d = self.d()
        p = next(
            p
            for p in d["plans"]
            if p["status"] == "candidate" and p["base_revision"] == d["revision"]
        )
        self.act("confirm-plan", plan_id=p["id"], plan=p["output"])
        self.assertEqual(self.d()["setup"]["tasks"][0]["title"], "changed title")

    def test_no_context_mutation_while_answer_pending(self):
        self.completed()
        with self.assertRaises(StudyError):
            self.act("setup", setup=fixture())
        with self.assertRaises(StudyError):
            self.act("voluntary-state", energy=2, focus=3, stress=4)

    def test_progress_new_time_facts_shared(self):
        n = self.start()
        self.clock.value = at("09:30")
        self.act(
            "progress",
            node_id=n["id"],
            status="paused",
            remaining_minutes=30,
            today_remaining_minutes=0,
            new_unavailability=[
                {"start_at": at("10:00"), "end_at": at("10:30"), "title": "临时会议"}
            ],
        )
        with self.s.repo.transaction() as db:
            j = self.s.repo.list(db, "job")[-1]
            self.assertEqual(
                j["context"]["fixed_events"], j["planning_context"]["fixed_events"]
            )
            self.assertNotIn("t1", [t["id"] for t in j["planning_context"]["tasks"]])

    def test_late_stop_and_current_state_distinct(self):
        n = self.start()
        self.clock.value = at("10:40")
        self.act(
            "progress",
            node_id=n["id"],
            status="completed",
            remaining_minutes=0,
            stopped_at=at("10:00"),
        )
        self.s.process_one()
        self.act("state-response", node_id=n["id"], energy=1, focus=2, stress=4)
        with self.s.repo.transaction() as db:
            progress = self.s.repo.list(db, "progress")[0]
            state = self.s.repo.list(db, "state")[0]
            self.assertEqual(progress["stopped_at"], at("10:00"))
            self.assertEqual(state["answered_at"], at("10:40"))

    def test_full_three_day_sequence_and_final(self):
        answers = {
            "e1": 3,
            "e2": "na",
            "e3": 4,
            "frequency": 3,
            "moment": "没有",
            "task_marks": {},
        }
        self.start()
        self.act("review", answers=answers)
        for date in ("2026-12-10", "2026-12-11"):
            self.clock.value = date + "T08:00:00+08:00"
            self.day = self.call("u", ["days"])["id"]
            f = fixture()
            for t in f["tasks"]:
                t["deadline_at"] = t["deadline_at"].replace("2026-12-09", date)
            for k in ("availability", "fixed_events"):
                for x in f[k]:
                    x["start_at"] = x["start_at"].replace("2026-12-09", date)
                    x["end_at"] = x["end_at"].replace("2026-12-09", date)
            self.act("setup", setup=f)
            self.start()
            self.act("review", answers=answers)
        self.call("u", ["final-survey"], u1=5, u2=6)
        self.assertEqual(
            self.s.get("u", ["bootstrap"])["enrollment"]["status"], "completed"
        )

    def test_eight_parallel_enrollments_do_not_mix(self):
        from concurrent.futures import ThreadPoolExecutor

        def enroll(i):
            return self.call(
                "user" + str(i), ["enrollments"], consent=True, timezone="Asia/Shanghai"
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(enroll, range(8)))
        self.assertEqual(len({r["id"] for r in results}), 8)
        self.assertEqual(len({r["participant_code"] for r in results}), 8)

    def test_archive_files_and_binding_exclusion(self):
        import io, zipfile
        from backend.app.application.study2.exports import archive

        self.start()
        data = self.s.get("r", ["researcher", "export"])
        with zipfile.ZipFile(io.BytesIO(archive(data))) as z:
            self.assertIn("comparisons.csv", z.namelist())
            self.assertIn("model_attempts.jsonl", z.namelist())
            self.assertNotIn("bindings.jsonl", z.namelist())
            self.assertIn("task_id", z.read("nodes.csv").decode())


class HttpBoundaryTest(unittest.TestCase):
    def test_signed_identity_permission_and_binary_export(self):
        from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
        from urllib.request import Request, urlopen
        from urllib.error import HTTPError
        from unittest.mock import patch
        import os, hmac, threading
        from backend.app.http.routes import study2 as routes

        with tempfile.TemporaryDirectory() as tmp:
            service = StudyService(Path(tmp) / "http.sqlite", researchers=["r"])

            class Store:
                def user_row(self, actor):
                    return {"id": actor} if actor in ("u", "r") else None

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def send_json(self, data, status=200):
                    body = encode(data).encode()
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def do_GET(self):
                    routes.study2(self, Store(), None, "GET", self.path, {})

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            secret = "s" * 32

            def get(actor, path, signed=True):
                timestamp = str(int(time.time()))
                payload = "\n".join(
                    [timestamp, actor, "GET", path, hashlib.sha256(b"").hexdigest()]
                )
                headers = {
                    "X-Study2-Actor": actor,
                    "X-Study2-Time": timestamp,
                    "X-Study2-Signature": (
                        hmac.new(
                            secret.encode(), payload.encode(), hashlib.sha256
                        ).hexdigest()
                        if signed
                        else "invalid"
                    ),
                }
                try:
                    with urlopen(
                        Request(
                            "http://127.0.0.1:" + str(server.server_port) + path,
                            headers=headers,
                        )
                    ) as r:
                        return r.status, r.read()
                except HTTPError as r:
                    return r.code, r.read()

            try:
                with patch.dict(
                    os.environ,
                    {
                        "HUMANOS_STUDY2_ENABLED": "1",
                        "HUMANOS_STUDY2_PROXY_SECRET": secret,
                    },
                ), patch.object(routes, "get_service", return_value=service):
                    self.assertEqual(get("u", "/api/study2/bootstrap")[0], 200)
                    self.assertEqual(get("u", "/api/study2/bootstrap", False)[0], 401)
                    self.assertEqual(get("u", "/api/study2/researcher/export")[0], 403)
                    status, body = get("r", "/api/study2/researcher/export-archive")
                    self.assertEqual(status, 200)
                    self.assertTrue(body.startswith(b"PK"))
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == "__main__":
    unittest.main()
