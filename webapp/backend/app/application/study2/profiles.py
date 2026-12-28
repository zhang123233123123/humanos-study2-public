"""Reuse the provided final Part A v1.3 schema without changing Part A itself."""

from copy import deepcopy
from . import profile_schema as source
from .contracts import StudyError


def confirm(raw):
    if raw.get("confirmed") is not True:
        raise StudyError("请确认 Profile 回答")
    answers = deepcopy(raw.get("answers", {}))
    if not isinstance(answers, dict) or set(answers) - set(source.QUESTIONS):
        raise StudyError("Profile 题目无效")
    source.apply_skip_logic(answers)
    for q, a in answers.items():
        if not isinstance(a, dict):
            raise StudyError("回答格式无效")
        if a.get("status") == "skipped" and q != "4b":
            raise StudyError("只有隐藏的休息时长题可以标记 skipped")
        if a.get("status") == "task_dependent" and (
            q == "3a" or not str(a.get("note", "")).strip()
        ):
            raise StudyError("看任务而定需填写说明；3a 请选“看任务而定或没有固定偏好”")
        if q == "3a" and a.get("value") in source.SESSION_V12:
            raise StudyError("请使用新版具体分钟选项")
        if len(str(a.get("note", ""))) > 2000:
            raise StudyError("偏好说明最多2000字")
    try:
        result = source.build_profile(
            {
                "answers": answers,
                "dimension_meta": {
                    d: {"user_confirmed": True} for d in source.DIMENSIONS
                },
            }
        )
    except (source.ProfileError, TypeError) as exc:
        raise StudyError(str(exc))
    return result


def for_model(profile, policy):
    p = source.for_model(profile)
    # v1.3 stores a field called max; its meaning here remains a soft task-block preference.
    p["planning_values"].get("preferred_block_minutes", {}).pop("max", None)
    p["planning_values"]["meaning"] = "工作块偏好是软偏好，不是疲劳阈值或硬上限"
    p["planning_values"]["state_rest_override_allowed"] = policy[
        "allow_state_rest_override"
    ]
    if policy["allow_state_rest_override"]:
        p["planning_values"][
            "break_rule"
        ] = "休息方式为软偏好；可提出首段/末段休息，由用户确认"
    return p
