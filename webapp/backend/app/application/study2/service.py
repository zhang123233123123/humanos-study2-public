"""Study 2 application: durable user workflows and explicit research boundaries."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import json
import secrets
import time
from .contracts import (
    StudyError,
    DEFAULT_PROTOCOL,
    protocol,
    uid,
    now,
    encode,
    digest,
    model_parameters,
    instant,
    is_study_day,
    integer,
    text,
    setup,
    precheck,
    validate_plan,
    difference,
)
from . import profiles, prompts, formal, trial_plans
from ...repositories.study2 import StudyRepository


from .presentation import (
    public_protocol,
    public_record,
    public_node,
    public_output,
    pick,
)


class StudyService:
    def __init__(
        self,
        path,
        complete=None,
        researchers=(),
        clock=now,
        feishu=None,
        model="unconfigured",
        resolve_user=None,
        *,
        allow_legacy_pilot=False,
        evening_test_day_id="",
    ):
        self.repo = StudyRepository(path)
        self.complete = complete
        self.researchers = set(researchers)
        self.clock = clock
        self.feishu = feishu
        self.model = model
        self.resolve_user = resolve_user
        self.allow_legacy_pilot = allow_legacy_pilot
        self.evening_test_day_id = evening_test_day_id
        with self.repo.transaction() as db:
            if not self.repo.maybe(db, "study2_protocol"):
                self.repo.save(
                    db,
                    {
                        "id": "study2_protocol",
                        "kind": "protocol",
                        "owner": "system",
                        "revision": 0,
                        "value": deepcopy(DEFAULT_PROTOCOL),
                    },
                )
            # A process may have died after sending an external request. Never silently retry it.
            for j in self.repo.list(db, "job"):
                if j["status"] == "running":
                    j.update(
                        status="failed",
                        error="进程重启，外部调用结果未知；初稿或单建议可手动重试，节点比较请联系研究者",
                    )
                    self.repo.save(db, j)
                    if j.get("node_id"):
                        node = self.repo.get(db, j["node_id"])
                        node["action"] = "error"
                        self.repo.save(db, node)
            for r in self.repo.list(db, "reminder"):
                if r["status"] == "sending":
                    r["status"] = "unknown"
                    self.repo.save(db, r)

    def enrollment(self, db, actor):
        e = self.repo.get(db, "enrollment_" + actor)
        if e["status"] != "active":
            raise StudyError("研究已结束或已退出", 409)
        return e

    def release_withdrawn_binding(self, db, actor):
        e = self.repo.maybe(db, "enrollment_" + actor)
        if not e or e["status"] != "withdrawn":
            return False
        changed = db.execute(
            "UPDATE study2_bindings SET code_hash=NULL,expires_at=NULL,open_id=NULL,"
            "app_id=NULL,tenant_key=NULL,body=? WHERE owner=? AND (open_id IS NOT NULL OR code_hash IS NOT NULL)",
            (encode({"status": "released", "released_at": self.clock()}), actor),
        ).rowcount
        if changed:
            self.repo.event(db, actor, "feishu_released")
        return bool(changed)

    def owned(self, db, actor, rid, kind=None):
        x = self.repo.get(db, rid)
        if x["owner"] != actor or (kind and x["kind"] != kind):
            raise KeyError(rid)
        return x

    def revision(self, obj, payload):
        if (
            type(payload.get("expected_revision")) is not int
            or payload["expected_revision"] != obj["revision"]
        ):
            raise StudyError("资料已变化，请刷新后核对再提交", 409, "revision_conflict")

    def public_days(self, db, actor, days):
        # Read and decode each participant record only once per snapshot.
        if not days:
            return []
        records = {d["id"]: {} for d in days}
        plans = {}
        for kind in ("node", "plan", "job", "comparison", "reminder"):
            for item in self.repo.list(db, kind, actor):
                group = records.get(item.get("day_id"))
                if group is not None:
                    group.setdefault(kind, []).append(item)
                    if kind == "plan":
                        plans[item["id"]] = item
        return [self.public_day(d, records[d["id"]], plans) for d in days]

    def evening_test(self, d):
        # Day IDs are server-generated and ownership is checked before setup.
        if not self.evening_test_day_id or d["id"] != self.evening_test_day_id:
            return False
        local = instant(self.clock()).astimezone(ZoneInfo(d["timezone"]))
        return (
            d.get("track") == "main"
            and d["status"] == "setup"
            and not d["active_plan_id"]
            and local.date().isoformat() == d["date"]
            and local.hour >= 18
        )

    def public_day(self, d, records, plans):
        out = public_record(d)
        if self.evening_test(d):
            out["evening_test"] = True
        out["nodes"] = [public_node(n, d) for n in records.get("node", [])]
        out["plans"] = [
            public_record(x) for x in records.get("plan", []) if x.get("visible")
        ]
        out["jobs"] = [public_record(x) for x in records.get("job", [])]
        out["comparisons"] = []
        for c in records.get("comparison", []):
            record = pick(
                c,
                (
                    "id",
                    "phase",
                    "ratings",
                    "base_revision",
                    "submitted_at",
                    "displayed_at",
                    "final_plan_id",
                ),
            )
            if c.get("excluded_reason"):
                record["excluded_reason"] = "unavailable"
            record["options"] = {
                label: public_output(plans[pid]["output"])
                for label, pid in c["mapping"].items()
            }
            out["comparisons"].append(record)
            if (
                not c.get("excluded_reason")
                and not c.get("submitted_at")
                and c["base_revision"] == d["revision"]
                and not d.get("comparison_opt_out")
            ):
                out["can_stop_evaluation"] = not d.get("track")
        out["reminders"] = [public_record(r) for r in records.get("reminder", [])]
        return out

    def _entry_protocol(self, db, allocation):
        if allocation:
            return formal.specification(allocation)
        # Only isolated legacy workflows opt in. Stored pilot settings alone
        # must never open enrollment for an unassigned production account.
        if self.allow_legacy_pilot:
            legacy = self.repo.get(db, "study2_protocol")["value"]
            if legacy["status"] == "pilot":
                return legacy
        return None

    def get(self, actor, parts):
        with self.repo.transaction(read_only=True) as db:
            if parts == ["bootstrap"]:
                e = self.repo.maybe(db, "enrollment_" + actor)
                p = self.repo.get(db, "study2_protocol")
                current = e["protocol"] if e else self._entry_protocol(
                    db, self.repo.maybe(db, "allocation_" + actor)
                )
                binding = db.execute(
                    "SELECT body FROM study2_bindings WHERE owner=?", (actor,)
                ).fetchone()
                return {
                    "enrollment": public_record(e),
                    "schema": profiles.source.questionnaire(),
                    "protocol": {
                        "revision": p["revision"],
                        "value": public_protocol(current)
                        if current
                        else {"status": "unassigned"},
                    },
                    **({"researcher_protocol": p} if actor in self.researchers else {}),
                    "researcher": actor in self.researchers,
                    "model_configured": self.complete is not None,
                    "feishu_configured": bool(self.feishu and self.feishu.configured),
                    "binding": json.loads(binding[0]) if binding else None,
                    "days": self.public_days(
                        db, actor, self.repo.list(db, "day", actor)
                    ),
                }
            if parts == ["researcher", "allocations"]:
                if actor not in self.researchers:
                    raise StudyError("需要研究者权限", 403)
                return self.repo.list(db, "allocation")
            if parts == ["researcher", "export"] or (
                len(parts) == 3
                and parts[:2] == ["researcher", "export"]
                and parts[2] in formal.TRACKS
            ):
                if actor not in self.researchers:
                    raise StudyError("需要研究者权限", 403)
                track = parts[2] if len(parts) == 3 else None
                owners = {
                    v["owner"]
                    for v in self.repo.list(db, "enrollment")
                    if v.get("track") == track
                }
                records = {
                    k: [
                        v
                        for v in self.repo.list(db, k)
                        if v["owner"] in owners or (not track and k == "protocol")
                    ]
                    for k in (
                        "protocol",
                        "enrollment",
                        "profile",
                        "day",
                        "plan",
                        "node",
                        "progress",
                        "state",
                        "decision",
                        "job",
                        "attempt",
                        "comparison",
                        "reminder",
                        "survey",
                    )
                }
                # Contact bindings and credentials deliberately excluded.
                records["events"] = [
                    dict(json.loads(r["body"]), owner=r["owner"])
                    for r in db.execute(
                        "SELECT owner,body FROM study2_events ORDER BY seq"
                    )
                    if r["owner"] in owners
                ]
                if track:
                    codes = {
                        e["owner"]: e["participant_code"] for e in records["enrollment"]
                    }
                    for rows in records.values():
                        for row in rows:
                            row["participant_code"] = codes[row.pop("owner")]
                            if row.get("kind") == "enrollment":
                                row.pop("id", None)
                            for field in (
                                "open_id",
                                "message_id",
                                "app_id",
                                "tenant_key",
                            ):
                                row.pop(field, None)
                return {
                    "manifest": {
                        "exported_at": self.clock(),
                        "version": formal.VERSION if track else "study2-v1",
                        "scope": track or "pilot",
                        "warning": "受限研究数据，包含原始自由文本与实际模型请求",
                    },
                    "records": records,
                }
            if len(parts) == 2 and parts[0] == "days":
                return self.public_days(
                    db, actor, [self.owned(db, actor, parts[1], "day")]
                )[0]
            raise KeyError("/".join(parts))

    def mutate(self, actor, parts, payload):
        if not isinstance(payload, dict):
            raise StudyError("请求须为 JSON 对象")
        key = text(payload.get("idempotency_key"), "幂等键", 120)
        fingerprint = digest({"parts": parts, "payload": payload})
        with self.repo.transaction() as db:
            previous = db.execute(
                "SELECT fingerprint,response FROM study2_requests WHERE actor=? AND key=?",
                (actor, key),
            ).fetchone()
            if previous:
                if previous[0] != fingerprint:
                    raise StudyError("相同幂等键不能用于不同请求", 409)
                return public_record(json.loads(previous[1]))
            result = self._mutate(db, actor, parts, dict(payload, _channel="web"))
            db.execute(
                "INSERT INTO study2_requests VALUES(?,?,?,?)",
                (actor, key, fingerprint, encode(result)),
            )
            return public_record(result)

    def _mutate(self, db, actor, parts, p):
        repo = self.repo
        if parts == ["researcher", "assign"]:
            return formal.assign(self, db, actor, p)
        if parts == ["researcher", "protocol"]:
            if actor not in self.researchers:
                raise StudyError("需要研究者权限", 403)
            old = repo.get(db, "study2_protocol")
            self.revision(old, p)
            value = protocol(p.get("protocol"))
            if value["status"] == "pilot" and p.get("acknowledge_draft") is not True:
                raise StudyError("请明确确认仅用于试用、参数尚非正式协议")
            old.update(value=value, revision=old["revision"] + 1)
            repo.save(db, old)
            repo.event(db, actor, "protocol_updated", protocol=value)
            return old
        if parts == ["enrollments"]:
            existing = repo.maybe(db, "enrollment_" + actor)
            if existing:
                return existing
            allocation = repo.maybe(db, "allocation_" + actor)
            current = self._entry_protocol(db, allocation)
            if current is None:
                raise StudyError("请等待研究者完成账号分配", 409, "unassigned")
            if p.get("consent") is not True:
                raise StudyError("请阅读说明并同意参加研究")
            zone = text(p.get("timezone"), "时区", 80)
            try:
                ZoneInfo(zone)
            except Exception:
                raise StudyError("无效时区")
            e = {
                "id": "enrollment_" + actor,
                "kind": "enrollment",
                "owner": actor,
                "revision": 0,
                "status": "active",
                "participant_code": uid("P")[-8:].upper(),
                "timezone": zone,
                "protocol": deepcopy(current),
                "profile_draft": {"answers": {}},
                "profile_id": None,
                "created_at": self.clock(),
                "consent_at": self.clock(),
                **({"guided": True} if p.get("guided") is True else {}),
            }
            if allocation:
                e.update(
                    track=allocation["track"],
                    guided=True,
                    participant_code=allocation["participant_code"],
                )
            repo.save(db, e)
            repo.event(db, actor, "enrolled", protocol_version=current["version"])
            return e
        e = self.enrollment(db, actor)
        if parts == ["dates"]:
            return formal.schedule(self, db, e, p)
        if parts == ["background"]:
            self.revision(e, p)
            if e.get("background") or e.get("profile_id"):
                raise StudyError("背景信息已经提交", 409)
            methods = p.get("methods")
            if (
                p.get("stage") not in ("本科生", "硕士研究生", "博士研究生", "其他")
                or p.get("frequency")
                not in ("从不", "很少", "有时", "经常", "几乎每天")
                or not isinstance(methods, list)
                or not methods
                or any(
                    x
                    not in (
                        "脑中安排",
                        "纸笔",
                        "待办清单",
                        "日历",
                        "AI 工具",
                        "其他",
                        "不做计划",
                    )
                    for x in methods
                )
                or len(set(methods)) != len(methods)
                or ("不做计划" in methods and len(methods) != 1)
            ):
                raise StudyError("请核对学历、频率与计划方式")
            e["background"] = dict(
                stage=p["stage"],
                major=text(p.get("major"), "专业方向", 120),
                frequency=p["frequency"],
                methods=methods,
            )
            e["revision"] += 1
            repo.save(db, e)
            repo.event(db, actor, "background_submitted")
            return e
        if parts == ["instructions"]:
            self.revision(e, p)
            if e.get("track") and not e.get("dates"):
                raise StudyError("请先确认学习日期", 409)
            if not e.get("profile_id") or not e["profile_draft"].get("confirmed"):
                raise StudyError("请先确认工作方式", 409)
            binding = db.execute(
                "SELECT body FROM study2_bindings WHERE owner=?", (actor,)
            ).fetchone()
            if not binding or json.loads(binding[0]).get("status") != "confirmed":
                raise StudyError("请先完成飞书测试确认", 409)
            e["instructions_at"] = self.clock()
            e["revision"] += 1
            repo.save(db, e)
            repo.event(db, actor, "instructions_acknowledged")
            return e
        if parts in (["profile", "draft"], ["profile", "confirm"]):
            self.revision(e, p)
            if e.get("track") and e.get("profile_id"):
                raise StudyError("工作方式已确认", 409)
            if e.get("guided") and not e.get("background"):
                raise StudyError("请先填写背景信息", 409)
            raw = p.get("profile", {})
            if not isinstance(raw, dict) or not isinstance(raw.get("answers"), dict):
                raise StudyError("Profile 格式无效")
            e["profile_draft"] = deepcopy(raw)
            e["profile_draft"]["confirmed"] = False
            if parts[-1] == "confirm":
                normalized = profiles.confirm(raw)
                v = repo.add(
                    db,
                    "profile",
                    actor,
                    raw=raw,
                    normalized=normalized,
                    answer_hash=digest(raw["answers"]),
                    confirmed_at=self.clock(),
                )
                e["profile_id"] = v["id"]
                e["profile_draft"]["confirmed"] = True
            # Previous immutable confirmed version remains available to existing days.
            e["revision"] += 1
            repo.save(db, e)
            repo.event(db, actor, "profile_" + parts[-1], revision=e["revision"])
            return e
        if parts == ["withdraw"]:
            e["status"] = "withdrawn"
            repo.save(db, e)
            for d in repo.list(db, "day", actor):
                d["status"] = "withdrawn"
                d["revision"] += 1
                repo.save(db, d)
                self.cancel(db, d)
            self.release_withdrawn_binding(db, actor)
            repo.event(db, actor, "withdrawn")
            return e
        if parts == ["feishu", "binding"]:
            if not self.feishu or not self.feishu.configured:
                raise StudyError("飞书应用尚未配置", 503)
            code = secrets.token_urlsafe(12)
            expires = (instant(self.clock()) + timedelta(minutes=10)).isoformat()
            body = {"status": "awaiting_message", "expires_at": expires}
            existing = db.execute(
                "SELECT open_id FROM study2_bindings WHERE owner=?", (actor,)
            ).fetchone()
            if existing and existing[0]:
                raise StudyError("已绑定；更换账号请联系研究者核对", 409)
            db.execute(
                "INSERT INTO study2_bindings(owner,code_hash,expires_at,body) VALUES(?,?,?,?) ON CONFLICT(owner) DO UPDATE SET code_hash=excluded.code_hash,expires_at=excluded.expires_at,body=excluded.body",
                (actor, digest(code), expires, encode(body)),
            )
            return {"code": "BIND " + code, **body}
        if parts == ["feishu", "test"]:
            row = db.execute(
                "SELECT open_id,body FROM study2_bindings WHERE owner=?", (actor,)
            ).fetchone()
            if not row or not row[0]:
                raise StudyError("请先完成飞书绑定", 409)
            if any(
                r["purpose"] == "test"
                and r["status"] in ("queued", "sending", "platform_accepted")
                for r in repo.list(db, "reminder", actor)
            ):
                raise StudyError("已有测试消息，请检查接收情况；失败记录可重试", 409)
            r = repo.add(
                db,
                "reminder",
                actor,
                purpose="test",
                status="queued",
                due_at=self.clock(),
                day_id=None,
                node_id=None,
            )
            return r
        if parts == ["feishu", "confirm-test"]:
            if not any(
                r["purpose"] == "test" and r["status"] == "platform_accepted"
                for r in repo.list(db, "reminder", actor)
            ):
                raise StudyError("尚无平台已接受的测试消息", 409)
            row = db.execute(
                "SELECT body FROM study2_bindings WHERE owner=?", (actor,)
            ).fetchone()
            body = json.loads(row[0])
            body.update(test_confirmed_at=self.clock(), status="confirmed")
            db.execute(
                "UPDATE study2_bindings SET body=? WHERE owner=?", (encode(body), actor)
            )
            return body
        if parts == ["days"]:
            if e.get("guided") and not e.get("instructions_at"):
                raise StudyError("请先完成飞书测试并阅读操作说明", 409)
            if not e["profile_id"] or not e["profile_draft"].get("confirmed"):
                raise StudyError("请先确认当前 Profile", 409)
            days = sorted(repo.list(db, "day", actor), key=lambda d: d["date"])
            date = (
                instant(self.clock())
                .astimezone(ZoneInfo(e["timezone"]))
                .date()
                .isoformat()
            )
            same = next((d for d in days if d["date"] == date), None)
            if same:
                return same
            if any(d["status"] != "closed" for d in days):
                raise StudyError("请先提交上一研究日的回顾", 409)
            if len(days) >= len(e["protocol"]["day_modes"]):
                raise StudyError("所有研究日已创建，请填写结束问卷", 409)
            if e.get("track"):
                if date != e["dates"][len(days)]:
                    raise StudyError("请在约定日期开始当天的学习安排", 409)
            elif (
                days
                and (
                    datetime.fromisoformat(date)
                    - datetime.fromisoformat(days[-1]["date"])
                ).days
                != 1
            ):
                raise StudyError(
                    "研究日未连续，请联系研究者处理；不自动把缺失日当成有效研究日", 409
                )
            d = repo.add(
                db,
                "day",
                actor,
                date=date,
                timezone=e["timezone"],
                mode=e["protocol"]["day_modes"][len(days)],
                track=e.get("track"),
                protocol=e["protocol"],
                profile_id=e["profile_id"],
                revision=0,
                status="setup",
                setup=None,
                active_plan_id=None,
                comparison_opt_out=False,
                latest_state_id=None,
                shadow_state_id=None,
            )
            repo.event(db, actor, "day_created", day_id=d["id"], mode=d["mode"])
            return d
        if parts == ["final-survey"]:
            if e.get("track"):
                raise StudyError("已在每日回顾中记录评价", 409)
            days = repo.list(db, "day", actor)
            if len(days) != len(e["protocol"]["day_modes"]) or any(
                d["status"] != "closed" for d in days
            ):
                raise StudyError("请先完成所有研究日回顾", 409)
            answers = {k: integer(p.get(k), 1, 7, k) for k in ("u1", "u2")}
            s = repo.add(
                db,
                "survey",
                actor,
                type="final",
                answers=answers,
                version=e["protocol"]["questionnaire_version"],
            )
            e["status"] = "completed"
            repo.save(db, e)
            return s
        if len(parts) != 3 or parts[0] != "days":
            raise KeyError("/".join(parts))
        d = self.owned(db, actor, parts[1], "day")
        self.revision(d, p)
        if d["status"] in ("closed", "withdrawn"):
            raise StudyError("此研究日已结束", 409)
        action = parts[2]
        if not is_study_day(d, self.clock()):
            # A late review closes the original day without creating activity for it.
            if action != "review" or not d["setup"]:
                raise StudyError(
                    "该研究日已过，不能再更改安排或上报进度。请刷新页面核对日期。", 409
                )
        if action in ("setup", "edit-plan", "initial-plan", "suggestion") and any(
            n.get("action") == "state"
            for n in repo.list(db, "node", actor)
            if n["day_id"] == d["id"]
        ):
            raise StudyError("请先回答或跳过当前节点的状态题，再修改上下文", 409)
        v5 = bool(d.get("track"))
        if v5:
            if action == "morning":
                if d.get("morning_id") or d.get("setup"):
                    raise StudyError("已提交晨间记录", 409)
                record = repo.add(
                    db,
                    "state",
                    actor,
                    day_id=d["id"],
                    node_id=None,
                    source="morning",
                    answered_at=self.clock(),
                    **self.state_answers(p, d)
                )
                d.update(morning_id=record["id"], revision=d["revision"] + 1)
                repo.save(db, d)
                return {"recorded": True, "revision": d["revision"]}
            if not d.get("morning_id"):
                raise StudyError("请先填写或跳过晨间问题", 409)
            if (
                action in ("voluntary-state", "state-response", "timing-rating")
                and d["mode"] == "B1"
            ):
                raise StudyError("当前没有待完成的操作", 409)
            if action == "comparison-opt-out":
                raise StudyError("请对当前建议单独选择", 409)
            if (
                action
                in (
                    "suggestion",
                    "voluntary-state",
                    "progress",
                    "edit-plan",
                    "no-change",
                    "review",
                )
                and not d["active_plan_id"]
            ):
                raise StudyError("请先确认今日初稿", 409)
            if action == "comparison" and d["track"] != "supplement":
                raise StudyError("当前没有待完成的选择", 409)
        if action == "setup":
            value = setup(
                p.get("setup"),
                d["date"],
                d["timezone"],
                d["protocol"]["minimum_chunk_minutes"],
            )
            if v5:
                for task, raw in zip(value["tasks"], p["setup"]["tasks"]):
                    task["carried_over"] = raw.get("carried_over") is True
                if not d["active_plan_id"]:
                    d["morning_load"] = formal.check_morning(
                        dict(value, not_before=self.not_before(d)),
                        evening_test=self.evening_test(d),
                    )
                else:
                    errors = precheck(dict(value, not_before=self.not_before(d)))[
                        "errors"
                    ]
                    if errors:
                        raise StudyError("；".join(errors))
            if d["active_plan_id"]:
                original = {t["id"] for t in d["setup"]["tasks"]}
                if original - {t["id"] for t in value["tasks"]}:
                    raise StudyError(
                        "已有任务不能直接删除；今天不做的请将当天目标设为 0"
                    )
                d["proposed_setup"] = value
                if v5:
                    if not any(t["target_minutes"] for t in value["tasks"]):
                        raise StudyError("如今天已结束，请在每日回顾中核对任务。")
                    if any(
                        n["day_id"] == d["id"]
                        and n["status"] == "pending"
                        and instant(n["start_at"]) <= instant(self.clock())
                        for n in repo.list(db, "node", actor)
                    ):
                        raise StudyError(
                            "请先更新已开始的任务进度，再修改任务或时间。", 409
                        )
                    self.enqueue(db, d, "suggestion", self.context(db, d))
            else:
                d["setup"] = value
                d["status"] = "setup"
        elif action == "edit-plan":
            if not d["active_plan_id"]:
                raise StudyError("请先生成初稿", 409)
            active = repo.get(db, d["active_plan_id"])
            pending = [
                n
                for n in repo.list(db, "node", actor)
                if n["day_id"] == d["id"] and n["status"] == "pending"
            ]
            output = deepcopy(active["output"])
            output["blocks"] = [
                {k: n[k] for k in ("task_id", "start_at", "end_at", "locked") if k in n}
                for n in pending
            ]
            output["breaks"] = [
                b
                for b in output.get("breaks", [])
                if instant(b["end_at"]) > instant(self.clock())
            ]
            output["explanation"] = "用户手动编辑的待确认稿"
            repo.add(
                db,
                "plan",
                actor,
                day_id=d["id"],
                source_plan_id=active["id"],
                output=output,
                status="candidate",
                visible=True,
                base_revision=d["revision"] + 1,
                context=self.context(db, d, lead=False),
            )
        elif action == "initial-plan":
            if not d["setup"]:
                raise StudyError("请先保存任务和时间", 409)
            if d["active_plan_id"]:
                raise StudyError("已有确认计划，不能重新初始化", 409)
            context = self.context(db, d)
            checks = precheck(context)
            if checks["errors"]:
                raise StudyError("；".join(checks["errors"]))
            self.enqueue(db, d, "initial", context)
        elif action == "confirm-plan":
            plan = self.owned(db, actor, p.get("plan_id"), "plan")
            if (
                plan["day_id"] != d["id"]
                or not plan.get("visible")
                or plan["base_revision"] != d["revision"]
            ):
                raise StudyError("候选已过期，请刷新后重新生成", 409)
            if plan.get("comparison_id"):
                c = repo.get(db, plan["comparison_id"])
                if c.get("selected_plan_id") != plan["id"]:
                    raise StudyError("请先完成比较评分及选择", 409)
            output = p.get("plan")
            if v5 and not d["active_plan_id"]:
                d["original_tasks"] = deepcopy(d["setup"]["tasks"])
            context = self.context(db, d, lead=False)
            if v5 and not plan.get("job_id"):
                context.pop("locked_blocks", None)
            errors = validate_plan(context, output)
            if errors:
                raise StudyError("；".join(errors))
            if v5:
                output = trial_plans.clean_output(output)
                if (
                    trial_plans.uses_reserved(context, output)
                    and p.get("confirm_reserved") is not True
                ):
                    raise StudyError("安排占用了希望留空的时段，请先核对并确认。")
                plan["reserved_confirmed"] = trial_plans.uses_reserved(context, output)
                plan["response"] = (
                    "accepted"
                    if trial_plans.signature(output)
                    == trial_plans.signature(plan["output"])
                    else "edited"
                )
                if p.get("fit") is not None:
                    plan["fit"] = integer(p["fit"], 1, 5, "建议评价")
                repo.save(db, plan)
            final = repo.add(
                db,
                "plan",
                actor,
                day_id=d["id"],
                output=output,
                source_plan_id=plan["id"],
                status="confirmed",
                visible=True,
                confirmed_at=self.clock(),
                base_revision=d["revision"],
                condition=plan.get("condition"),
            )
            if d.get("proposed_setup"):
                d["setup"] = d.pop("proposed_setup")
            self.activate(db, d, final)
            if plan.get("comparison_id"):
                c = repo.get(db, plan["comparison_id"])
                c["final_plan_id"] = final["id"]
                repo.save(db, c)
                if v5:
                    d["revision"] += 1
                    repo.save(db, d)
                    repo.event(
                        db, actor, "confirm-plan", day_id=d["id"], plan_id=final["id"]
                    )
                    return {"day_id": d["id"], "revision": d["revision"]}
                node = repo.get(db, c["node_id"])
                decision = repo.get(db, node["decision_id"])
                baseline = repo.get(db, c["condition_plans"]["B1"])["output"]
                changed = difference(
                    baseline, output, d["protocol"]["difference_minutes"], d["timezone"]
                )["material"]
                if not decision["final_ask"] and changed:
                    d.setdefault("first_divergence_candidate", c["id"])
                    repo.event(
                        db,
                        actor,
                        "trajectory_divergence_requires_review",
                        day_id=d["id"],
                        comparison_id=c["id"],
                        final_plan_id=final["id"],
                    )
        elif action == "progress":
            n = self.owned(db, actor, p.get("node_id"), "node")
            if (
                n["day_id"] != d["id"]
                or n["status"] != "pending"
                or n["plan_id"] != d["active_plan_id"]
            ):
                raise StudyError("此节点已更新或已被新计划替换", 409)
            branch = p.get("status")
            if v5 and branch == "stop_today":
                p = dict(p, today_remaining_minutes=0)
            if branch not in ("completed", "paused", "still_working") and not (
                v5 and branch == "stop_today"
            ):
                raise StudyError("请选择任务进度")
            if instant(n["start_at"]) > instant(self.clock()):
                raise StudyError("尚未到这段任务的开始时间；请先修改计划", 409)
            if any(
                j["status"] in ("queued", "running")
                for j in repo.list(db, "job", actor)
                if j["day_id"] == d["id"]
            ):
                raise StudyError("上一操作正在处理中，请等待结果", 409)
            if any(
                x.get("action") == "state"
                for x in repo.list(db, "node", actor)
                if x["day_id"] == d["id"]
            ):
                raise StudyError("请先回答或跳过上一节点的状态问题", 409)
            if branch == "still_working":
                extra = integer(p.get("extra_minutes"), 1, 240, "还需分钟")
                self.extend(db, d, n, extra)
                report = repo.add(
                    db,
                    "progress",
                    actor,
                    day_id=d["id"],
                    node_id=n["id"],
                    channel=p.get("_channel", "web"),
                    task_id=n["task_id"],
                    status=branch,
                    extra_minutes=extra,
                    reported_at=self.clock(),
                )
                repo.event(
                    db, actor, "still_working", day_id=d["id"], progress_id=report["id"]
                )
            else:
                t = next(t for t in d["setup"]["tasks"] if t["id"] == n["task_id"])
                remaining = integer(
                    p.get("remaining_minutes"), 0, 1440, "整项任务剩余分钟"
                )
                stopped = p.get("stopped_at") or self.clock()
                if instant(stopped) > instant(self.clock()) or instant(
                    stopped
                ) < instant(n["start_at"]):
                    raise StudyError("停止时间必须介于本段开始和现在")
                if (
                    branch == "completed"
                    and instant(self.clock()) - instant(n["end_at"])
                    >= timedelta(minutes=d["protocol"]["late_report_minutes"])
                    and not p.get("stopped_at")
                ):
                    raise StudyError("迟报完成时请补充实际完成时间")
                if branch == "completed" and remaining > t["remaining_minutes"]:
                    raise StudyError("完成一段后剩余量不应增加；如需增加请选暂停说明")
                old = t["remaining_minutes"]
                done = max(0, old - remaining)
                t["remaining_minutes"] = remaining
                t["target_minutes"] = max(0, min(remaining, t["target_minutes"] - done))
                if "today_remaining_minutes" in p:
                    t["target_minutes"] = integer(
                        p["today_remaining_minutes"],
                        0,
                        min(remaining, 1440),
                        "今天后续目标分钟",
                    )
                if p.get("new_unavailability"):
                    updated = deepcopy(d["setup"])
                    updated["fixed_events"] += p["new_unavailability"]
                    d["setup"] = setup(
                        updated,
                        d["date"],
                        d["timezone"],
                        d["protocol"]["minimum_chunk_minutes"],
                    )
                # A new progress report supersedes an unconfirmed edit to the remaining workload.
                d.pop("proposed_setup", None)
                reason = text(p.get("reason", ""), "暂停说明", optional=True)
                if v5 and d["mode"] == "B1" and reason:
                    raise StudyError("请核对进度字段")
                if v5 and branch not in ("paused", "stop_today"):
                    reason = ""
                report = repo.add(
                    db,
                    "progress",
                    actor,
                    day_id=d["id"],
                    node_id=n["id"],
                    channel=p.get("_channel", "web"),
                    task_id=n["task_id"],
                    status=branch,
                    remaining_minutes=remaining,
                    previous_remaining_minutes=old,
                    reason=reason,
                    state_disclosed_in_progress="not_classified",
                    stopped_at=stopped,
                    stopped_at_source=(
                        "self_report" if p.get("stopped_at") else "report_time_only"
                    ),
                    reported_at=self.clock(),
                    planned_end_at=n["end_at"],
                )
                n.update(
                    status="reported",
                    progress_id=report["id"],
                    progress_status=branch,
                    action="decision_pending",
                )
                repo.save(db, n)
                self.cancel(db, d, node_id=n["id"])
                if v5 and t["target_minutes"] == 0:
                    for old_node in repo.list(db, "node", actor):
                        if (
                            old_node["day_id"] == d["id"]
                            and old_node["task_id"] == t["id"]
                            and old_node["status"] == "pending"
                        ):
                            old_node["status"] = "superseded"
                            repo.save(db, old_node)
                            self.cancel(db, d, node_id=old_node["id"])
                context = self.context(db, d)
                if not context["tasks"]:
                    n["action"] = "done"
                    if v5:
                        for old_node in repo.list(db, "node", actor):
                            if (
                                old_node["day_id"] == d["id"]
                                and old_node["status"] == "pending"
                            ):
                                old_node["status"] = "superseded"
                                repo.save(db, old_node)
                                self.cancel(db, d, node_id=old_node["id"])
                    repo.save(db, n)
                elif d["mode"] == "B1":
                    self.enqueue(db, d, "suggestion", context, node_id=n["id"])
                    n["action"] = "generation_pending"
                    repo.save(db, n)
                else:
                    shadow = deepcopy(context)
                    if v5:
                        shadow["previous_inquiries"] = [
                            dict(
                                node_id=s["node_id"],
                                answered_at=s["answered_at"],
                                skipped=s["skipped"],
                            )
                            for s in repo.list(db, "state", actor)
                            if s["day_id"] == d["id"] and s["source"] == "system"
                        ]
                    shadow["prior_state"] = self.state_value(
                        db,
                        (
                            d.get("shadow_state_id")
                            if d["mode"] == "dense"
                            else d.get("latest_state_id")
                        ),
                    )
                    self.enqueue(
                        db,
                        d,
                        "decision",
                        shadow,
                        node_id=n["id"],
                        planning_context=context,
                    )
                repo.event(
                    db,
                    actor,
                    "progress_reported",
                    day_id=d["id"],
                    progress_id=report["id"],
                )
        elif action == "state-response":
            n = self.owned(db, actor, p.get("node_id"), "node")
            if n["day_id"] != d["id"] or n.get("action") != "state":
                raise StudyError("当前节点没有待回答的状态问题", 409)
            values = self.state_answers(p, d)
            state = repo.add(
                db,
                "state",
                actor,
                day_id=d["id"],
                node_id=n["id"],
                source="system",
                answered_at=self.clock(),
                **values
            )
            decision = repo.get(db, n["decision_id"])
            context = deepcopy(n["planning_context"])
            # Shared planning time is frozen after the response, prior state remains pre-response.
            context["not_before"] = self.not_before(d)
            if not values["skipped"]:
                d["latest_state_id"] = state["id"]
                if decision["final_ask"]:
                    d["shadow_state_id"] = state["id"]
            n.update(action="generation_pending", state_id=state["id"])
            repo.save(db, n)
            purpose = (
                "pair"
                if d["mode"] == "dense"
                and not d["comparison_opt_out"]
                and not values["skipped"]
                else "suggestion"
            )
            use_current = not values["skipped"] and not (
                d["mode"] == "dense"
                and d["comparison_opt_out"]
                and d["protocol"]["single_candidate"] == "B1"
            )
            self.enqueue(
                db,
                d,
                purpose,
                context,
                node_id=n["id"],
                current_state=(
                    self.state_value(db, state["id"]) if use_current else None
                ),
            )
            repo.event(
                db,
                actor,
                "state_skipped" if values["skipped"] else "state_answered",
                day_id=d["id"],
                node_id=n["id"],
            )
        elif action == "voluntary-state":
            if any(
                j["status"] in ("queued", "running")
                for j in repo.list(db, "job", actor)
                if j["day_id"] == d["id"]
            ) or any(
                n.get("action") == "state"
                for n in repo.list(db, "node", actor)
                if n["day_id"] == d["id"]
            ):
                raise StudyError(
                    "请先完成正在处理的节点；避免当前回答进入尚未完成的答前判断", 409
                )
            before = self.context(db, d) if v5 else None
            values = self.state_answers(p, d)
            if values["skipped"]:
                raise StudyError("主动上报请填写状态")
            s = repo.add(
                db,
                "state",
                actor,
                day_id=d["id"],
                source="voluntary",
                answered_at=self.clock(),
                **values
            )
            d["latest_state_id"] = s["id"]
            d["shadow_state_id"] = s["id"]
            if v5 and before["tasks"]:
                self.enqueue(
                    db,
                    d,
                    "suggestion",
                    before,
                    current_state=self.state_value(db, s["id"]),
                )
            repo.event(
                db, actor, "voluntary_state_submitted", day_id=d["id"], state_id=s["id"]
            )
        elif action == "suggestion":
            if any(
                n["status"] == "pending"
                and instant(n["start_at"])
                <= instant(self.clock())
                < instant(n["end_at"])
                for n in repo.list(db, "node", actor)
                if n["day_id"] == d["id"]
            ):
                raise StudyError("请先报告当前任务进度，再请求调整建议", 409)
            self.enqueue(db, d, "suggestion", self.context(db, d))
        elif action == "comparison" and v5:
            if not formal.pick_plan(self, db, d, p):
                return {"recorded": True, "revision": d["revision"]}
        elif action == "comparison":
            c = self.owned(db, actor, p.get("comparison_id"), "comparison")
            if (
                c["day_id"] != d["id"]
                or c["base_revision"] != d["revision"]
                or c.get("submitted_at")
            ):
                raise StudyError("比较已提交或过期", 409)
            ratings = p.get("ratings", {})
            if p.get("draft") is not True:
                for label in ("X", "Y"):
                    for key in ("appropriate", "state_fit", "feasible"):
                        integer(ratings.get(label, {}).get(key), 1, 5, "方案评分")
                choice = p.get("choice")
                if choice not in ("X", "Y", "no_change"):
                    raise StudyError("请选择方案或不调整")
                reason = text(p.get("reason"), "选择理由")
                if len("".join(reason.split())) < 10:
                    raise StudyError("选择理由至少 10 个非空白字符")
                c.update(
                    choice=choice,
                    reason=reason,
                    submitted_at=self.clock(),
                    selected_plan_id=c["mapping"].get(choice),
                )
                if choice == "no_change":
                    d.pop("proposed_setup", None)
                if choice != "no_change":
                    plan = repo.get(db, c["selected_plan_id"])
                    plan.update(
                        visible=True,
                        base_revision=d["revision"] + 1,
                        comparison_id=c["id"],
                    )
                    repo.save(db, plan)
            c["ratings"] = ratings
            repo.save(db, c)
            if p.get("draft") is True:
                return {"recorded": True, "revision": d["revision"]}
        elif action == "exposure":
            kind = p.get("type")
            rid = p.get("id")
            target = self.owned(db, actor, rid, kind)
            if (
                kind not in ("node", "comparison", "plan")
                or target["day_id"] != d["id"]
            ):
                raise StudyError("显示记录无效")
            if kind == "plan" and (
                not v5
                or not target.get("visible")
                or target["base_revision"] != d["revision"]
                or target["status"] != "candidate"
            ):
                raise StudyError("显示记录无效")
            if kind == "node" and target.get("action") != "state":
                raise StudyError("状态题尚不可显示", 409)
            target.setdefault("displayed_at", self.clock())
            repo.save(db, target)
            repo.event(
                db,
                actor,
                {
                    "node": "invitation_displayed",
                    "comparison": "comparison_displayed",
                    "plan": "plan_displayed",
                }[kind],
                day_id=d["id"],
                entity_id=rid,
            )
            return {"recorded": True, "revision": d["revision"]}
        elif action == "timing-rating":
            n = self.owned(db, actor, p.get("node_id"), "node")
            if (
                n["day_id"] != d["id"]
                or d["mode"] not in ("selective", "B2", "supplement")
                or not n.get("state_id")
            ):
                raise StudyError("此节点没有实际询问记录", 409)
            if v5 and p.get("skipped") is True:
                n["timing_skipped"] = True
            else:
                n["timing_rating"] = integer(p.get("rating"), 1, 3, "询问时机")
            repo.save(db, n)
            return {"recorded": True, "revision": d["revision"]}
        elif action == "comparison-opt-out":
            d["comparison_opt_out"] = True
            for c in repo.list(db, "comparison", actor):
                if c["day_id"] == d["id"] and not c.get("submitted_at"):
                    c["excluded_reason"] = "opt_out"
                    repo.save(db, c)
            repo.event(db, actor, "comparison_opt_out", day_id=d["id"])
        elif action == "no-change":
            plan = self.owned(db, actor, p.get("plan_id"), "plan")
            if plan["day_id"] != d["id"] or not plan.get("visible"):
                raise KeyError(p.get("plan_id"))
            if v5:
                if (
                    plan["status"] != "candidate"
                    or plan["base_revision"] != d["revision"]
                ):
                    raise StudyError("建议已过期", 409)
                plan["response"] = "keep"
                if p.get("fit") is not None:
                    plan["fit"] = integer(p["fit"], 1, 5, "建议评价")
                repo.save(db, plan)
            d.pop("proposed_setup", None)
            repo.event(db, actor, "no_change", day_id=d["id"], plan_id=p.get("plan_id"))
        elif action == "retry":
            j = self.owned(db, actor, p.get("job_id"), "job")
            if j["day_id"] != d["id"] or j["status"] not in ("failed", "stale"):
                raise StudyError("只有失败或过期作业可以重试", 409)
            if j["purpose"] in ("pair", "decision"):
                raise StudyError(
                    "本次处理无法重新运行，请继续当前计划或请求一份新建议",
                    409,
                )
            self.enqueue(
                db,
                d,
                "initial" if not d["active_plan_id"] else "suggestion",
                self.context(db, d),
                retry_of=j["id"],
            )
        elif action == "review":
            answers = p.get("answers", {})
            if not isinstance(answers, dict):
                raise StudyError("问卷格式无效")
            if v5:
                allowed = (
                    {"fit", "feasibility", "burden", "help", "u1", "u2"}
                    if d["track"] == "main"
                    else {"reflection"}
                )
                if d["mode"] == "B2":
                    allowed.update(("missed", "missed_event"))
                if set(answers) - allowed - {"task_marks"} or not isinstance(
                    answers.get("task_marks", {}), dict
                ):
                    raise StudyError("请核对问卷字段")
            if p.get("draft") is not True:
                if v5:
                    formal.validate_review(d, answers)
                    if answers.get("missed_event") and (
                        answers.get("missed") != "yes"
                        or not any(
                            n["day_id"] == d["id"]
                            and n["id"] == answers["missed_event"]
                            for n in repo.list(db, "node", actor)
                        )
                    ):
                        raise StudyError("请核对关联的任务段")
                else:
                    for k in ("e1", "e2", "e3"):
                        if answers.get(k) != "na":
                            integer(answers.get(k), 1, 5, k)
                    integer(answers.get("frequency"), 1, 5, "询问次数感受")
                    text(answers.get("moment"), "具体时刻（可填没有）")
                marks = answers.get("task_marks", {})
                if (
                    not isinstance(marks, dict)
                    or set(marks) - {t["id"] for t in d["setup"]["tasks"]}
                    or any(
                        v
                        not in (
                            "completed",
                            "not_completed",
                            "unmarked",
                            "deferred",
                            "cancelled",
                        )
                        for v in marks.values()
                    )
                ):
                    raise StudyError("任务补标无效")
                d["status"] = "closed"
                if v5 and len(repo.list(db, "day", actor)) == len(e["dates"]):
                    e.update(status="completed", revision=e["revision"] + 1)
                    repo.save(db, e)
                self.cancel(db, d)
                for n in repo.list(db, "node", actor):
                    if n["day_id"] == d["id"]:
                        if n["status"] == "pending":
                            n["status"] = "unanswered"
                        if n.get("action") == "state":
                            n["action"] = "unanswered_state"
                        repo.save(db, n)
            d["review_draft"] = answers
            repo.add(
                db,
                "survey",
                actor,
                day_id=d["id"],
                type="daily",
                answers=answers,
                draft=p.get("draft") is True,
                version=d["protocol"]["questionnaire_version"],
            )
        else:
            raise KeyError(action)
        d["revision"] += 1
        for c in repo.list(db, "comparison", actor):
            if (
                c["day_id"] == d["id"]
                and not c.get("submitted_at")
                and c["base_revision"] != d["revision"]
            ):
                c.setdefault("excluded_reason", "context_changed")
                repo.save(db, c)
        repo.save(db, d)
        repo.event(db, actor, action, day_id=d["id"], revision=d["revision"])
        return {"day_id": d["id"], "revision": d["revision"]}

    def not_before(self, d, lead=True):
        dt = instant(self.clock()).astimezone(ZoneInfo(d["timezone"]))
        dt = dt.replace(second=0, microsecond=0) + timedelta(
            minutes=(d["protocol"]["generation_lead_minutes"] if lead else 1)
        )
        return dt.isoformat()

    def state_value(self, db, sid):
        if not sid:
            return None
        s = self.repo.get(db, sid)
        return {
            k: s[k]
            for k in ("id", "answered_at", "source", "energy", "focus", "stress")
            if k in s
        }

    def context(self, db, d, lead=True):
        if not d["setup"]:
            raise StudyError("请先填写当天任务")
        context = deepcopy(d.get("proposed_setup") or d["setup"])
        context["tasks"] = [t for t in context["tasks"] if t["target_minutes"] > 0]
        p = self.repo.get(db, d["profile_id"])
        context.update(
            work_profile=profiles.for_model(p["normalized"], d["protocol"]),
            not_before=self.not_before(d, lead),
            prior_state=self.state_value(db, d.get("latest_state_id")),
            state_scale=d["protocol"]["state_scale"],
            state_labels=d["protocol"]["state_labels"],
            confirmed_plan=(
                self.repo.get(db, d["active_plan_id"])["output"]
                if d["active_plan_id"]
                else None
            ),
            progress=[
                {
                    k: r.get(k)
                    for k in (
                        "id",
                        "node_id",
                        "task_id",
                        "status",
                        "remaining_minutes",
                        "extra_minutes",
                        "reason",
                        "stopped_at",
                        "stopped_at_source",
                        "reported_at",
                    )
                }
                for r in self.repo.list(db, "progress", d["owner"])
                if r["day_id"] == d["id"]
            ],
        )
        if d.get("track"):
            for t in context["tasks"]:
                t.pop("carried_over", None)
            trial_plans.attach_periods(p["normalized"], context)
        if d.get("track") and context["confirmed_plan"]:
            pending = [
                n
                for n in self.repo.list(db, "node", d["owner"])
                if n["day_id"] == d["id"]
                and n["status"] == "pending"
                and n["plan_id"] == d["active_plan_id"]
            ]
            context["locked_blocks"] = [
                dict(
                    task_id=b["task_id"],
                    start_at=b["start_at"],
                    end_at=b["end_at"],
                    locked=True,
                )
                for b in pending
                if b.get("locked")
            ]
            context["confirmed_plan"] = trial_plans.clean_output(
                dict(
                    blocks=sorted(pending, key=lambda b: instant(b["start_at"])),
                    breaks=[
                        b
                        for b in context["confirmed_plan"].get("breaks", [])
                        if instant(b["end_at"]) > instant(self.clock())
                    ],
                )
            )
        return context

    def state_answers(self, p, d):
        if p.get("skipped") is True:
            return {"skipped": True}
        return {
            "skipped": False,
            **{
                k: integer(p.get(k), 1, d["protocol"]["state_scale"], k)
                for k in ("energy", "focus", "stress")
            },
        }

    def cancel(self, db, d, node_id=None):
        for r in self.repo.list(db, "reminder", d["owner"]):
            if (
                r.get("day_id") == d["id"]
                and r["status"] == "queued"
                and (node_id is None or r["node_id"] == node_id)
            ):
                r["status"] = "cancelled"
                self.repo.save(db, r)

    def activate(self, db, d, plan):
        self.cancel(db, d)
        for n in self.repo.list(db, "node", d["owner"]):
            if n["day_id"] == d["id"] and n["status"] == "pending":
                n["status"] = "superseded"
                self.repo.save(db, n)
        if d["active_plan_id"]:
            old = self.repo.get(db, d["active_plan_id"])
            old["status"] = "superseded"
            self.repo.save(db, old)
        d["active_plan_id"] = plan["id"]
        d["status"] = "active"
        if d.get("track") and not any(
            r.get("day_id") == d["id"]
            and r["purpose"] == "evening"
            and r["status"] in ("platform_accepted", "sending")
            for r in self.repo.list(db, "reminder", d["owner"])
        ):
            evening = (
                instant(self.clock())
                .astimezone(ZoneInfo(d["timezone"]))
                .replace(hour=21, minute=0, second=0, microsecond=0)
            )
            at = max(
                [evening, instant(self.clock())]
                + [instant(b["end_at"]) for b in plan["output"]["blocks"]]
            )
            self.repo.add(
                db,
                "reminder",
                d["owner"],
                day_id=d["id"],
                node_id=None,
                purpose="evening",
                due_at=at.isoformat(),
                status="queued",
            )
        for b in plan["output"]["blocks"]:
            n = self.repo.add(
                db,
                "node",
                d["owner"],
                day_id=d["id"],
                plan_id=plan["id"],
                task_id=b["task_id"],
                locked=b.get("locked") is True,
                start_at=b["start_at"],
                end_at=b["end_at"],
                status="pending",
                action=None,
            )
            self.repo.add(
                db,
                "reminder",
                d["owner"],
                day_id=d["id"],
                node_id=n["id"],
                purpose="progress",
                due_at=b["end_at"],
                status="queued",
            )

    def extend(self, db, d, n, extra):
        pending = [
            x
            for x in self.repo.list(db, "node", d["owner"])
            if x["day_id"] == d["id"] and x["status"] == "pending"
        ]
        start = instant(self.clock()).replace(second=0, microsecond=0)
        if instant(self.clock()).second or instant(self.clock()).microsecond:
            start += timedelta(minutes=1)
        at = start + timedelta(minutes=extra)
        delta = at - instant(n["end_at"])
        t = next(t for t in d["setup"]["tasks"] if t["id"] == n["task_id"])
        prior_block_minutes = int(
            (instant(n["end_at"]) - instant(n["start_at"])).total_seconds() / 60
        )
        t["remaining_minutes"] = (
            max(0, t["remaining_minutes"] - prior_block_minutes) + extra
        )
        if t["remaining_minutes"] > 1440:
            raise StudyError("顺延后任务量超过一天，请调整今天的任务范围")
        t["target_minutes"] = max(0, t["target_minutes"] - prior_block_minutes) + extra
        blocks = []
        for x in pending:
            a, b = instant(x["start_at"]), instant(x["end_at"])
            if x["id"] == n["id"]:
                a, b = start, at
            elif a >= instant(n["end_at"]) and not x.get("locked"):
                a += delta
                b += delta
            blocks.append(
                {
                    "task_id": x["task_id"],
                    "locked": bool(x.get("locked") and x["id"] != n["id"]),
                    "start_at": a.isoformat(),
                    "end_at": b.isoformat(),
                }
            )
        active = self.repo.get(db, d["active_plan_id"])
        rests = []
        for b in active["output"].get("breaks", []):
            a, z = instant(b["start_at"]), instant(b["end_at"])
            if a >= instant(n["end_at"]):
                rests.append(
                    {
                        "start_at": (a + delta).isoformat(),
                        "end_at": (z + delta).isoformat(),
                    }
                )
        output = {
            "blocks": blocks,
            "breaks": rests,
            "explanation": "按用户报告的额外时长顺延；已核验硬约束",
        }
        context = deepcopy(d["setup"])
        context["tasks"] = [x for x in context["tasks"] if x["target_minutes"] > 0]
        if (
            d.get("track")
            and trial_plans.uses_reserved(context, output)
            and not trial_plans.uses_reserved(context, active["output"])
        ):
            raise StudyError("顺延将占用希望留空的时间，请在学习页面核对并调整。")
        errors = validate_plan(context, output)
        if errors:
            raise StudyError(
                "顺延产生冲突，请改报暂停并调整剩余目标：" + "；".join(errors)
            )
        final = self.repo.add(
            db,
            "plan",
            d["owner"],
            day_id=d["id"],
            status="confirmed",
            visible=True,
            output=output,
            source_plan_id=active["id"],
            confirmed_at=self.clock(),
            base_revision=d["revision"],
        )
        self.activate(db, d, final)
        n.update(status="reported", action=None)
        self.repo.save(db, n)

    def enqueue(self, db, d, purpose, context, **extra):
        if self.complete is None:
            raise StudyError("模型 API 尚未配置；未创建模拟成功结果", 503)
        if any(
            j["status"] in ("queued", "running")
            for j in self.repo.list(db, "job", d["owner"])
            if j["day_id"] == d["id"]
        ):
            raise StudyError("当前研究日已有处理中的作业", 409)
        return self.repo.add(
            db,
            "job",
            d["owner"],
            day_id=d["id"],
            purpose=purpose,
            status="queued",
            base_revision=d["revision"] + 1,
            context=context,
            input_hash=digest(context),
            protocol=d["protocol"],
            model=self.model,
            **extra
        )

    def process_one(self):
        with self.repo.transaction() as db:
            pending = [j for j in self.repo.list(db, "job") if j["status"] == "queued"]
            if not pending:
                return False
            j = min(pending, key=lambda x: x["created_at"])
            j["status"] = "running"
            self.repo.save(db, j)
            d = self.repo.get(db, j["day_id"])
            if (
                not is_study_day(d, self.clock())
                or d["revision"] != j["base_revision"]
                or d["status"] in ("closed", "withdrawn")
            ):
                j["status"] = "stale"
                self.repo.save(db, j)
                return True
        try:
            if j["purpose"] == "decision":
                result = self.run_decision(j)
            elif d.get("track"):
                result = trial_plans.run(self, d, j)
            elif j["purpose"] == "pair":
                with ThreadPoolExecutor(max_workers=2) as pool:
                    a = pool.submit(self.generate, j, "B1", None)
                    b = pool.submit(self.generate, j, "B2", j["current_state"])
                    result = {"B1": a.result(), "B2": b.result()}
            else:
                label = "B2" if j.get("current_state") else "B1"
                result = {label: self.generate(j, label, j.get("current_state"))}
            with self.repo.transaction() as db:
                fresh = self.repo.get(db, j["day_id"])
                if (
                    not is_study_day(fresh, self.clock())
                    or fresh["revision"] != j["base_revision"]
                    or fresh["status"] in ("closed", "withdrawn")
                ):
                    j.update(status="stale", result=result)
                else:
                    j["status"] = "succeeded"
                    self.repo.save(db, j)
                    self.apply_job(db, fresh, j, result)
                    j.update(status="succeeded", result=result)
                    fresh["revision"] += 1
                    self.repo.save(db, fresh)
                self.repo.save(db, j)
        except Exception as exc:
            with self.repo.transaction() as db:
                j.update(
                    status="failed",
                    error=(
                        str(exc)
                        if isinstance(exc, StudyError)
                        else "处理失败，请联系研究者查看技术记录"
                    ),
                )
                self.repo.save(db, j)
                if j.get("node_id"):
                    n = self.repo.get(db, j["node_id"])
                    n["action"] = "error"
                    self.repo.save(db, n)
                self.repo.event(
                    db,
                    j["owner"],
                    "job_failed",
                    job_id=j["id"],
                    purpose=j["purpose"],
                    error=j["error"],
                )
        return True

    def call(self, j, label, messages):
        started = time.monotonic()
        with self.repo.transaction() as db:
            attempt = self.repo.add(
                db,
                "attempt",
                j["owner"],
                day_id=j["day_id"],
                job_id=j["id"],
                condition=label,
                messages=messages,
                input_hash=digest(messages),
                model=self.model,
                parameters=model_parameters(self.model),
                status="running",
                prompt_version=j["protocol"]["prompt_version"],
            )
        try:
            response = self.complete(messages)
            if not isinstance(response, dict):
                raise StudyError("模型响应不是 JSON 对象", 502)
            result = response.get("output", response)
            attempt.update(
                status="received",
                output=result,
                usage=response.get("usage"),
                response_id=response.get("response_id"),
                response_text=response.get("response_text"),
            )
            return result, attempt["id"]
        except Exception as exc:
            attempt.update(
                status="failed",
                error=(
                    str(exc)
                    if isinstance(exc, StudyError)
                    else "模型网络或响应解析失败"
                ),
            )
            raise StudyError(attempt["error"], 502)
        finally:
            attempt["elapsed_seconds"] = round(time.monotonic() - started, 3)
            with self.repo.transaction() as db:
                self.repo.save(db, attempt)

    def generate(self, j, label, state):
        messages = (
            trial_plans.messages(j, label, state)
            if j["protocol"].get("track")
            else prompts.planning_messages(j["context"], state)
        )
        errors = []
        for _ in range(j["protocol"]["max_attempts"]):
            output, aid = self.call(j, label, messages)
            errors = validate_plan(j["context"], output)
            with self.repo.transaction() as db:
                a = self.repo.get(db, aid)
                a["validation_errors"] = errors
                self.repo.save(db, a)
            if not errors:
                return output
            messages = messages + [
                {"role": "assistant", "content": encode(output)},
                {
                    "role": "user",
                    "content": "请只修正以下硬约束错误，保留本条件输入。"
                    + encode(errors),
                },
            ]
        raise StudyError("计划未通过硬约束核验：" + "；".join(errors), 422)

    def run_decision(self, j):
        questions = prompts.decision_messages(j["context"])
        if j["protocol"].get("track"):
            questions[0]["content"] = trial_plans.DECISION
        output, _ = self.call(j, "decision", questions)
        if j["protocol"].get("track"):
            gates = (
                "state_uncertainty",
                "actionable_options",
                "changes_plan",
                "not_redundant",
            )
            if any(
                type(output.get(k)) is not bool for k in (*gates, "recommend_ask")
            ) or output["recommend_ask"] != all(output[k] for k in gates):
                raise StudyError("询问判断字段不完整", 502)
            text(output.get("reason"), "询问依据")
            return output
        keys = ("state_uncertainty", "actionable_options", "recommend_ask")
        if any(type(output.get(k)) is not bool for k in keys) or output[
            "recommend_ask"
        ] != (output["state_uncertainty"] and output["actionable_options"]):
            raise StudyError("询问决策结构无效", 502)
        text(output.get("reason"), "询问理由")
        return output

    def apply_job(self, db, d, j, result):
        repo = self.repo
        if j["purpose"] == "decision":
            n = repo.get(db, j["node_id"])
            previous = [
                x
                for x in repo.list(db, "decision", d["owner"])
                if x["day_id"] == d["id"] and x["final_ask"]
            ]
            states = [
                x
                for x in repo.list(db, "state", d["owner"])
                if x["day_id"] == d["id"] and x["source"] == "voluntary"
            ]
            reasons = []
            policy = d["protocol"]
            at = instant(j["created_at"])
            if len(previous) >= policy["max_inquiries_per_day"]:
                reasons.append("daily_cap")
            if (
                previous
                and (
                    at - max(instant(x["created_at"]) for x in previous)
                ).total_seconds()
                < policy["min_inquiry_minutes"] * 60
            ):
                reasons.append("minimum_interval")
            if (
                states
                and (
                    at - max(instant(x["answered_at"]) for x in states)
                ).total_seconds()
                < policy["recent_voluntary_minutes"] * 60
            ):
                reasons.append("recent_voluntary")
            if d.get("track"):
                # The formal protocol uses the four checks instead of pilot frequency settings.
                reasons = (
                    ["same_event"]
                    if any(x["node_id"] == j["node_id"] for x in previous)
                    else []
                )
            final = result["recommend_ask"] and not reasons
            decision = repo.add(
                db,
                "decision",
                d["owner"],
                day_id=d["id"],
                node_id=n["id"],
                shadow=d["mode"] == "dense",
                input_snapshot=j["context"],
                input_hash=j["input_hash"],
                model_result=result,
                final_ask=final,
                hard_gate_reason=reasons,
            )
            n.update(decision_id=decision["id"], planning_context=j["planning_context"])
            ask = (
                final
                if d["mode"] in ("selective", "B2", "supplement")
                else not (reasons and policy["dense_obeys_gates"])
            )
            if ask:
                n["action"] = "state"
                if d.get("track"):
                    trial_plans.notify(self, db, d, "state", n["id"])
            else:
                n["action"] = "generation_pending"
                self.enqueue(
                    db, d, "suggestion", j["planning_context"], node_id=n["id"]
                )
            repo.save(db, n)
            return
        if d.get("track"):
            return trial_plans.apply(self, db, d, j, result)
        plans = {}
        for label, output in result.items():
            plans[label] = repo.add(
                db,
                "plan",
                d["owner"],
                day_id=d["id"],
                job_id=j["id"],
                condition=label,
                output=output,
                status="candidate",
                visible=False,
                base_revision=d["revision"] + 1,
                context=j["context"],
            )
        stale = any(
            instant(b["start_at"]) <= instant(self.clock())
            for out in result.values()
            for b in out["blocks"]
        )
        if stale:
            raise StudyError("生成结束时计划已经过期；保留原结果，请重新请求建议", 409)
        if j["purpose"] == "pair":
            diff = difference(
                result["B1"],
                result["B2"],
                d["protocol"]["difference_minutes"],
                d["timezone"],
            )
            if diff["material"]:
                labels = ["B1", "B2"]
                if secrets.randbelow(2):
                    labels.reverse()
                c = repo.add(
                    db,
                    "comparison",
                    d["owner"],
                    day_id=d["id"],
                    node_id=j["node_id"],
                    job_id=j["id"],
                    mapping={"X": plans[labels[0]]["id"], "Y": plans[labels[1]]["id"]},
                    difference=diff,
                    ratings={},
                    base_revision=d["revision"] + 1,
                    condition_plans={k: v["id"] for k, v in plans.items()},
                )
                for plan in plans.values():
                    plan["comparison_id"] = c["id"]
                    repo.save(db, plan)
            else:
                plan = plans[d["protocol"]["single_candidate"]]
                plan["visible"] = True
                repo.save(db, plan)
                repo.event(
                    db,
                    d["owner"],
                    "pair_no_material_difference",
                    day_id=d["id"],
                    job_id=j["id"],
                    difference=diff,
                )
        else:
            plan = next(iter(plans.values()))
            plan["visible"] = True
            repo.save(db, plan)
        if j.get("node_id"):
            n = repo.get(db, j["node_id"])
            n["action"] = "results"
            repo.save(db, n)
        repo.event(
            db,
            d["owner"],
            "plans_generated",
            day_id=d["id"],
            job_id=j["id"],
            plans=[p["id"] for p in plans.values()],
        )
