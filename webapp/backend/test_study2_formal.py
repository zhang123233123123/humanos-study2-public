"""Exercise the two blinded workflows using ephemeral accounts and no network."""

import io, json, zipfile, tempfile, unittest
from pathlib import Path
from backend.test_study2 import Clock, fixture, profile_raw, at
from backend.app.application.study2.contracts import StudyError, uid, encode
from backend.app.application.study2.service import StudyService
from backend.app.application.study2.exports import archive
from backend.app.application.study2.formal import SEQUENCES
from backend.app.infrastructure.study2_feishu import send_due
from backend.app.infrastructure.study2_runtime import model_adapter
from backend.app.infrastructure.study2_cards import callback, details
from unittest.mock import patch


class Bot:
    configured = True
    env = {"HUMANOS_FEISHU_APP_ID": "a", "HUMANOS_FEISHU_TENANT_KEY": "tenant"}

    def __init__(self):
        self.out = []

    def send(self, recipient, reminder):
        self.out.append(reminder)
        return "m" + reminder["id"]


def model(messages):
    if "state_uncertainty" in messages[0]["content"]:
        return dict(
            state_uncertainty=True,
            actionable_options=True,
            changes_plan=True,
            not_redundant=True,
            recommend_ask=True,
            reason="合成选择",
        )
    c = json.loads(messages[1]["content"])
    update = bool(c.get("confirmed_plan"))
    start = (15 if c.get("current_state") else 14) if update else 9
    return dict(
        blocks=[
            dict(
                task_id=t["id"],
                start_at=c["date"] + f"T{start+i:02}:00:00+08:00",
                end_at=c["date"] + f"T{start+i+1:02}:00:00+08:00",
            )
            for i, t in enumerate(c["tasks"])
        ],
        breaks=[],
        explanation="研究条件不应显示",
    )


