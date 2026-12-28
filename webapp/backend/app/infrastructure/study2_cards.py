"""Private Feishu progress cards. Card clicks use the same transactional progress rules as web."""

from datetime import datetime
from zoneinfo import ZoneInfo
import hmac
import json
import re
import time

from ..application.study2.trial_plans import uses_reserved
from ..application.study2.contracts import StudyError, digest, instant, is_study_day


LABELS = {
    "completed": "已完成这段任务",
    "still_working": "还在做",
    "paused": "暂停 / 尚未开始 / 今天不做了",
}


def plain(content):
    return {"tag": "plain_text", "content": content}


def card(elements, title="任务进度"):
    return {
        "schema": "2.0",
        "config": {"update_multi": True, "enable_forward": False},
        "header": {"title": plain("HumanOS · " + title), "template": "indigo"},
        "body": {"elements": elements},
    }


def line(content):
    return {"tag": "div", "text": plain(content)}


def button(label, action, **values):
    return {
        "tag": "button",
        "text": plain(label),
        "type": "primary",
        "width": "fill",
        "behaviors": [{"type": "callback", "value": {"action": action, **values}}],
    }


def field(name, label, required=False):
    return {
        "tag": "input",
        "name": name,
        "required": required,
        "placeholder": plain(label),
    }


def form(fields, label, action, **values):
    submit = dict(
        button(label, action, **values),
        name="submit_feedback",
        form_action_type="submit",
    )
    return {"tag": "form", "name": "feedback", "elements": [*fields, submit]}


def response(message, updated=None, level="success"):
    result = {"toast": {"type": level, "content": message}}
    if updated:
        result["card"] = {"type": "raw", "data": updated}
    return result


def marker(env):
    return "card-ready:" + digest(
        [env["HUMANOS_FEISHU_APP_ID"], env["HUMANOS_FEISHU_TENANT_KEY"]]
    )


def ready(db, env):
    return bool(
        db.execute(
            "SELECT 1 FROM study2_feishu_events WHERE id=?", (marker(env),)
        ).fetchone()
    )


def proof(env, open_id, expiry):
    return hmac.digest(
        env["HUMANOS_FEISHU_APP_SECRET"].encode(),
        f"card-check:{open_id}:{expiry}".encode(),
        "sha256",
    ).hex()


def probe(env, open_id):
    expiry = int(time.time()) + 86400
    return card(
        [
            line("请填入数字 1 并提交，验证飞书内填写功能。不会记录任务进度。"),
            form(
                [field("check", "请输入 1", True)],
                "验证提交",
                "check",
                expiry=expiry,
                proof=proof(env, open_id, expiry),
            ),
        ],
        "反馈卡验证",
    )


def labels(formal):
    return (
        dict(LABELS, paused="暂停 / 尚未开始", stop_today="今天不再做这项")
        if formal
        else LABELS
    )


def choices(rid, period, formal=False):
    return card(
        [
            line(period + " 这段任务现在怎么样了？请选择后继续填写。"),
            *[
                button(label, "choose", rid=rid, branch=k)
                for k, label in labels(formal).items()
            ],
        ]
    )


def details(rid, branch, day, node):
    if branch == "still_working":
        fields = [
            line("还需要多少分钟？"),
            field("extra_minutes", "1 至 240 分钟", True),
        ]
    else:
        fields = [
            line("这整项任务还剩多少分钟？整项全部完成才填 0。"),
            field("remaining_minutes", "0 至 1440 分钟", True),
            line("今天实际停止时间（迟报完成时必填）"),
            field("stopped_at", "例如 09:55"),
        ]
        if branch in ("paused", "stop_today") and day.get("mode") != "B1":
            fields.append(field("reason", "停下的原因（可选）"))
        if branch == "paused":
            fields.extend(
                [
                    field("today_remaining_minutes", "今天后续目标分钟（可选）"),
                    line("今天临时不可用的时段（可选，起止时间请一起填）"),
                    field("from", "开始，例如 14:00"),
                    field("to", "结束，例如 15:00"),
                ]
            )
    return card(
        [
            line(period(day, node) + " · " + labels(day.get("track"))[branch]),
            form(
                fields,
                "提交反馈",
                "submit",
                rid=rid,
                branch=branch,
                revision=day["revision"],
            ),
            button("重新选择", "back", rid=rid),
        ]
    )


def period(day, node):
    zone = ZoneInfo(day["timezone"])
    return "–".join(
        instant(node[k]).astimezone(zone).strftime("%H:%M")
        for k in ("start_at", "end_at")
    )


