"""Explicit input allowlists; ratings and future state never enter planning context."""

from copy import deepcopy
from .contracts import encode

GUIDANCE = """你为用户安排今天剩余的真实任务。只使用给定信息，不编造个人偏好或状态。
仅安排本研究日的 target_minutes。按给定时区，任务、休息的起止时间均须在 date 当天，最晚到 23:59。未排下的工作不得顺延到次日。
满足可用时间、固定事项、任务截止、前置顺序及 not_before；不遗漏或减少目标工作量。
Profile 是软偏好：P1 工作时段；P2 截止和重要性相近时的顺序；P3 单任务块偏好而非疲劳阈值；P4 休息方式；P5 集中或交替。
状态是带报告时间的自报，旧状态不是现在的确定事实。信息缺失不代表精力正常或没有压力。
尽量保留仍适用的确认稿，减少不必要的碎段，在可行范围内保留余量，不强制固定比例的缓冲。
可以建议原计划不变。用户可编辑和拒绝；输出不是已生效计划。你生成具体时间，程序只校验。
休息属于建议，允许开头/结尾休息；遵循提供的休息策略，不把空白当显式休息。
仅输出 JSON：{"blocks":[{"task_id":"输入ID","start_at":"带偏移ISO整分钟","end_at":"带偏移ISO整分钟"}],
"breaks":[{"start_at":"带偏移ISO整分钟","end_at":"带偏移ISO整分钟"}],"unallocated":[],"explanation":"简短可核对的安排理由"}。
不在 blocks 中重复固定事项。无法满足时如实说明，不伪造完成。"""

DECISION = """只根据回答前上下文判断是否值得询问当前精力、专注、压力。
分别判断：(1)与下一步安排相关的状态是否仍不确定；(2)获得状态后剩余安排是否有实际调整空间。
两者都成立才 recommend_ask。超过偏好块长度不是单独触发依据；自行休息不代表拒绝询问。
开会等事实不是疲劳。不要读取或预测用户尚未报告的答案。
仅输出 JSON：{"state_uncertainty":true,"actionable_options":true,"recommend_ask":true,"reason":"节点具体理由"}。"""


def planning_messages(common, current_state=None):
    facts = deepcopy(common)
    if current_state is not None:
        facts["current_state"] = deepcopy(current_state)
    return [
        {"role": "system", "content": GUIDANCE},
        {"role": "user", "content": encode(facts)},
    ]


def decision_messages(common):
    return [
        {"role": "system", "content": DECISION},
        {"role": "user", "content": encode(common)},
    ]
