"""HumanOS Profile v1.3: five dimensions, one storage format, deterministic conversions.

Storage follows the frozen design document (HumanOS_Profile_v1_中文_1.md):
every dimension keeps 回答状态 / 偏好 / 适用条件 / 例外 / 用户确认, plus the raw
answers of its sub-questions. Python only validates, converts fixed answer
ranges (e.g. 4b) and summarises; it never schedules.
"""
from copy import deepcopy

SCHEMA_VERSION = 'humanos-profile-v1.3'
# v1.3 (2026-12-01): 3a asks for one preferred continuous study length (15 to 90 minutes in 15-minute steps, or
# another length typed in) instead of four ranges; "看任务而定或没有固定偏好" is one combined option.
# Wording revised the same day: 3a asks how long one task is scheduled at a time (a single-task block), so it
# is not read as "how long before I want a pause"; pauses belong to P4.
# The old range codes stay readable for records made with v1.2.

# Status of one answer or one dimension.
EXPLICIT = 'explicit'              # 有明确倾向
TASK_DEPENDENT = 'task_dependent'  # 看任务而定（需说明）
NO_PREFERENCE = 'no_preference'    # 没有固定偏好或说不清
SKIPPED = 'skipped'                # 跳题未出现（4b）
STATUSES = (EXPLICIT, TASK_DEPENDENT, NO_PREFERENCE, SKIPPED)
STATUS_LABELS = {EXPLICIT: '有明确倾向', TASK_DEPENDENT: '看任务而定',
                 NO_PREFERENCE: '没有固定偏好或说不清',
                 SKIPPED: '跳题未出现'}

PERIODS = {
    'early': ('早上（8 点前）', '00:00', '08:00'),
    'morning': ('上午（8 到 12 点）', '08:00', '12:00'),
    'noon': ('午饭后（12 到 14 点）', '12:00', '14:00'),
    'afternoon': ('下午（14 到 18 点）', '14:00', '18:00'),
    'dusk': ('傍晚（18 到 20 点）', '18:00', '20:00'),
    'evening': ('晚上（20 到 23 点）', '20:00', '23:00'),
    'late': ('深夜（23 点后）', '23:00', '24:00'),
}
ORDER = {'effortful_first': '比较费脑的先做', 'light_first': '比较轻松的先做（例如先用轻松任务热身）'}
SESSION = {'15': ('15 分钟', 15), '30': ('30 分钟', 30), '45': ('45 分钟', 45), '60': ('60 分钟', 60),
           '75': ('75 分钟', 75), '90': ('90 分钟', 90), 'other': ('其他时长', None)}
SESSION_OTHER_RANGE = (10, 180)
# v1.2 ranges, accepted only so older stored records still convert.
SESSION_V12 = {'lt30': ('30 分钟以内', 1, 30), '30_60': ('30 到 60 分钟', 30, 60),
               '60_90': ('60 到 90 分钟', 60, 90), 'gt90': ('90 分钟以上', 90, None)}
SESSION_LABELS = {**{k: v[0] for k, v in SESSION_V12.items()}, **{k: v[0] for k, v in SESSION.items()}}
LONG_TASK = {'split': '拆成几段，分开安排', 'one_sitting': '尽量一次排完，可以比平时长一些'}
BREAK_MODE = {'optional': '必要时可安排休息', 'scheduled': '在计划里排好休息时间', 'self': '不用排固定休息，需要时我自己休息'}
# 4b fixed conversion (pilot). Ranges never get a model-chosen value.
BREAK_LENGTH = {'5': ('5 分钟左右', 5), '10_15': ('10 到 15 分钟', 15), '20plus': ('20 分钟以上', 20)}
DEFAULT_BREAK_MINUTES = 10   # 选了排好休息但 4b 没给可用时长时的共同默认值
ARRANGE = {'concentrate': '一段时间集中做一项，告一段落再换', 'alternate': '在几项任务之间适度交替推进'}

DIMENSIONS = {
    'P1': ('工作时段', ('1a', '1b')),
    'P2': ('任务顺序', ('2',)),
    'P3': ('工作块与拆分', ('3a', '3b')),
    'P4': ('休息', ('4a', '4b')),
    'P5': ('集中或交替', ('5',)),
}
QUESTIONS = {
    '1a': '在有时间的情况下，你通常在哪些时段最适合做费脑的任务？（多选）',
    '1b': '你通常觉得哪些时段更适合做简单或机械的任务？（多选，可跳过）',
    '2': '当几项任务的截止和重要性差不多时，你希望系统先安排哪一类？',
    '3a': '安排学习计划时，你通常希望同一项任务一次安排多久？请选择最接近你平时偏好的时长。',
    '3b': '比这个时长更长的任务，你希望系统怎样安排？',
    '4a': '你希望系统怎样安排休息？',
    '4b': '一次休息你希望多长？（只在 4a 选“在计划里排好休息时间”或“看任务而定”时出现）',
    '5': '当几项任务的截止和重要性差不多时，你希望系统怎样安排？',
}


class ProfileError(ValueError):
    pass


