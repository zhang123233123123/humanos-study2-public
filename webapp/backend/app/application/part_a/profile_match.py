"""Researcher-only check of how a generated plan lines up with the participant's P3 answers.

It never blocks a plan or triggers regeneration: all four conditions keep the same validity rules.
Blocks of the same task that touch in time are merged first, so 60 + 40 minutes back to back counts as
one continuous 100-minute stretch.
"""

TRADEOFF_WORDS = ('偏好', '取舍', '权衡', '兼顾', '无法', '不能', '冲突', '未能', '未满足', '超过', '短于', '碎段')


def merged_segments(blocks):
    segs = []
    for b in sorted(blocks, key=lambda x: x['start_at']):
        last = next((s for s in reversed(segs) if s['task_id'] == b['task_id']), None)
        if last and last['end_at'] == b['start_at'] and segs[-1] is last:
            last['end_at'] = b['end_at']
            last['minutes'] += b['minutes']
            last['parts'] += 1
        else:
            segs.append({'task_id': b['task_id'], 'title': b['title'], 'start_at': b['start_at'],
                         'end_at': b['end_at'], 'minutes': b['minutes'], 'parts': 1})
    return segs


def continuous_runs(blocks):
    """Stretches of study with no gap at all, across tasks: blocks that touch end to start. A break or any
    idle minute ends a stretch. This is what the person experiences as studying without a pause."""
    runs = []
    for b in sorted(blocks, key=lambda x: x['start_at']):
        if runs and runs[-1]['end_at'] == b['start_at']:
            runs[-1]['end_at'] = b['end_at']
            runs[-1]['minutes'] += b['minutes']
        else:
            runs.append({'start_at': b['start_at'], 'end_at': b['end_at'], 'minutes': b['minutes']})
    return runs


def separation(task_id, segs, check, fixed_events):
    """How the parts of one task are kept apart: by another task, by a fixed event such as lunch, or only by
    breaks or idle minutes. Returns None when the task has a single continuous segment."""
    mine = [s for s in segs if s['task_id'] == task_id]
    if len(mine) < 2:
        return None
    kinds = []
    for a, b in zip(mine, mine[1:]):
        lo, hi = a['end_at'], b['start_at']
        if any(s['task_id'] != task_id and lo <= s['start_at'] and s['end_at'] <= hi for s in segs):
            kinds.append('task')
        elif any(lo <= e['start_at'] and e['end_at'] <= hi for e in fixed_events or []):
            kinds.append('fixed')
        else:
            kinds.append('break_only')
    return 'break_only' if 'break_only' in kinds else ('task' if 'task' in kinds else 'fixed')


SEPARATION_LABELS = {'task': '以其他任务分隔', 'fixed': '以固定事项或不可用时段分隔', 'break_only': '仅以短休息或空档分隔'}


def profile_match(profile, check, explanation, fixed_events=None):
    profile = profile or {}
    values = profile.get('planning_values', {})
    pref = values.get('preferred_block_minutes')
    p3 = profile.get('dimensions', {}).get('P3', {})
    answer_3b = p3.get('answers', {}).get('3b', {})
    long_pref = {'split': '拆开', 'one_sitting': '一次排完'}.get(answer_3b.get('value')) if answer_3b.get('status') == 'explicit' else None
    segs = merged_segments(check.get('blocks', []))
    totals = {}
    for s in segs:
        totals.setdefault(s['task_id'], {'title': s['title'], 'minutes': 0, 'segments': 0})
        totals[s['task_id']]['minutes'] += s['minutes']
        totals[s['task_id']]['segments'] += 1
    hi = pref.get('max') if pref else None
    lo = pref.get('min') if pref else None
    text = explanation or ''
    words = [w for w in TRADEOFF_WORDS if w in text]
    runs = continuous_runs(check.get('blocks', []))
    longest_run = max(runs, key=lambda r: r['minutes'], default=None)
    return {
        'longest_continuous': longest_run,
        'has_min': bool(lo),
        'p3_preference': pref.get('label') if pref else None,
        'long_task_preference': long_pref,
        'segments': [{k: s[k] for k in ('title', 'start_at', 'end_at', 'minutes', 'parts')} for s in segs],
        'longest_minutes': max((s['minutes'] for s in segs), default=0),
        'over_max': [{k: s[k] for k in ('title', 'start_at', 'end_at', 'minutes')} for s in segs if hi and s['minutes'] > hi],
        'under_min': [{k: s[k] for k in ('title', 'start_at', 'end_at', 'minutes')} for s in segs
                      if lo and s['minutes'] < lo and totals[s['task_id']]['minutes'] >= lo],
        'long_tasks': [{'title': t['title'], 'minutes': t['minutes'], 'segments': t['segments'], 'separated': t['segments'] > 1,
                        'separation': separation(tid, segs, check, fixed_events)}
                       for tid, t in totals.items() if hi and t['minutes'] > hi],
        'split_tasks': [{'title': t['title'], 'segments': t['segments'], 'separation': separation(tid, segs, check, fixed_events)}
                        for tid, t in totals.items() if t['segments'] > 1],
        'break_count': len(check.get('breaks', [])),
        'explanation_mentions_tradeoff': bool(words),
        'tradeoff_words': words,
    }


def describe(match):
    """One readable paragraph for the record file and the researcher view."""
    if not match:
        return '无'
    hm = lambda x: x[11:16]
    run = match.get('longest_continuous')
    lengths = (f'最长单项任务块 {match["longest_minutes"]} 分钟；最长无空档学习时长 {run["minutes"] if run else 0} 分钟'
               + (f'（{hm(run["start_at"])}–{hm(run["end_at"])}）' if run else '') + '。')
    if not match['p3_preference']:
        head = 'P3 没有可用的块长偏好，不判断是否长于通常偏好。' + lengths
    else:
        over = '；'.join(f'{s["title"]} {hm(s["start_at"])}–{hm(s["end_at"])} 连续 {s["minutes"]} 分钟' for s in match['over_max'])
        under = '；'.join(f'{s["title"]} {hm(s["start_at"])}–{hm(s["end_at"])} {s["minutes"]} 分钟' for s in match['under_min'])
        head = (f'通常偏好的单项任务块：{match["p3_preference"]}；' + lengths +
                f'长于通常偏好：{over or "无"}。' + (f'短于下限：{under or "无"}。' if match.get('has_min') else ''))
    longs = '；'.join(f'{t["title"]}（{t["minutes"]} 分钟）' + (f'拆成 {t["segments"]} 段，{SEPARATION_LABELS.get(t.get("separation"), "")}'
                      if t["separated"] else '没有拆开') for t in match['long_tasks'])
    splits = '；'.join(f'{t["title"]} {t["segments"]} 段，{SEPARATION_LABELS.get(t.get("separation"), "")}' for t in match.get('split_tasks', []))
    return (head + f'长任务偏好：{match["long_task_preference"] or "无"}；长于通常偏好的长任务：{longs or "无"}。'
            f'程序核验：显式休息 {match.get("break_count", 0)} 次；拆成多段的任务：{splits or "无"}。'
            f'模型理由{"提到了取舍（" + "、".join(match["tradeoff_words"]) + "）" if match["explanation_mentions_tradeoff"] else "没有提到偏好取舍"}。')
