"""Fifth protocol. Assignment belongs to a study account, never to a browser request."""

from copy import deepcopy
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
import secrets
from .contracts import (
    DEFAULT_PROTOCOL,
    StudyError,
    text,
    integer,
    instant,
    precheck,
    windows,
    uid,
)

SEQUENCES = (("B1", "B2", "B2", "B1"), ("B2", "B1", "B1", "B2"))
METHODS = ("AI-native", "Task-only", "Task + difficulty", "HumanOS")
WILLIAMS = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))
TRACKS = ("main", "supplement")
VERSION = "study2-real-days-v5"


def assign(service, db, actor, body):
    if actor not in service.researchers:
        raise StudyError("需要研究者权限", 403)
    owner = text(body.get("user_id"), "实验账号 ID", 128)
    track = body.get("track")
    if service.resolve_user:
        owner = service.resolve_user(owner)
        if not owner:
            raise StudyError("找不到该账号，请核对用户 ID 或邮箱")
    if track not in TRACKS or owner in service.researchers or not owner:
        raise StudyError("请选择参与者账号和实验类型")
    repo = service.repo
    if repo.maybe(db, "enrollment_" + owner) or repo.maybe(db, "allocation_" + owner):
        raise StudyError("该账号已分配或已经参加研究，请核对账号", 409)
    index = None
    if track == "supplement":
        assigned = [
            r["order_index"] for r in repo.list(db, "allocation") if r["track"] == track
        ]
        counts = [assigned.count(i) for i in range(4)]
        index = secrets.choice([i for i, n in enumerate(counts) if n == min(counts)])
    rec = dict(
        id="allocation_" + owner,
        kind="allocation",
        owner=owner,
        track=track,
        order_index=index,
        version=VERSION,
        created_at=service.clock(),
        participant_code=uid("P")[-10:].upper(),
    )
    repo.save(db, rec)
    repo.event(db, owner, "allocated", track=track, version=VERSION)
    return {
        "assigned": True,
        "participant_code": rec["participant_code"],
        "track": track,
    }


def specification(allocation):
    p = deepcopy(DEFAULT_PROTOCOL)
    p.update(
        status="formal",
        version=VERSION,
        track=allocation["track"],
        day_modes=["pending"] * 4 if allocation["track"] == "main" else ["supplement"],
        prompt_version="real-task-v5",
        questionnaire_version="daily-v5",
        notes="研究二真实学习日",
        state_labels={
            "energy": ["明显更低", "明显更高"],
            "focus": ["明显更低", "明显更高"],
            "stress": ["明显更放松", "明显更紧张"],
        },
    )
    return p


def schedule(service, db, e, p):
    service.revision(e, p)
    if not e.get("track") or not e.get("profile_id") or e.get("dates"):
        raise StudyError("请先确认工作方式，日期只能确认一次", 409)
    dates = p.get("dates")
    if not isinstance(dates, list) or len(dates) != len(e["protocol"]["day_modes"]):
        raise StudyError("请填写全部约定的学习日")
    today = instant(service.clock()).astimezone(ZoneInfo(e["timezone"])).date()
    try:
        if any(
            date.fromisoformat(v) < today or date.fromisoformat(v).isoformat() != v
            for v in dates
        ) or dates != sorted(set(dates)):
            raise ValueError
    except (ValueError, TypeError):
        raise StudyError("请按先后填写今天或以后的不同日期")
    notes = p.get("outlines", [""] * len(dates))
    if not isinstance(notes, list) or len(notes) != len(dates):
        raise StudyError("请核对每日任务概况")
    e.update(
        dates=dates,
        outlines=[text(n, "任务概况", 300, True) for n in notes],
        revision=e["revision"] + 1,
    )
    if e["track"] == "main":
        # The mutation already holds BEGIN IMMEDIATE. Count all allocated sequences, even withdrawals.
        first = [
            x["protocol"]["day_modes"][0]
            for x in service.repo.list(db, "enrollment")
            if x.get("track") == "main" and x.get("dates")
        ]
        diff = first.count("B1") - first.count("B2")
        ix = secrets.randbelow(2) if not diff else int(diff > 0)
        e["protocol"]["day_modes"] = list(SEQUENCES[ix])
    service.repo.save(db, e)
    service.repo.event(db, e["owner"], "dates_confirmed", dates=dates)
    return e