def _check_value(qid, value):
    if qid in ('1a', '1b'):
        if not isinstance(value, list) or not value or any(v not in PERIODS for v in value):
            raise ProfileError(f'{qid} 需要至少一个有效时段')
        if len(set(value)) != len(value):
            raise ProfileError(f'{qid} 时段重复')
        return
    allowed = {'2': ORDER, '3a': SESSION_LABELS, '3b': LONG_TASK, '4a': BREAK_MODE,
               '4b': BREAK_LENGTH, '5': ARRANGE}[qid]
    if value not in allowed:
        raise ProfileError(f'{qid} 的取值无效：{value!r}')


def normalise_answer(qid, answer):
    """Return a clean answer dict; a task_dependent answer without a note becomes no_preference."""
    if not isinstance(answer, dict) or answer.get('status') not in STATUSES:
        raise ProfileError(f'{qid} 缺少有效的回答状态')
    a = {'status': answer['status']}
    note = answer.get('note')
    note = note.strip() if isinstance(note, str) and note.strip() else None
    if a['status'] == EXPLICIT:
        _check_value(qid, answer.get('value'))
        a['value'] = deepcopy(answer['value'])
        if qid == '3a' and answer['value'] == 'other':
            m = answer.get('custom_minutes')
            lo, hi = SESSION_OTHER_RANGE
            if type(m) is not int or not lo <= m <= hi:
                raise ProfileError(f'3a 选了“其他时长”时，请填写 {lo}–{hi} 分钟')
            a['custom_minutes'] = m
        elif qid == '3a' and answer.get('custom_minutes') is not None:
            raise ProfileError('3a 的补充时长只用于“其他时长”')
        if qid == '4b' and answer.get('custom_minutes') is not None:
            m = answer['custom_minutes']
            if answer['value'] != '20plus' or type(m) is not int or not 20 <= m <= 120:
                raise ProfileError('4b 的补充时长只用于“20 分钟以上”，范围 20–120 分钟')
            a['custom_minutes'] = m
    elif a['status'] == TASK_DEPENDENT:
        if not note:
            a = {'status': NO_PREFERENCE, 'converted_from': TASK_DEPENDENT,
                 'reason': '选了“看任务而定”但没有说明，按“没有固定偏好”处理'}
        else:
            a['note'] = note
    if note and 'note' not in a and a['status'] == EXPLICIT:
        a['note'] = note
    return a


def _dimension_status(answers):
    statuses = [a['status'] for a in answers.values() if a['status'] != SKIPPED]
    if EXPLICIT in statuses:
        return EXPLICIT
    if TASK_DEPENDENT in statuses:
        return TASK_DEPENDENT
    return NO_PREFERENCE


def _summary(dim, answers):
    """Human-readable 偏好 line, built only from explicit or explained answers."""
    def periods(v): return '、'.join(PERIODS[p][0].split('（')[0] for p in v)
    parts = []
    for qid, a in answers.items():
        if a['status'] == TASK_DEPENDENT:
            parts.append(f'{qid} 看任务而定：{a["note"]}')
            continue
        if a['status'] != EXPLICIT:
            continue
        v = a['value']
        text = {'1a': lambda: f'费脑任务适合{periods(v)}',
                '1b': lambda: f'简单任务适合{periods(v)}',
                '2': lambda: ORDER[v],
                '3a': lambda: '同一项任务一次 ' + (f'{a["custom_minutes"]} 分钟' if v == 'other' else SESSION_LABELS[v]),
                '3b': lambda: '长任务' + LONG_TASK[v],
                '4a': lambda: BREAK_MODE[v],
                '4b': lambda: '一次休息' + BREAK_LENGTH[v][0],
                '5': lambda: ARRANGE[v]}[qid]()
        parts.append(text)
    return '；'.join(parts) if parts else None


def apply_skip_logic(answers):
    """4b only appears when 4a is scheduled or task_dependent."""
    a4 = answers.get('4a', {}).get('status')
    v4 = answers.get('4a', {}).get('value')
    shows_4b = (a4 == EXPLICIT and v4 in ('scheduled','optional')) or a4 == TASK_DEPENDENT
    if not shows_4b:
        answers['4b'] = {'status': SKIPPED}
    elif '4b' not in answers:
        answers['4b'] = {'status': NO_PREFERENCE}
    return answers