def payload(day, node, value, fields):
    def read(k):
        v = fields.get(k, "")
        if not isinstance(v, str):
            raise StudyError("请检查填写内容")
        return v.strip()

    def minutes(k):
        v = read(k)
        if not re.fullmatch("[0-9]{1,4}", v):
            raise StudyError("请用非负整数填写分钟数")
        return int(v)

    def clock(k):
        v = read(k).replace("：", ":")
        if not re.fullmatch(r"([01]?[0-9]|2[0-3]):[0-5][0-9]", v):
            raise StudyError("请按 09:30 格式填写今天的时间")
        return (
            datetime.fromisoformat(day["date"] + "T" + v.zfill(5))
            .replace(tzinfo=ZoneInfo(day["timezone"]))
            .isoformat()
        )

    branch = value["branch"]
    p = dict(node_id=node["id"], expected_revision=value.get("revision"), status=branch)
    if branch == "still_working":
        return dict(p, extra_minutes=minutes("extra_minutes"))
    p["remaining_minutes"] = minutes("remaining_minutes")
    if read("stopped_at"):
        p["stopped_at"] = clock("stopped_at")
    if branch in ("paused", "stop_today") and day.get("mode") != "B1":
        p["reason"] = read("reason")
    if branch == "paused":
        if read("today_remaining_minutes"):
            p["today_remaining_minutes"] = minutes("today_remaining_minutes")
        if read("from") or read("to"):
            p["new_unavailability"] = [
                dict(
                    start_at=clock("from"),
                    end_at=clock("to"),
                    title="用户报告的新增不可用时间",
                )
            ]
    return p


def callback(service, db, event, env):
    operator = event["operator"]
    oid = operator["open_id"]
    binding = db.execute(
        "SELECT owner,body FROM study2_bindings WHERE open_id=? AND app_id=? AND tenant_key=?",
        (oid, env["HUMANOS_FEISHU_APP_ID"], env["HUMANOS_FEISHU_TENANT_KEY"]),
    ).fetchone()
    if not binding or json.loads(binding["body"]).get("status") != "confirmed":
        raise StudyError("请使用已绑定的飞书账号")
    owner = binding["owner"]
    service.enrollment(db, owner)
    action = event["action"]
    value = action["value"]
    fields = action.get("form_value", {})
    op = value["action"]
    if op == "check":
        expiry = value["expiry"]
        if (
            type(expiry) is not int
            or expiry < time.time()
            or not hmac.compare_digest(value["proof"], proof(env, oid, expiry))
        ):
            raise StudyError("验证卡已失效")
        if fields.get("check", "").strip() != "1":
            raise StudyError("请输入数字 1")
        db.execute(
            "INSERT OR IGNORE INTO study2_feishu_events VALUES(?,?)",
            (marker(env), service.clock()),
        )
        return response(
            "验证成功", card([line("已收到验证，没有记录任务进度。")], "验证成功")
        )
    r = service.owned(db, owner, value["rid"], "reminder")
    if (
        r["status"] != "platform_accepted"
        or not r.get("message_id")
        or r["message_id"] != event["context"]["open_message_id"]
    ):
        raise StudyError("这张卡片无法使用")
    day = service.owned(db, owner, r["day_id"], "day")
    if r["purpose"] != "progress":
        return followup_reply(service, db, day, r, op, value, fields)
    node = service.owned(db, owner, r["node_id"], "node")
    if (
        not is_study_day(day, service.clock())
        or day["status"] != "active"
        or node["day_id"] != day["id"]
        or node["status"] != "pending"
        or node["plan_id"] != day["active_plan_id"]
    ):
        raise StudyError("该任务段已更新或已过期，不能重复提交")
    if op == "back":
        return {
            "card": {
                "type": "raw",
                "data": choices(r["id"], period(day, node), day.get("track")),
            }
        }
    branch = value["branch"]
    if branch not in labels(day.get("track")):
        raise StudyError("请选择进度")
    if op == "choose":
        return {"card": {"type": "raw", "data": details(r["id"], branch, day, node)}}
    if op != "submit":
        raise StudyError("操作无效")
    if value.get("revision") != day["revision"]:
        return response(
            "计划有更新，请重新选择",
            choices(r["id"], period(day, node), day.get("track")),
            "warning",
        )
    service._mutate(
        db,
        owner,
        ["days", day["id"], "progress"],
        dict(payload(day, node, value, fields), _channel="feishu"),
    )
    return response(
        "进度已保存",
        card(
            [
                line(
                    period(day, node)
                    + " · "
                    + labels(day.get("track"))[branch]
                    + "。进度已保存。"
                )
            ],
            "已提交",
        ),
    )