def check_morning(value, *, evening_test=False):
    active = [t for t in value["tasks"] if t["target_minutes"] > 0]
    total = sum(t["target_minutes"] for t in active)
    if len(active) < 3 or total < 180:
        raise StudyError(
            "请核对今天实际要做的任务，至少 3 项，今天的目标合计至少 180 分钟。"
        )
    zone = ZoneInfo(value["timezone"])
    noon = datetime.combine(date.fromisoformat(value["date"]), time(12), tzinfo=zone)
    end = noon.replace(hour=18)
    free = windows(value)
    if evening_test:
        # Only waive the two daytime windows. Capacity still excludes elapsed
        # time, the planning lead, fixed events and time past each deadline.
        errors = precheck(value)["errors"]
        if errors:
            raise StudyError("。".join(errors))
    elif not any(a < noon for a, b in free) or not any(
        a < end and b > noon for a, b in free
    ):
        raise StudyError("扣除固定事项后，上午和下午都需要有可用学习时间。")
    return {
        **({"evening_test": True} if evening_test else {}),
        "task_count": len(active),
        "target_minutes": total,
        "free_minutes": sum(int((b - a).total_seconds() / 60) for a, b in free),
    }


def validate_review(d, answers):
    if not d.get("active_plan_id"):
        raise StudyError("请先完成今天的计划确认")
    if d["track"] == "main":
        for key in ("fit", "feasibility", "burden", "help", "u1", "u2"):
            if key == "help" and answers.get(key) in ("no_adjustment", "unknown"):
                continue
            integer(answers.get(key), 1, 7 if key.startswith("u") else 5, "晚间评价")
        if d["mode"] == "B2":
            if answers.get("missed") not in (None, "", "yes", "no", "unsure"):
                raise StudyError("请核对未询问的时刻")
        elif "missed" in answers:
            raise StudyError("请核对问卷项目")
    else:
        text(answers.get("reflection", ""), "选择回顾", 1000, True)
    if set(answers.get("task_marks", {})) != {t["id"] for t in d["setup"]["tasks"]}:
        raise StudyError("请核对每项任务的完成情况")


def pick_plan(service, db, d, p):
    repo = service.repo
    c = service.owned(db, d["owner"], p.get("comparison_id"), "comparison")
    if (
        d["track"] != "supplement"
        or c["day_id"] != d["id"]
        or c.get("submitted_at")
        or c.get("excluded_reason")
        or c["base_revision"] != d["revision"]
    ):
        raise StudyError("建议已提交或过期，请刷新核对", 409)
    initial = c["phase"] == "initial"
    ratings = p.get("ratings", {})
    if not isinstance(ratings, dict) or set(ratings) - set(c["mapping"]):
        raise StudyError("请检查评分对象")
    if not initial and ratings:
        raise StudyError("请核对评价项目")
    if any(
        not isinstance(v, dict) or set(v) - {"fit", "feasibility"}
        for v in ratings.values()
    ):
        raise StudyError("请核对评价项目")
    if initial:
        for label in c["mapping"]:
            for key in ("fit", "feasibility"):
                if p.get("draft") is not True or key in ratings.get(label, {}):
                    integer(ratings.get(label, {}).get(key), 1, 5, "方案评分")
    c["ratings"] = ratings
    if p.get("draft") is True:
        repo.save(db, c)
        return False
    choice = p.get("choice")
    if choice not in c["mapping"] and choice not in (
        ("none",) if initial else ("keep", "skip")
    ):
        raise StudyError("请选择一项")
    label = p.get("start_from") if choice == "none" else choice
    if initial and label not in c["mapping"]:
        raise StudyError("请选择一份作为编辑起点")
    pid = c["mapping"].get(label)
    c.update(
        choice=choice,
        reason=text(p.get("reason", ""), "选择理由", 1000, not initial),
        selected_plan_id=pid,
        selected_sources=c["sources"].get(choice, []),
        submitted_at=service.clock(),
        channel=p.get("_channel", "web"),
    )
    if pid:
        plan = repo.get(db, pid)
        plan.update(
            visible=True, base_revision=d["revision"] + 1, comparison_id=c["id"]
        )
        repo.save(db, plan)
    else:
        d.pop("proposed_setup", None)
    repo.save(db, c)
    return True
