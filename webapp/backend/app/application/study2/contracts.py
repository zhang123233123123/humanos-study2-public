"""Study 2 wire rules. Draft research settings must be explicitly activated for a pilot."""

from copy import deepcopy
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import hashlib
import json
import uuid


class StudyError(ValueError):
    def __init__(self, message, status=422, code="invalid_input"):
        super().__init__(message)
        self.status, self.code = status, code


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def model_parameters(model):
    params = {"temperature": 0.2, "response_format": {"type": "json_object"}}
    # The gateway counts reasoning and the JSON response against the same limit.
    # Its 4096-token default can truncate an entire plan before the first block.
    if model == "deepseek-v4-flash":
        params["max_tokens"] = 16384
    return params


def uid(prefix):
    return prefix + "_" + uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat()


def instant(value, minute=False):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None or (minute and (dt.second or dt.microsecond)):
            raise ValueError()
        return dt
    except (ValueError, TypeError):
        raise StudyError("时间需要带时区偏移；计划时间需精确到整分钟")


def is_study_day(day, timestamp):
    return (
        instant(timestamp).astimezone(ZoneInfo(day["timezone"])).date().isoformat()
        == day["date"]
    )


def integer(value, lo, hi, label):
    if type(value) is not int or not lo <= value <= hi:
        raise StudyError(f"{label}需要 {lo}–{hi} 的整数")
    return value


def text(value, label, maximum=2000, optional=False):
    if (
        not isinstance(value, str)
        or len(value) > maximum
        or (not optional and not value.strip())
    ):
        raise StudyError(f"{label}不能为空且最多 {maximum} 字")
    return value.strip()


DEFAULT_PROTOCOL = {
    "version": "study2-pilot-draft-v1",
    "status": "draft",
    "day_modes": ["dense", "selective", "selective"],
    "state_scale": 5,
    "state_labels": {
        "energy": ["精力很低", "精力很高"],
        "focus": ["很难专注", "非常专注"],
        "stress": ["压力很低", "压力很高"],
    },
    "min_inquiry_minutes": 30,
    "max_inquiries_per_day": 8,
    "recent_voluntary_minutes": 15,
    "dense_obeys_gates": False,
    "difference_minutes": 10,
    "period_boundaries": [12, 18],
    "late_report_minutes": 10,
    "reminder_expiry_minutes": 60,
    "max_attempts": 3,
    "generation_lead_minutes": 5,
    "single_candidate": "B2",
    "allow_state_rest_override": True,
    "minimum_chunk_minutes": 1,
    "shadow_visibility": "asked_or_voluntary",
    "overload": "reject",
    "profile_changes": "future_only",
    "prompt_version": "study2-planning-v1",
    "questionnaire_version": "study2-zh-pilot-v1",
    "notes": "试用草案；尚非正式实验参数。进度填整项剩余分钟；只排当天目标；允许用户确认前修改。",
}


def protocol(raw):
    p = deepcopy(DEFAULT_PROTOCOL)
    if not isinstance(raw, dict) or set(raw) - set(p):
        raise StudyError("协议包含未知字段")
    p.update(raw)
    if p["status"] not in ("draft", "pilot"):
        raise StudyError("此版本只开放试用，正式采集须另行确认协议与联调验收")
    if (
        not isinstance(p["day_modes"], list)
        or not 1 <= len(p["day_modes"]) <= 7
        or any(x not in ("dense", "selective") for x in p["day_modes"])
    ):
        raise StudyError("研究日模式无效")
    integer(p["state_scale"], 3, 7, "状态量表")
    for k in ("min_inquiry_minutes", "recent_voluntary_minutes", "late_report_minutes"):
        integer(p[k], 0, 1440, k)
    for k in ("difference_minutes", "reminder_expiry_minutes", "minimum_chunk_minutes"):
        integer(p[k], 1, 1440, k)
    integer(p["max_inquiries_per_day"], 1, 100, "询问上限")
    integer(p["max_attempts"], 1, 3, "生成预算")
    integer(p["generation_lead_minutes"], 1, 30, "生成预留时间")
    if p["single_candidate"] not in ("B1", "B2") or p["period_boundaries"] != [12, 18]:
        raise StudyError("单建议来源须为 B1/B2；当前差异时段固定为 12 点、18 点分界")
    if any(
        type(p[k]) is not bool
        for k in ("dense_obeys_gates", "allow_state_rest_override")
    ):
        raise StudyError("协议开关须为布尔值")
    if (
        p["shadow_visibility"] != "asked_or_voluntary"
        or p["overload"] != "reject"
        or p["profile_changes"] != "future_only"
    ):
        raise StudyError("尚不支持此信息权限或超载规则")
    for k in ("version", "notes", "prompt_version", "questionnaire_version"):
        text(p[k], k)
    if p["state_labels"] != DEFAULT_PROTOCOL["state_labels"]:
        raise StudyError("量表端点修改需同步问卷实现，当前仅支持草案端点")
    return p