def followup(service, db, day, r):
    rid = r["id"]
    if r["purpose"] == "evening":
        return card(
            [line("请在今天结束前回到学习页面，核对各项任务并填写今日回顾。")],
            "今日回顾",
        )
    if r["purpose"] == "state":
        return card(
            [
                line("和你平时相比，现在感觉怎样？请分别填 1 至 5，3 表示和平时一样。"),
                form(
                    [
                        field(k, title, True)
                        for k, title in (
                            ("energy", "精力 · 1 很低，5 很高"),
                            ("focus", "专注 · 1 很低，5 很高"),
                            ("stress", "紧张 · 1 很放松，5 很紧张"),
                        )
                    ],
                    "提交",
                    "answer",
                    rid=rid,
                ),
                button("跳过这次", "skip", rid=rid),
            ],
            "此刻的感受",
        )
    setup = day.get("proposed_setup") or day["setup"]
    tasks = {t["id"]: i + 1 for i, t in enumerate(setup["tasks"])}

    def show(pid):
        plan = service.repo.get(db, pid)["output"]
        intervals = sorted(
            plan["blocks"] + plan.get("breaks", []),
            key=lambda b: instant(b["start_at"]),
        )
        warning = (
            "本安排将占用希望留空的时间，点击确认即同意使用该时段。\n"
            if uses_reserved(setup, plan)
            else ""
        )
        return warning + "\n".join(
            period(day, b)
            + "  "
            + ("任务 " + str(tasks[b["task_id"]]) if b.get("task_id") else "休息")
            for b in intervals
        )

    intro = line(
        "按今日任务列表编号显示。确认后将更新剩余安排。如需编辑，请回到学习页面。"
    )
    if r["purpose"] == "suggestion":
        return card(
            [
                intro,
                line(show(r["entity_id"])),
                button("确认采用", "accept", rid=rid),
                button("维持原安排", "keep", rid=rid),
            ],
            "接下来的安排",
        )
    c = service.repo.get(db, r["entity_id"])
    items = [intro]
    for label, pid in c["mapping"].items():
        items.extend(
            [
                line("安排 " + label + "\n" + show(pid)),
                button("确认采用 " + label, "select", rid=rid, choice=label),
            ]
        )
    items.extend(
        [button("维持原安排", "keep", rid=rid), button("跳过这次", "skip", rid=rid)]
    )
    return card(items, "接下来的安排")


def followup_reply(service, db, day, r, op, value, fields):
    if (
        not is_study_day(day, service.clock())
        or day["status"] != "active"
        or r.get("revision") != day["revision"]
    ):
        raise StudyError("这次反馈已处理或过期")

    def save(action, **body):
        return service._mutate(
            db,
            day["owner"],
            ["days", day["id"], action],
            dict(body, expected_revision=day["revision"], _channel="feishu"),
        )

    target = r["entity_id"]
    if r["purpose"] == "state" and op in ("answer", "skip"):
        data = {"skipped": op == "skip"}
        if op == "answer":
            for k in ("energy", "focus", "stress"):
                v = str(fields.get(k, "")).strip()
                if not re.fullmatch("[1-5]", v):
                    raise StudyError("三项均需填写 1 至 5 的数字")
                data[k] = int(v)
        save("state-response", node_id=target, **data)
    elif r["purpose"] == "suggestion" and op in ("accept", "keep"):
        if op == "accept":
            save(
                "confirm-plan",
                confirm_reserved=True,
                plan_id=target,
                plan=service.repo.get(db, target)["output"],
            )
        else:
            save("no-change", plan_id=target)
    elif r["purpose"] == "choices" and op in ("select", "keep", "skip"):
        c = service.repo.get(db, target)
        choice = value.get("choice") if op == "select" else op
        if op == "select" and choice not in c["mapping"]:
            raise StudyError("请选择有效安排")
        day["revision"] = save("comparison", comparison_id=target, choice=choice)[
            "revision"
        ]
        if op == "select":
            pid = c["mapping"][choice]
            save(
                "confirm-plan",
                confirm_reserved=True,
                plan_id=pid,
                plan=service.repo.get(db, pid)["output"],
            )
    else:
        raise StudyError("操作无效")
    message = {
        "accept": "已更新安排",
        "select": "已更新安排",
        "keep": "已维持原安排",
        "skip": "已跳过",
        "answer": "已保存反馈",
    }[op]
    return response(message, card([line(message + "。")], "已处理"))
