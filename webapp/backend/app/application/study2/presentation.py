"""Participant response allowlists. Research records remain unchanged in storage."""

from copy import deepcopy


def pick(record, fields):
    return {k: deepcopy(record[k]) for k in fields if k in record}


def public_protocol(value):
    return {
        "status": value["status"],
        "total_days": len(value["day_modes"]),
        "state_scale": value["state_scale"],
        "state_labels": deepcopy(value["state_labels"]),
    }


def public_output(output):
    result = pick(output, ("blocks", "breaks", "unallocated"))
    # Free-form model explanations may identify which inputs a condition received.
    # Keep the original explanation in researcher records, never in blind responses.
    result["explanation"] = ""
    return result


def public_record(record):
    if not isinstance(record, dict):
        return record
    kind = record.get("kind")
    if kind == "enrollment":
        out = pick(
            record,
            (
                "id",
                "kind",
                "revision",
                "status",
                "participant_code",
                "timezone",
                "guided",
                "background",
                "instructions_at",
                "dates",
                "profile_draft",
                "profile_id",
                "created_at",
                "consent_at",
            ),
        )
        out["protocol"] = public_protocol(record["protocol"])
        return out
    if kind == "day":
        out = pick(
            record,
            (
                "id",
                "kind",
                "revision",
                "date",
                "timezone",
                "status",
                "setup",
                "proposed_setup",
                "active_plan_id",
                "review_draft",
                "comparison_opt_out",
            ),
        )
        out["protocol"] = public_protocol(record["protocol"])
        if record.get("track"):
            out.update(
                morning_done=bool(record.get("morning_id")),
                can_report_state=record["mode"] != "B1",
                rate_plans=record["track"] == "supplement",
            )
            out["can_stop_evaluation"] = False
            out["review_question"] = ""
            return out
        out["can_stop_evaluation"] = False
        out["review_question"] = (
            "今天哪一次报完状态后，建议有用或帮助不大？"
            if record["mode"] == "dense"
            else "有没有希望它问却没问，或者正想继续做它却来问的时刻？"
        )
        return out
    if kind == "plan":
        out = pick(
            record, ("id", "status", "base_revision", "comparison_id", "displayed_at")
        )
        out["output"] = public_output(record["output"])
        return out
    if kind == "job":
        out = pick(record, ("id", "status", "created_at", "node_id"))
        out["label"] = "正在处理你的安排"
        out["can_retry"] = record.get("purpose") in ("initial", "suggestion")
        if record.get("error"):
            out["error"] = "此次处理未完成，请重试或联系研究者。"
        return out
    if kind == "reminder":
        out = pick(record, ("id", "node_id", "due_at", "status", "sent_at"))
        if record.get("error"):
            out["error"] = "提醒未能发送，请联系研究者。"
        return out
    return deepcopy(record)


def public_node(record, day):
    out = pick(
        record,
        (
            "id",
            "task_id",
            "start_at",
            "end_at",
            "status",
            "action",
            "progress_status",
            "state_id",
            "timing_rating",
            "displayed_at",
        ),
    )
    if out.get("action") in ("decision_pending", "generation_pending"):
        out["action"] = "processing"
    out["request_timing_rating"] = bool(
        day["mode"] in ("selective", "B2", "supplement")
        and record.get("state_id")
        and not record.get("timing_rating")
        and not record.get("timing_skipped")
    )
    return out