class Formal(unittest.TestCase):
    dates = ["2026-12-09", "2026-12-11", "2026-12-12", "2026-12-15"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.clock = Clock()
        self.bot = Bot()
        self.s = StudyService(
            Path(tmp.name) / "synthetic.sqlite",
            complete=model,
            researchers=["r"],
            clock=self.clock,
            feishu=self.bot,
            resolve_user=lambda u: u if u in ("alice", "bob", "carol") else None,
        )
        self.u = "alice"

    def call(self, path, actor=None, **p):
        return self.s.mutate(
            actor or self.u, path.split("/"), dict(p, idempotency_key=uid("test"))
        )

    def records(self, kind):
        with self.s.repo.transaction(read_only=True) as db:
            return self.s.repo.list(db, kind, self.u)

    def register(self, track):
        self.call("researcher/assign", "r", user_id=self.u, track=track)
        self.call("enrollments", consent=True, timezone="Asia/Shanghai")
        self.call(
            "background",
            expected_revision=0,
            stage="其他",
            major="样例",
            frequency="有时",
            methods=["纸笔"],
        )
        self.call("profile/confirm", expected_revision=1, profile=profile_raw())
        with patch(
            "backend.app.application.study2.formal.secrets.randbelow", return_value=0
        ):
            self.call(
                "dates",
                expected_revision=2,
                dates=self.dates if track == "main" else self.dates[:1],
            )
        with self.s.repo.transaction() as db:
            db.execute(
                "INSERT INTO study2_bindings(owner,open_id,app_id,tenant_key,body) VALUES(?,?,?,?,?)",
                (
                    self.u,
                    "oid" + self.u,
                    "a",
                    "tenant",
                    encode(dict(status="confirmed")),
                ),
            )
        self.call("instructions", expected_revision=3)

    def view(self):
        return self.s.get(self.u, ["days", self.did])

    def act(self, action, **p):
        return self.call(
            "days/" + self.did + "/" + action,
            expected_revision=self.view()["revision"],
            **p,
        )

    def work(self):
        self.assertTrue(self.s.process_one())
        j = self.records("job")[-1]
        self.assertEqual(j["status"], "succeeded", j.get("error"))

    def begin(self, i=0):
        date = self.dates[i]
        self.clock.value = at("08:00").replace(self.dates[0], date)
        self.did = self.call("days")["id"]
        self.act("morning", energy=2, focus=2, stress=1)
        data = json.loads(encode(fixture()).replace(self.dates[0], date))
        data["tasks"].append(dict(data["tasks"][0], id="t3", title="练习"))
        for t in data["tasks"]:
            t["deadline_at"] = ""
        self.act("setup", setup=data)
        self.act("initial-plan")
        self.work()
        self.assertNotIn("研究条件", encode(self.view()))
        self.assertNotIn(
            "prior_state", self.records("attempt")[-1]["messages"][1]["content"]
        )

    def confirm(self):
        p = self.view()["plans"][-1]
        self.act("confirm-plan", plan_id=p["id"], plan=p["output"])

    def pause(self, reason=""):
        self.clock.value = self.view()["date"] + "T10:00:00+08:00"
        n = next(n for n in self.view()["nodes"] if n["task_id"] == "t1")
        self.act(
            "progress",
            node_id=n["id"],
            status="stop_today",
            remaining_minutes=20,
            reason=reason,
        )
        self.work()

    def finish(self):
        ans = dict(
            task_marks={t["id"]: "not_completed" for t in self.view()["setup"]["tasks"]}
        )
        if not self.view()["rate_plans"]:
            ans.update(fit=3, feasibility=4, help="no_adjustment", burden=2, u1=5, u2=6)
        self.act("review", answers=ans)

    def reply(self, op, fields=None, **values):
        r = self.bot.out[-1]
        with self.s.repo.transaction() as db:
            return callback(
                self.s,
                db,
                dict(
                    operator=dict(open_id="oid" + self.u),
                    context=dict(open_message_id="m" + r["id"]),
                    action=dict(
                        value=dict(action=op, rid=r["id"], **values),
                        form_value=fields or {},
                    ),
                ),
                self.bot.env,
            )

    def test_four_real_days_and_cards(self):
        self.register("main")
        for i, mode in enumerate(SEQUENCES[0]):
            self.begin(i)
            self.assertNotIn("mode", self.view())
            self.assertEqual(self.view()["can_report_state"], mode == "B2")
            self.assertFalse(self.view()["active_plan_id"])
            self.confirm()
            n = self.view()["nodes"][0]
            if mode == "B1":
                self.assertNotIn(
                    "reason",
                    encode(details("id", "paused", self.records("day")[-1], n)),
                )
                with self.assertRaises(StudyError):
                    self.act("voluntary-state", energy=1, focus=2, stress=3)
                with self.assertRaises(StudyError):
                    self.pause("禁止持久化")
                self.pause()
                self.assertNotIn("禁止持久化", encode(self.records("progress")))
            else:
                self.pause("合成原因")
                self.assertTrue(send_due(self.s))
                self.assertEqual(self.bot.out[-1]["purpose"], "state")
                self.reply("answer", dict(energy="1", focus="2", stress="3"))
                with self.assertRaises(StudyError):
                    self.reply("skip")
                self.work()
                req = {
                    a["condition"]: a["messages"][1]["content"]
                    for a in self.records("attempt")
                    if a["day_id"] == self.did
                }
                self.assertIn("current_state", req["B2"])
                self.assertNotIn("current_state", req["shadow"])
                self.assertNotIn("合成原因", req["shadow"])
                self.assertIn("合成原因", req["B2"])
                self.assertTrue(
                    self.records("job")[-1]["result"]["shadow_difference"]["material"]
                )
            self.assertTrue(send_due(self.s))
            self.assertEqual(self.bot.out[-1]["purpose"], "suggestion")
            self.reply("accept")
            self.finish()
        data = self.s.get("r", ["researcher", "export", "main"])
        z = zipfile.ZipFile(io.BytesIO(archive(data)))
        self.assertEqual(len(z.read("main_daily.csv").splitlines()), 5)
        self.assertNotIn("supplement_initial.csv", z.namelist())
        self.assertNotIn("alice", encode(data))
        self.assertEqual(data["records"]["enrollment"][0]["status"], "completed")

    def initial(self):
        self.register("supplement")
        self.begin()
        self.assertFalse(self.view()["plans"])
        c = self.view()["comparisons"][0]
        self.assertEqual(len(c["options"]), 4)
        self.assertNotIn("sources", c)
        with self.assertRaises(StudyError):
            self.act("comparison", comparison_id=c["id"], choice="A", reason="example")
        self.act(
            "comparison",
            comparison_id=c["id"],
            ratings={l: {"fit": 3, "feasibility": 4} for l in c["options"]},
            choice="none",
            reason="都不选",
            start_from="C",
        )
        self.assertFalse(self.records("comparison")[0]["selected_sources"])
        self.confirm()

    def test_initial_and_dynamic_dedup(self):
        self.initial()
        self.pause("合成原因")
        self.assertTrue(send_due(self.s))
        self.reply("answer", dict(energy="3", focus="1", stress="4"))
        self.work()
        c = self.records("comparison")[-1]
        self.assertEqual(c["phase"], "update")
        self.assertEqual(sorted(map(len, c["sources"].values())), [1, 3])
        for a in self.records("attempt"):
            if a["job_id"] != c["job_id"]:
                continue
            x = json.loads(a["messages"][1]["content"])
            self.assertEqual("current_state" in x, a["condition"] == "HumanOS")
            self.assertEqual("work_profile" in x, a["condition"] == "HumanOS")
            self.assertEqual("合成原因" in encode(x), a["condition"] == "HumanOS")
            self.assertEqual(
                "effort" in x["tasks"][0],
                a["condition"] not in ("AI-native", "Task-only"),
            )
        self.assertTrue(send_due(self.s))
        label = next(k for k, v in c["sources"].items() if len(v) == 3)
        self.reply("select", choice=label)
        self.assertEqual(len(self.records("comparison")[-1]["selected_sources"]), 3)
        self.finish()
        data = self.s.get("r", ["researcher", "export", "supplement"])
        z = zipfile.ZipFile(io.BytesIO(archive(data)))
        self.assertNotIn("main_daily.csv", z.namelist())
        self.assertIn(b"none", z.read("supplement_updates.csv"))
        self.assertEqual(len(z.read("supplement_initial.csv").splitlines()), 5)

    def test_balance_and_exclusion(self):
        self.register("main")
        with self.assertRaises(StudyError):
            self.call("researcher/assign", "r", user_id="alice", track="supplement")
        with self.assertRaises(StudyError):
            self.call("researcher/assign", user_id="bob", track="supplement")
        seq = self.records("enrollment")[0]["protocol"]["day_modes"]
        self.u = "bob"
        self.register("main")
        self.assertEqual(seq[::-1], seq)
        self.assertNotEqual(seq, self.records("enrollment")[0]["protocol"]["day_modes"])
        self.u = "carol"
        self.register("supplement")
        for t, n in (("main", 2), ("supplement", 1)):
            data = self.s.get("r", ["researcher", "export", t])
            self.assertEqual(len(data["records"]["enrollment"]), n)
            self.assertTrue(all(e["track"] == t for e in data["records"]["enrollment"]))
        self.assertFalse(
            self.s.get("r", ["researcher", "export"])["records"]["enrollment"]
        )
        with self.assertRaises(StudyError):
            self.s.get("carol", ["researcher", "export", "main"])

    def test_dates_and_validation(self):
        self.register("main")
        self.did = self.call("days")["id"]
        self.act("morning", skipped=True)
        v = fixture()
        with self.assertRaises(StudyError):
            self.act("setup", setup=v)
        v["tasks"].append(dict(v["tasks"][0], id="t3"))
        v["availability"][0]["start_at"] = at("12:00")
        with self.assertRaises(StudyError):
            self.act("setup", setup=v)
        self.clock.value = at("08:00").replace("12-09", "12-10")
        with self.assertRaises(StudyError):
            self.act("setup", setup=fixture())

    def test_model_budget_matches_recorded_request(self):
        self.register("main")
        self.s.model = "deepseek-v4-flash"
        self.s.complete = model_adapter(
            {"DEEPSEEK_API_KEY": "synthetic", "DEEPSEEK_MODEL": self.s.model}
        )

        def respond(req, timeout):
            body = json.loads(req.data)
            output = model(body["messages"])
            return io.BytesIO(
                encode({"choices": [{"message": {"content": encode(output)}}]}).encode()
            )

        with patch(
            "backend.app.infrastructure.study2_runtime.urlopen", side_effect=respond
        ) as post:
            self.begin()
            request = json.loads(post.call_args.args[0].data)
            request.pop("model")
            messages = request.pop("messages")
            self.assertEqual(request["max_tokens"], 16384)
            self.assertEqual(request, self.records("attempt")[0]["parameters"])
            model_adapter({"DEEPSEEK_API_KEY": "synthetic", "DEEPSEEK_MODEL": "other"})(
                messages
            )
            self.assertNotIn("max_tokens", json.loads(post.call_args.args[0].data))

    def evening_setup(self):
        self.register("main")
        self.did = self.call("days")["id"]
        self.act("morning", energy=2, focus=2, stress=1)
        data = fixture()
        data["availability"] = [dict(start_at=at("19:30"), end_at=at("23:30"))]
        data["fixed_events"] = []
        data["tasks"].append(dict(data["tasks"][0], id="t3", title="练习"))
        for t, minutes in zip(data["tasks"], (15, 75, 90)):
            t.update(remaining_minutes=minutes, target_minutes=minutes, deadline_at="")
        return data

    def test_evening_exception_is_server_scoped_and_expires(self):
        data = self.evening_setup()
        self.s.evening_test_day_id = self.did
        self.clock.value = at("17:59")
        self.assertNotIn("evening_test", self.view())
        with self.assertRaisesRegex(StudyError, "上午和下午"):
            self.act("setup", setup=data)
        self.clock.value = at("18:00")
        self.assertTrue(self.s.get(self.u, ["bootstrap"])["days"][0]["evening_test"])
        alice_day = self.did
        self.u = "bob"
        self.evening_setup()
        self.assertNotIn("evening_test", self.view())
        with self.assertRaisesRegex(StudyError, "上午和下午"):
            self.act("setup", setup=dict(data, evening_test=True), evening_test=True)
        self.u, self.did = "alice", alice_day
        with self.assertRaisesRegex(StudyError, "至少 3 项"):
            self.act("setup", setup=dict(data, tasks=data["tasks"][1:]))
        data["tasks"][0]["target_minutes"] = 14
        with self.assertRaisesRegex(StudyError, "180 分钟"):
            self.act("setup", setup=data)
        data["tasks"][0]["target_minutes"] = 15
        with self.assertRaisesRegex(StudyError, "净可用"):
            self.act(
                "setup",
                setup=dict(
                    data, fixed_events=[dict(start_at=at("20:00"), end_at=at("21:30"))]
                ),
            )
        data["tasks"][0]["deadline_at"] = at("19:35")
        with self.assertRaisesRegex(StudyError, "截至"):
            self.act("setup", setup=data)
        data["tasks"][0]["deadline_at"] = ""
        self.clock.value = at("20:30")
        with self.assertRaisesRegex(StudyError, "净可用"):
            self.act("setup", setup=data)
        self.assertIsNone(self.view()["setup"])
        self.clock.value = "2026-12-09T16:00:00+00:00"
        self.assertNotIn("evening_test", self.view())
        with self.assertRaisesRegex(StudyError, "研究日已过"):
            self.act("setup", setup=data)

    def test_evening_plan_cards_and_next_study_day(self):
        data = self.evening_setup()
        self.clock.value = at("19:10")
        self.s.evening_test_day_id = self.did
        self.act("setup", setup=data)
        self.assertTrue(self.records("day")[0]["morning_load"]["evening_test"])
        self.assertNotIn("morning_load", self.view())

        def evening_model(messages):
            context = json.loads(messages[1]["content"])
            times = {
                "t1": ("19:30", "19:45"),
                "t2": ("20:00", "21:15"),
                "t3": ("21:30", "23:00"),
            }
            if context.get("confirmed_plan"):
                times.update(t2=("20:15", "21:30"), t3=("21:45", "23:15"))
            return dict(
                blocks=[
                    dict(
                        task_id=t["id"],
                        start_at=at(times[t["id"]][0]),
                        end_at=at(times[t["id"]][1]),
                    )
                    for t in context["tasks"]
                ],
                breaks=[],
                explanation="样例",
            )

        self.s.complete = evening_model
        self.act("initial-plan")
        self.work()
        self.assertFalse(self.records("reminder"))
        self.confirm()
        self.assertNotIn("evening_test", self.view())
        self.clock.value = at("19:44")
        self.assertFalse(send_due(self.s))
        self.clock.value = at("19:45")
        self.assertTrue(send_due(self.s))
        self.assertEqual(self.bot.out[-1]["purpose"], "progress")
        self.assertFalse(send_due(self.s))
        self.reply(
            "submit",
            dict(remaining_minutes="5"),
            branch="stop_today",
            revision=self.view()["revision"],
        )
        self.assertEqual(self.records("progress")[0]["channel"], "feishu")
        self.work()
        self.assertTrue(send_due(self.s))
        self.assertEqual(self.bot.out[-1]["purpose"], "suggestion")
        self.reply("accept")
        self.clock.value = at("21:15")
        self.assertFalse(send_due(self.s))
        self.clock.value = at("21:30")
        self.assertTrue(send_due(self.s))
        self.assertEqual(self.bot.out[-1]["purpose"], "progress")
        self.clock.value = at("23:15")
        self.assertTrue(send_due(self.s))
        self.assertTrue(send_due(self.s))
        self.assertCountEqual(
            [r["purpose"] for r in self.bot.out[-2:]], ["evening", "progress"]
        )
        self.assertFalse(send_due(self.s))
        self.clock.value = at("23:20")
        self.finish()
        self.assertEqual(self.view()["status"], "closed")
        self.clock.value = at("18:30").replace(self.dates[0], self.dates[1])
        self.did = self.call("days")["id"]
        self.assertNotIn("evening_test", self.view())
        self.act("morning", skipped=True)
        with self.assertRaisesRegex(StudyError, "上午和下午"):
            self.act(
                "setup",
                setup=json.loads(encode(data).replace(self.dates[0], self.dates[1])),
            )

    def test_progress_card_and_expiry(self):
        self.register("main")
        self.begin()
        self.confirm()
        self.assertFalse(send_due(self.s))
        self.clock.value = at("10:00")
        self.assertTrue(send_due(self.s))
        self.assertEqual(self.bot.out[-1]["purpose"], "progress")
        self.assertFalse(send_due(self.s))
        self.assertNotIn("reason", encode(self.reply("choose", branch="paused")))
        self.reply(
            "submit",
            dict(remaining_minutes="20"),
            branch="stop_today",
            revision=self.view()["revision"],
        )
        self.assertEqual(self.records("progress")[0]["channel"], "feishu")
        self.assertEqual(self.view()["setup"]["tasks"][0]["target_minutes"], 0)
        self.work()
        self.assertTrue(send_due(self.s))
        self.clock.value = "2026-12-10T00:00:00+08:00"
        with self.assertRaises(StudyError):
            self.reply("accept")
        self.assertFalse(send_due(self.s))

    def test_reserve_and_locks(self):
        self.register("main")
        self.begin()
        data = self.view()["setup"]
        data["preferred_free"] = [dict(start_at=at("09:00"), end_at=at("10:00"))]
        self.act("setup", setup=data)
        self.act("initial-plan")
        self.work()
        p = self.view()["plans"][-1]
        p["output"]["blocks"][2]["locked"] = True
        with self.assertRaises(StudyError):
            self.act("confirm-plan", plan=p["output"], plan_id=p["id"])
        self.act(
            "confirm-plan", plan=p["output"], plan_id=p["id"], confirm_reserved=True
        )
        self.clock.value = at("10:00")
        self.act(
            "progress",
            node_id=self.view()["nodes"][0]["id"],
            status="completed",
            remaining_minutes=0,
        )
        self.s.process_one()
        j = self.records("job")[-1]
        self.assertEqual(len(j["context"]["locked_blocks"]), 1)
        self.assertEqual(j["status"], "failed")
        self.assertFalse(
            any(a.get("purpose") == "suggestion" for a in self.records("reminder"))
        )

    def test_skipped_state_and_no_change(self):
        self.initial()
        self.pause()
        self.assertTrue(send_due(self.s))
        self.reply("skip")
        self.work()
        c = self.records("comparison")[-1]
        self.assertEqual(c["distinct_count"], 1)
        self.assertTrue(send_due(self.s))
        self.reply("keep")
        self.assertEqual(self.records("comparison")[-1]["choice"], "keep")
        self.assertFalse(self.records("comparison")[-1]["selected_sources"])
        self.assertTrue(self.records("state")[-1]["skipped"])

    def test_no_material_change(self):
        self.initial()
        self.s.complete = lambda messages: dict(
            json.loads(messages[1]["content"])["confirmed_plan"]
        )
        self.act("suggestion")
        self.work()
        self.assertEqual(
            self.records("comparison")[-1]["excluded_reason"], "no_material_change"
        )
        self.assertFalse(send_due(self.s))

    def test_invalid_task_totals_and_same_day(self):
        self.register("main")
        self.did = self.call("days")["id"]
        self.act("morning", skipped=True)
        data = fixture()
        data["tasks"].append(dict(data["tasks"][0], id="t3", target_minutes=59))
        with self.assertRaises(StudyError):
            self.act("setup", setup=data)
        data["tasks"][2]["target_minutes"] = 60
        data["fixed_events"].append(dict(start_at=at("09:00"), end_at=at("12:00")))
        with self.assertRaises(StudyError):
            self.act("setup", setup=data)
        data["fixed_events"] = []
        data["tasks"][2]["deadline_at"] = "2026-12-10T09:30:00+08:00"
        with self.assertRaises(StudyError):
            self.act("setup", setup=data)

    def test_missing_is_not_zero(self):
        import csv

        self.register("main")
        self.begin()
        self.confirm()
        answers = dict(
            task_marks=dict(t1="completed", t2="deferred", t3="unmarked"),
            fit=4,
            feasibility=4,
            help="unknown",
            burden=2,
            u1=5,
            u2=6,
        )
        self.act("review", answers=answers)
        raw = archive(self.s.get("r", ["researcher", "export", "main"]))
        z = zipfile.ZipFile(io.BytesIO(raw))
        row = next(
            csv.DictReader(io.StringIO(z.read("main_daily.csv").decode("utf-8-sig")))
        )
        self.assertEqual(row["completion_ratio"], "")
        self.assertEqual(row["deferred"], "1")
        self.assertEqual(row["umux_lite"], "5.5")

    def test_unassigned_has_no_duration_and_cannot_enroll_even_with_old_pilot(self):
        admin = self.s.get("r", ["bootstrap"])
        self.assertTrue(admin["researcher"])
        old = admin["researcher_protocol"]
        for status in ("draft", "pilot"):
            with self.subTest(status=status):
                if status == "pilot":
                    self.call(
                        "researcher/protocol",
                        "r",
                        protocol={**old["value"], "status": "pilot"},
                        expected_revision=old["revision"],
                        acknowledge_draft=True,
                    )
                data = self.s.get(self.u, ["bootstrap"])
                self.assertEqual(data["protocol"]["value"], {"status": "unassigned"})
                self.assertIsNone(data["enrollment"])
                self.assertNotIn("researcher_protocol", data)
                with self.assertRaises(StudyError) as blocked:
                    self.call(
                        "enrollments", consent=True, timezone="Asia/Shanghai",
                        track="main", guided=True, allow_legacy_pilot=True,
                    )
                self.assertEqual(blocked.exception.status, 409)
                self.assertEqual(blocked.exception.code, "unassigned")
                self.assertEqual(self.records("enrollment"), [])

    def test_assignment_controls_duration_before_and_after_consent(self):
        for actor, track, count in (("alice", "main", 4), ("bob", "supplement", 1)):
            with self.subTest(track=track):
                self.assertEqual(
                    self.s.get(actor, ["bootstrap"])["protocol"]["value"],
                    {"status": "unassigned"},
                )
                self.call("researcher/assign", "r", user_id=actor, track=track)
                preview = self.s.get(actor, ["bootstrap"])
                self.assertIsNone(preview["enrollment"])
                value = preview["protocol"]["value"]
                self.assertEqual(value["status"], "formal")
                self.assertEqual(value["total_days"], count)
                self.assertNotIn(track, encode(preview["protocol"]))
                self.assertNotIn("day_modes", value)
                self.call("enrollments", actor, consent=True, timezone="Asia/Shanghai")
                active = self.s.get(actor, ["bootstrap"])
                self.assertEqual(active["protocol"]["value"], value)
                self.assertEqual(active["enrollment"]["protocol"], value)

    def test_blind_labels_and_no_unauthorised_assignment(self):
        self.s.resolve_user = lambda u: (
            "alice" if u == "dummy@example.invalid" else None
        )
        self.call(
            "researcher/assign", "r", user_id="dummy@example.invalid", track="main"
        )
        data = self.s.get("alice", ["bootstrap"])
        self.assertEqual(data["protocol"]["value"]["total_days"], 4)
        self.assertNotIn("main", encode(data["protocol"]))
        self.assertFalse(self.s.get("bob", ["bootstrap"])["researcher"])
        with self.assertRaises(StudyError):
            self.call("researcher/assign", "r", user_id="unknown", track="supplement")