def planning_values(dimensions):
    """Fixed conversions the planner must use; computed here so the model never picks values."""
    out = {}
    p3 = dimensions['P3']['answers']
    if p3['3a']['status'] == EXPLICIT:
        v = p3['3a']['value']
        if v in SESSION:
            m = p3['3a']['custom_minutes'] if v == 'other' else SESSION[v][1]
            out['preferred_block_minutes'] = {'minutes': m, 'max': m, 'label': f'约 {m} 分钟'}
        else:  # v1.2 range
            label, lo, hi = SESSION_V12[v]
            out['preferred_block_minutes'] = {'min': lo, 'max': hi, 'label': label}
    p4 = dimensions['P4']['answers']
    a4, b4 = p4['4a'], p4.get('4b', {'status': SKIPPED})
    if a4['status'] == EXPLICIT and a4['value'] in ('scheduled','optional'):
        if b4['status'] == EXPLICIT:
            out['break_minutes'] = b4.get('custom_minutes') or BREAK_LENGTH[b4['value']][1]
            out['break_minutes_rule'] = '按 4b 固定转换'
        else:
            out['break_minutes'] = DEFAULT_BREAK_MINUTES
            out['break_minutes_rule'] = '4b 未给出可用时长，用共同默认值'
        out['explicit_breaks'] = a4['value']=='scheduled'
        if not out['explicit_breaks']: out['optional_breaks']=True
    else:
        out['explicit_breaks'] = False
        out['break_rule'] = '不输出显式休息' if a4['status'] != TASK_DEPENDENT else \
            '按 4a 说明判断；说明不足以执行时不输出显式休息'
        if a4['status'] == TASK_DEPENDENT and b4['status'] == EXPLICIT:
            out['break_minutes_if_used'] = b4.get('custom_minutes') or BREAK_LENGTH[b4['value']][1]
    return out


def build_profile(raw):
    """Validate a Profile record (dimension → answers) and return the stored form."""
    if not isinstance(raw, dict) or not isinstance(raw.get('answers'), dict):
        raise ProfileError('Profile 缺少 answers')
    answers = {}
    for qid in QUESTIONS:
        if qid in raw['answers']:
            answers[qid] = normalise_answer(qid, raw['answers'][qid])
        elif qid in ('1b', '4b'):
            if qid == '1b':
                answers[qid] = {'status': NO_PREFERENCE}
        else:
            raise ProfileError(f'缺少问题 {qid} 的回答')
    apply_skip_logic(answers)
    meta = raw.get('dimension_meta', {})
    dimensions = {}
    for dim, (name, qids) in DIMENSIONS.items():
        dim_answers = {q: answers[q] for q in qids if q in answers}
        m = meta.get(dim, {})
        dimensions[dim] = {
            'name': name,
            'status': _dimension_status(dim_answers),
            'preference': _summary(dim, dim_answers),
            'applies_when': (m.get('applies_when') or None),
            'exceptions': (m.get('exceptions') or None),
            'user_confirmed': bool(m.get('user_confirmed', False)),
            'answers': dim_answers,
        }
    for dim in dimensions.values():
        dim['status_label'] = STATUS_LABELS[dim['status']]
    note = raw.get('open_note')
    return {'schema_version': SCHEMA_VERSION, 'dimensions': dimensions,
            'planning_values': planning_values(dimensions),
            'open_note': note.strip() if isinstance(note, str) and note.strip() else None,
            'source': 'v1.3 问卷'}


def questionnaire():
    """The eight questions with their answer options, for the workbench form."""
    options = {'1a': {k: v[0] for k, v in PERIODS.items()}, '1b': {k: v[0] for k, v in PERIODS.items()},
               '2': ORDER, '3a': {k: v[0] for k, v in SESSION.items()}, '3b': LONG_TASK,
               '4a': BREAK_MODE, '4b': {k: v[0] for k, v in BREAK_LENGTH.items()}, '5': ARRANGE}
    return [{'dimension': dim, 'name': name,
             'questions': [{'id': q, 'text': QUESTIONS[q].split('（只在')[0], 'multi': q in ('1a', '1b'),
                            'options': [{'value': k, 'label': v} for k, v in options[q].items()]} for q in qids]}
            for dim, (name, qids) in DIMENSIONS.items()]


def answer_text(qid, answer):
    """Readable text of one stored answer, for the participant record file."""
    st = answer.get('status')
    if st == EXPLICIT:
        v = answer['value']
        if qid in ('1a', '1b'):
            text = '、'.join(PERIODS[x][0] for x in v)
        else:
            table = {'2': ORDER, '3a': SESSION_LABELS, '3b': LONG_TASK, '4a': BREAK_MODE,
                     '4b': {k: x[0] for k, x in BREAK_LENGTH.items()}, '5': ARRANGE}[qid]
            text = table[v]
        if answer.get('custom_minutes'):
            text += f'（补充：{answer["custom_minutes"]} 分钟）'
        return text
    if st == TASK_DEPENDENT:
        return f'看任务而定：{answer.get("note", "")}'
    return STATUS_LABELS.get(st, st)


def for_model(record):
    """Compact view sent to the HumanOS condition."""
    dims = {}
    for key, d in record['dimensions'].items():
        dims[key] = {'name': d['name'], 'status': d['status'], 'preference': d['preference'],
                     'applies_when': d['applies_when'], 'exceptions': d['exceptions'],
                     'answers': {q: {k: v for k, v in a.items()
                                     if k in ('status', 'value', 'note', 'custom_minutes')}
                                 for q, a in d['answers'].items()}}
    return {'schema_version': record['schema_version'], 'dimensions': dims,
            'planning_values': record['planning_values'], 'open_note': record['open_note'],
            'value_codes': {'periods': {k: v[0] for k, v in PERIODS.items()}, 'order': ORDER,
                            'session': SESSION_LABELS, 'long_task': LONG_TASK,
                            'break_mode': BREAK_MODE, 'arrangement': ARRANGE},
            'status_meaning': STATUS_LABELS}