def setup(raw, date, timezone_name, minimum_chunk=1):
    if not isinstance(raw, dict):
        raise StudyError("当天设置格式错误")
    zone = ZoneInfo(timezone_name)

    def intervals(key):
        values = raw.get(key, [])
        if not isinstance(values, list) or len(values) > 50:
            raise StudyError("时间窗口最多 50 个")
        out = []
        for x in values:
            a, b = instant(x.get("start_at"), True), instant(x.get("end_at"), True)
            if (
                a >= b
                or a.astimezone(zone).date().isoformat() != date
                or b.astimezone(zone).date().isoformat() != date
            ):
                raise StudyError("时间窗口必须在当天且结束晚于开始")
            out.append(
                {
                    "start_at": a.isoformat(),
                    "end_at": b.isoformat(),
                    "title": text(x.get("title", ""), "事项说明", optional=True),
                }
            )
        return out

    tasks = raw.get("tasks")
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 30:
        raise StudyError("请填写 1–30 项任务")
    result = {
        "date": date,
        "timezone": timezone_name,
        "availability": intervals("availability"),
        "fixed_events": intervals("fixed_events"),
        **(
            {"preferred_free": intervals("preferred_free")}
            if "preferred_free" in raw
            else {}
        ),
        "tasks": [],
    }
    for t in tasks:
        tid = text(t.get("id"), "任务 ID", 100)
        total = integer(t.get("remaining_minutes"), 0, 1440, "整项剩余时长")
        target = integer(t.get("target_minutes"), 0, min(1440, total), "当天目标分钟")
        deadline = instant(t["deadline_at"], True) if t.get("deadline_at") else None
        if deadline and deadline.astimezone(zone).date().isoformat() != date:
            raise StudyError("请填写研究日当天的完成时间，较长任务请只填今天要做的部分")
        deps = t.get("depends_on", [])
        if (
            not isinstance(deps, list)
            or any(not isinstance(d, str) for d in deps)
            or len(deps) != len(set(deps))
        ):
            raise StudyError("前置任务格式错误")
        result["tasks"].append(
            {
                "id": tid,
                "title": text(t.get("title"), "任务名称", 200),
                "remaining_minutes": total,
                "target_minutes": target,
                "deadline_at": deadline.isoformat() if deadline else "",
                "priority": integer(t.get("priority"), 1, 3, "优先级"),
                "effort": integer(t.get("effort"), 1, 5, "主观脑力投入"),
                "depends_on": deps,
                "minimum_chunk_minutes": minimum_chunk,
            }
        )
    ids = {t["id"] for t in result["tasks"]}
    if len(ids) != len(tasks):
        raise StudyError("任务 ID 重复")
    graph = {t["id"]: t["depends_on"] for t in result["tasks"]}
    visited = set()

    def visit(k, stack):
        if k not in ids or k in stack:
            raise StudyError("前置任务不存在或形成循环")
        if k in visited:
            return
        for d in graph[k]:
            visit(d, stack | {k})
        visited.add(k)

    for k in ids:
        visit(k, set())
    if not result["availability"]:
        raise StudyError("至少填写一个可用时间段")
    for t in result["tasks"]:
        for predecessor in t["depends_on"]:
            p = next(x for x in result["tasks"] if x["id"] == predecessor)
            if p["target_minutes"] < p["remaining_minutes"]:
                raise StudyError("前置任务当天不能完成，不能在当天安排其依赖任务")
    return result


def windows(context):
    spans = sorted(
        (instant(x["start_at"]), instant(x["end_at"])) for x in context["availability"]
    )
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    for x in context["fixed_events"]:
        c, d = instant(x["start_at"]), instant(x["end_at"])
        merged = [
            (lo, hi)
            for a, b in merged
            for lo, hi in ((a, min(b, c)), (max(a, d), b))
            if lo < hi
        ]
    lower = instant(context["not_before"]) if context.get("not_before") else None
    return [
        (max(a, lower) if lower else a, b) for a, b in merged if not lower or b > lower
    ]


def precheck(context):
    free = windows(context)
    capacity = sum(int((b - a).total_seconds() / 60) for a, b in free)
    required = sum(t["target_minutes"] for t in context["tasks"])
    errors = []
    for limit in sorted(
        {instant(t["deadline_at"]) for t in context["tasks"] if t.get("deadline_at")}
    ):
        due = sum(
            t["target_minutes"]
            for t in context["tasks"]
            if t.get("deadline_at") and instant(t["deadline_at"]) <= limit
        )
        available = sum(
            max(0, int((min(b, limit) - a).total_seconds() / 60)) for a, b in free
        )
        if due > available:
            errors.append(
                f"截至 {limit.isoformat()} 需 {due} 分钟，可用仅 {available} 分钟"
            )
    if required > capacity:
        errors.append(
            f"当天目标 {required} 分钟，净可用 {capacity} 分钟；请调整当天目标或时间"
        )
    return {
        "capacity_minutes": capacity,
        "required_minutes": required,
        "errors": errors,
    }


