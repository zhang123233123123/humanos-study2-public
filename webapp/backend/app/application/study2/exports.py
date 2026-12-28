"""In-memory research archive. Contact bindings and authentication are never exported."""

import csv
import io
import zipfile
from .contracts import encode


def archive(data):
    if data["manifest"].get("scope") in ("main", "supplement"):
        return formal_archive(data)
    records = data["records"]
    out = io.BytesIO()

    def lines(kind):
        return "\n".join(encode(x) for x in records.get(kind, [])) + "\n"

    def csv_text(items, columns):
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for item in items:
            writer.writerow(
                {
                    k: (
                        encode(item[k])
                        if isinstance(item.get(k), (dict, list))
                        else item.get(k, "")
                    )
                    for k in columns
                }
            )
        return stream.getvalue()

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", encode(data["manifest"]))
        z.writestr("protocols.jsonl", lines("protocol"))
        z.writestr(
            "participants.csv",
            csv_text(
                records["enrollment"],
                [
                    "participant_code",
                    "owner",
                    "timezone",
                    "status",
                    "created_at",
                    "consent_at",
                    "background",
                    "instructions_at",
                    "protocol",
                ],
            ),
        )
        for filename, kind in [
            ("profiles", "profile"),
            ("days_and_tasks", "day"),
            ("plans", "plan"),
            ("progress", "progress"),
            ("decisions", "decision"),
            ("model_jobs", "job"),
            ("model_attempts", "attempt"),
            ("surveys", "survey"),
            ("events", "events"),
        ]:
            z.writestr(filename + ".jsonl", lines(kind))
        for filename, kind, columns in [
            (
                "nodes",
                "node",
                [
                    "id",
                    "owner",
                    "day_id",
                    "plan_id",
                    "task_id",
                    "start_at",
                    "end_at",
                    "status",
                    "action",
                    "progress_id",
                    "decision_id",
                    "state_id",
                    "displayed_at",
                    "timing_rating",
                ],
            ),
            (
                "states",
                "state",
                [
                    "id",
                    "owner",
                    "day_id",
                    "node_id",
                    "source",
                    "answered_at",
                    "skipped",
                    "energy",
                    "focus",
                    "stress",
                ],
            ),
            (
                "comparisons",
                "comparison",
                [
                    "id",
                    "owner",
                    "day_id",
                    "node_id",
                    "job_id",
                    "mapping",
                    "difference",
                    "ratings",
                    "choice",
                    "reason",
                    "selected_plan_id",
                    "final_plan_id",
                    "displayed_at",
                    "submitted_at",
                    "excluded_reason",
                ],
            ),
            (
                "reminders",
                "reminder",
                [
                    "id",
                    "owner",
                    "day_id",
                    "node_id",
                    "purpose",
                    "due_at",
                    "claimed_at",
                    "sent_at",
                    "status",
                    "message_id",
                    "error",
                ],
            ),
        ]:
            z.writestr(filename + ".csv", csv_text(records[kind], columns))
        z.writestr(
            "README.md",
            """# HumanOS Study 2 export

Restricted research data: free text and actual model prompts may contain personal information. This is not an anonymous public dataset. Feishu contact bindings, tokens and secrets are excluded.

Use stable IDs to join records. A node refers to a task block, not the entire task. `target_minutes` is today's remaining commitment; `remaining_minutes` is remaining whole-task work. Plans are candidates until `status=confirmed`. A comparison selection is distinct from `final_plan_id`.

`source=voluntary` is a separate voluntary report; system answers and skipped answers must be counted separately. Missing values are not midpoint scores. `na` is not 0. Task marks absent from daily answers remain unmarked.

RQ1 denominators: eligible nodes, valid pairs, material differences, displayed comparisons, submitted ratings, and people. No-difference, failed, stale, opted-out and skipped cases are distinct. `events` includes no-difference and failure records; model_jobs/attempts preserve unsuccessful generations.

RQ2: join node -> decision and node -> comparison or pair_no_material_difference event. Unknown model results are not no-ask decisions. Shadow state includes only answers it would ask for plus voluntary state. `first_divergence_candidate` requires human review and does not establish a full counterfactual trajectory.

RQ3: decision != displayed != answered. Reminders are separate from state inquiries. `platform_accepted` means Feishu accepted the request, not delivery/read. `unknown` is never automatically retried. Times retain offsets. `reported_at`, `stopped_at`, `answered_at`, `sent_at` have distinct meanings.

Each enrollment freezes its pilot protocol. Do not mix protocol revisions or pilot and formal data. This release is pilot-only.
""",
        )
    return out.getvalue()