def validate_plan(context, candidate):
    """Same hard validator for model output and user edits. Never repairs timestamps."""
    if (
        not isinstance(candidate, dict)
        or not isinstance(candidate.get("blocks"), list)
        or not isinstance(candidate.get("breaks", []), list)
    ):
        return ["计划须包含 blocks 和 breaks 数组"]
    errors, parsed, totals = [], [], {}
    free = windows(context)
    tasks = {t["id"]: t for t in context["tasks"]}
    if candidate.get("unallocated"):
        errors.append("存在未安排目标量，请调整当天目标后重新生成")
    try:
        if len(candidate["blocks"]) + len(candidate.get("breaks", [])) > 200:
            raise StudyError("计划时间块过多")
        for kind in ("blocks", "breaks"):
            for x in candidate.get(kind, []):
                a, b = instant(x.get("start_at"), True), instant(x.get("end_at"), True)
                if not all(
                    is_study_day(context, x[key]) for key in ("start_at", "end_at")
                ):
                    errors.append("任务和休息的开始与结束必须在同一研究日内")
                if a >= b or not any(lo <= a < b <= hi for lo, hi in free):
                    errors.append("时间块超出可用时间、落在过去或与固定事项重叠")
                tid = x.get("task_id") if kind == "blocks" else None
                if kind == "blocks":
                    if tid not in tasks:
                        raise StudyError("包含未知或已完成的任务")
                    t = tasks[tid]
                    mins = int((b - a).total_seconds() / 60)
                    totals[tid] = totals.get(tid, 0) + mins
                    if t.get("deadline_at") and b > instant(t["deadline_at"]):
                        errors.append(t["title"] + "超过截止时间")
                    if mins < min(t["target_minutes"], t["minimum_chunk_minutes"]):
                        errors.append(t["title"] + "工作块过短")
                parsed.append((a, b, tid))
        for locked in context.get("locked_blocks", []):
            if (
                instant(locked["start_at"]),
                instant(locked["end_at"]),
                locked["task_id"],
            ) not in parsed:
                errors.append("请保留锁定的任务段，或先在调整计划中解锁")
        parsed.sort(key=lambda x: x[0])
        if any(a[1] > b[0] for a, b in zip(parsed, parsed[1:])):
            errors.append("工作或休息时间块相互重叠")
        for tid, t in tasks.items():
            if totals.get(tid, 0) != t["target_minutes"]:
                errors.append(
                    f"{t['title']} 应排 {t['target_minutes']} 分钟，实际 {totals.get(tid,0)} 分钟"
                )
            starts = [a for a, b, k in parsed if k == tid]
            for dep in t["depends_on"]:
                ends = [b for a, b, k in parsed if k == dep]
                if dep in tasks and starts and (not ends or max(ends) > min(starts)):
                    errors.append(t["title"] + "没有满足前置顺序")
    except (StudyError, TypeError, AttributeError) as exc:
        errors.append(str(exc))
    return list(dict.fromkeys(errors))


def difference(left, right, threshold, timezone_name):
    zone = ZoneInfo(timezone_name)

    def normalise(items, task=True):
        out = []
        for x in sorted(items, key=lambda z: instant(z["start_at"])):
            a, b, k = (
                instant(x["start_at"]),
                instant(x["end_at"]),
                x.get("task_id") if task else "rest",
            )
            if out and out[-1][2] == k and out[-1][1] == a:
                out[-1] = (out[-1][0], b, k)
            else:
                out.append((a, b, k))
        return out

    reasons = []

    def period(a):
        h = a.astimezone(zone).hour
        return 0 if h < 12 else 1 if h < 18 else 2

    for kind in ("blocks", "breaks"):
        a, b = normalise(left.get(kind, []), kind == "blocks"), normalise(
            right.get(kind, []), kind == "blocks"
        )
        if kind == "blocks" and [x[2] for x in a] != [x[2] for x in b]:
            reasons.append("任务顺序不同")
        for k in {x[2] for x in a + b}:
            aa, bb = [x for x in a if x[2] == k], [x for x in b if x[2] == k]
            if len(aa) != len(bb):
                reasons.append("任务分段或休息结构不同")
                continue
            for x, y in zip(aa, bb):
                if (
                    abs((x[0] - y[0]).total_seconds()) >= threshold * 60
                    or abs(((x[1] - x[0]) - (y[1] - y[0])).total_seconds())
                    >= threshold * 60
                ):
                    reasons.append("开始时间或时长达到差异阈值")
                if period(x[0]) != period(y[0]):
                    reasons.append("跨上午/下午/晚上")
    return {
        "material": bool(reasons),
        "reasons": list(dict.fromkeys(reasons)),
        "algorithm": "task-segments-v1",
    }