def formal_archive(data):
    r = data["records"]
    out = io.BytesIO()
    days = {d["id"]: d for d in r["day"]}

    def cell(value):
        if isinstance(value, (list, dict)):
            return encode(value)
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:

        def table(name, headers, rows):
            f = io.StringIO(newline="")
            writer = csv.writer(f)
            writer.writerow(headers)
            for row in rows:
                writer.writerow([cell(x) for x in row])
            z.writestr(name + ".csv", f.getvalue().encode("utf-8-sig"))

        z.writestr("manifest.json", encode(data["manifest"]))
        for kind, items in r.items():
            z.writestr(
                "records/" + kind + ".jsonl", "".join(encode(x) + "\n" for x in items)
            )
        table(
            "participants",
            ["participant_code", "dates", "status", "sequence"],
            (
                [
                    e["participant_code"],
                    e.get("dates"),
                    e["status"],
                    e["protocol"]["day_modes"],
                ]
                for e in r["enrollment"]
            ),
        )
        if data["manifest"]["scope"] == "main":
            fields = ["fit", "feasibility", "help", "burden", "u1", "u2"]
            daily = []
            by_person = {}
            for d in days.values():
                ans = d.get("review_draft", {}) if d["status"] == "closed" else {}
                original = d.get("original_tasks", [])
                marks = ans.get("task_marks", {})
                done = sum(
                    marks.get(t["id"]) == "completed"
                    for t in original
                    if t["target_minutes"] > 0
                )
                total = sum(t["target_minutes"] > 0 for t in original)
                original_ids = {t["id"] for t in original if t["target_minutes"] > 0}
                unknown = any(marks.get(t) in (None, "unmarked") for t in original_ids)
                additional = (
                    len(set(marks) - {t["id"] for t in original}) if ans else None
                )
                if ans:
                    ans = dict(
                        ans,
                        umux_lite=(ans["u1"] + ans["u2"]) / 2,
                        completion_ratio=(
                            done / total if total and not unknown else None
                        ),
                    )
                daily.append(
                    [
                        d["participant_code"],
                        d["id"],
                        d["date"],
                        d["mode"],
                        d["status"],
                        d.get("morning_load"),
                        total,
                        done if ans else None,
                        *[ans.get(k) for k in fields],
                        ans.get("missed"),
                        ans.get("missed_event"),
                        ans.get("umux_lite"),
                        ans.get("completion_ratio"),
                        additional,
                        *[
                            (
                                sum(marks.get(t) == m for t in original_ids)
                                if ans
                                else None
                            )
                            for m in ("deferred", "cancelled", "unmarked")
                        ],
                    ]
                )
                if ans:
                    by_person.setdefault(d["participant_code"], {}).setdefault(
                        d["mode"], []
                    ).append(ans)
            table(
                "main_daily",
                [
                    "participant_code",
                    "day_id",
                    "date",
                    "condition",
                    "status",
                    "morning_load",
                    "original_target_count",
                    "marked_complete",
                    *fields,
                    "missed",
                    "missed_event",
                    "umux_lite",
                    "completion_ratio",
                    "added_tasks",
                    "deferred",
                    "cancelled",
                    "unknown",
                ],
                daily,
            )
            comparisons = []
            for person, groups in by_person.items():
                for k in fields + ["umux_lite", "completion_ratio"]:
                    vs = [
                        [
                            a[k]
                            for a in groups.get(m, [])
                            if type(a.get(k)) in (int, float)
                        ]
                        for m in ("B1", "B2")
                    ]
                    x, y = [sum(v) / len(v) if v else None for v in vs]
                    comparisons.append(
                        [
                            person,
                            k,
                            len(vs[0]),
                            len(vs[1]),
                            x,
                            y,
                            y - x if x is not None and y is not None else None,
                        ]
                    )
            table(
                "main_paired",
                [
                    "participant_code",
                    "measure",
                    "n_B1",
                    "n_B2",
                    "B1_mean",
                    "B2_mean",
                    "B2_minus_B1",
                ],
                comparisons,
            )
            sent = {
                v.get("entity_id"): v.get("sent_at")
                for v in r["reminder"]
                if v.get("status") == "platform_accepted"
            }
            table(
                "main_suggestions",
                [
                    "participant_code",
                    "day_id",
                    "job_id",
                    "plan_id",
                    "web_displayed_at",
                    "feishu_accepted_at",
                    "response",
                    "fit",
                ],
                (
                    [
                        p["participant_code"],
                        p["day_id"],
                        p["job_id"],
                        p["id"],
                        p.get("displayed_at"),
                        sent.get(p["id"]),
                        p.get("response"),
                        p.get("fit"),
                    ]
                    for p in r["plan"]
                    if p.get("visible")
                    and p.get("job_id")
                    in {j["id"] for j in r["job"] if j["purpose"] == "suggestion"}
                ),
            )
            table(
                "main_updates",
                [
                    "participant_code",
                    "day_id",
                    "job_id",
                    "condition",
                    "status",
                    "shadow_difference",
                    "failures",
                    "kept_current",
                ],
                (
                    [
                        j["participant_code"],
                        j["day_id"],
                        j["id"],
                        days[j["day_id"]]["mode"],
                        j["status"],
                        *[
                            j.get("result", {}).get(k)
                            for k in ("shadow_difference", "failures", "kept_current")
                        ],
                    ]
                    for j in r["job"]
                    if j["purpose"] == "suggestion"
                ),
            )
        else:
            first = {}
            initial = []
            updates = []
            sent = {
                v.get("entity_id"): v.get("sent_at")
                for v in r["reminder"]
                if v.get("status") == "platform_accepted"
            }
            for c in r["comparison"]:
                if c["phase"] != "initial":
                    continue
                if c.get("submitted_at"):
                    first[c["day_id"]] = c
                for label, sources in c["sources"].items():
                    a = c["ratings"].get(label, {})
                    initial.append(
                        [
                            c["participant_code"],
                            c["day_id"],
                            c["id"],
                            label,
                            sources,
                            a.get("fit"),
                            a.get("feasibility"),
                            c.get("choice"),
                            c.get("selected_sources"),
                            c.get("reason"),
                            c.get("selected_plan_id"),
                            c.get("final_plan_id"),
                            c.get("excluded_reason"),
                            c.get("submitted_at"),
                        ]
                    )
            table(
                "supplement_initial",
                [
                    "participant_code",
                    "day_id",
                    "comparison_id",
                    "label",
                    "sources",
                    "fit",
                    "feasibility",
                    "first_choice",
                    "selected_sources",
                    "reason",
                    "edit_start_id",
                    "final_plan_id",
                    "excluded",
                    "submitted_at",
                ],
                initial,
            )
            cards = {c["job_id"]: c for c in r["comparison"] if c["phase"] == "update"}
            for j in r["job"]:
                if j["purpose"] != "suggestion":
                    continue
                c = cards.get(j["id"], {})
                a = first.get(j["day_id"], {})
                sources = c.get("selected_sources", [])
                updates.append(
                    [
                        j["participant_code"],
                        j["day_id"],
                        j["id"],
                        j["status"],
                        a.get("choice"),
                        a.get("selected_sources"),
                        c.get("valid_count"),
                        c.get("distinct_count"),
                        c.get("four_distinct"),
                        c.get("sources"),
                        c.get("unchanged"),
                        c.get("failed_methods"),
                        c.get("excluded_reason"),
                        c.get("displayed_at"),
                        c.get("choice"),
                        sources,
                        len(sources) == 1,
                        bool(c.get("four_distinct") and len(sources) == 1),
                        sent.get(c.get("id")),
                        c.get("channel"),
                        c.get("submitted_at"),
                        c.get("final_plan_id"),
                    ]
                )
            table(
                "supplement_updates",
                [
                    "participant_code",
                    "day_id",
                    "job_id",
                    "status",
                    "first_choice",
                    "first_sources",
                    "valid_count",
                    "distinct_count",
                    "four_distinct",
                    "shown_sources",
                    "unchanged",
                    "failures",
                    "excluded",
                    "web_displayed_at",
                    "choice",
                    "selected_sources",
                    "unique_source",
                    "eligible_four_choice",
                    "feishu_accepted_at",
                    "channel",
                    "submitted_at",
                    "final_plan_id",
                ],
                updates,
            )
    return out.getvalue()
