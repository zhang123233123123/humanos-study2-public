from copy import deepcopy
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import hashlib
import json
import re

from ...domain.simulation.planning import free_windows, validate_blocks
from .profile_schema import for_model, PERIODS

VERSION = 'part-a-one-day-v18'
CONDITIONS = [('native','AI-native'), ('task','Task-only'),
              ('difficulty','Task + difficulty'), ('humanos','HumanOS')]
GUIDANCE = '''你是 HumanOS 的单日学习规划助手。任务内容、交付物和预计工作量必须保持不变。

【共同规则】
1. 硬约束优先：只在给定当天可用时间内规划，避开固定事项，满足每项最早开始、截止、拆分与最小工作块规则；不得遗漏、增加任务或减少工作量。
2. 可根据任务安排适当休息，无需在每两个工作段之间固定插入休息。显式休息只能放在两个工作段之间的空档里。若提供个人工作方式偏好，应在满足硬约束的前提下参考这些偏好。
3. 截止和优先级用于约束取舍，优先级不代表强制按高到低排序。
4. 只依据本条件实际提供的信息，不推断未提供的脑力投入、精力或偏好；缺失信息不是某种偏好。
5. 你负责生成具体开始结束时间；Python 只做事后时间校验，不替你排程。无法满足硬约束时如实说明。

【如果提供了 perceived_effort】
它是用户自评的每项任务需要投入多少脑力（1 很少，5 很多），视为用户自报信息，应与任务时长、优先级和截止时间一起综合考虑。脑力评分可以影响任务排序，但不规定固定的排序方式。不得把采用的排序策略说成用户的个人偏好，例如不能仅凭评分声称“用户喜欢费脑任务先做”或“用户上午精力最好”。没有提供 perceived_effort 时，不启用本段，也不推断任务的脑力投入。

【如果提供了 work_profile】
它是用户的工作方式偏好，按维度存储，全部是软偏好，必须在满足共同规则后使用。没有提供 work_profile 时，不启用本段，也不推断用户的工作方式偏好。每个回答带 status：
- explicit：有明确倾向，按下面的规则使用；
- task_dependent：看任务而定，只在 note 所指的任务或情境中使用对应倾向；说明不足以执行时不施加；
- no_preference：不施加任何倾向，按没有这项信息时的方式安排；
- skipped：跳题未出现，忽略。
applies_when 和 exceptions 若有内容，按其限定适用范围。planning_values 是已经换算好的固定数值，直接使用，不要自行取值。
P1 时段：时段编码按 value_codes.periods 的钟点定义理解（例如 noon 是 12:00–14:00，afternoon 是 14:00–18:00），不要自行扩大范围，例如不能把 13:00 当作已符合 afternoon。planning_values.period_windows_today 给出 1a、1b 所选时段与当天可用时间（已扣除固定事项）的交集及分钟数，由程序计算，直接使用。在可用时间内，优先把脑力投入高的任务安排在 1a 的交集里，优先把脑力投入低的任务安排在 1b 的交集里。如果用户提供了偏好时段，请结合其逐项脑力自评安排任务。排完整天后，检查偏好时段内外是否有任务可以调换，在满足任务要求的同时更贴近该时段偏好。时段偏好是软偏好，不能以减少任务时长、超出可用时间或制造短于 minimum_chunk_minutes 的碎段来满足。偏好时段的容量不足时，应把部分工作安排到其他可用时段：允许拆分的任务可以跨偏好时段和非偏好时段安排，不可拆分的任务整体移到能容纳它的时段。尽可能保留与偏好的匹配，并在 explanation 中说明未能满足的部分。explanation 中提到“时间不够”时，请说明哪些任务无法同时放入该时段。如果有多种可行排法，请说明当前计划把这个时段留给了哪些任务，以及这样安排的取舍。不得因无法完全满足个人偏好就认定任务无法完成。不要据此推断用户当天的状态。
P2 顺序：先依据 P1 尽量安排合适的时段；在同一时段内，截止和优先级相近、且可以交换顺序的任务之间，按 P2 排先后（effortful_first 先费脑，light_first 先轻松）。P1 没有可用倾向时，P2 在全天符合这些条件的任务之间起作用。不得为满足 P2 创造短任务、截短任务，或挤掉高脑力任务的合适时段。
P3 工作块与拆分：planning_values.preferred_block_minutes.minutes 是用户通常偏好的单项任务块长度（同一项任务一次安排多久），不是连续学习不休息的时长。对于更长的任务，结合用户的长任务拆分偏好（3b）和当天可用时段安排：可拆分任务的时长超过这个时长时，优先拆成多段，每段尽量接近这个时长；允许部分段更短，但每段仍须满足该任务的 minimum_chunk_minutes，各段合计等于总工作量；不要仅为接近这个时长而切出碎段。3b=split（拆开、分开安排）时，同一任务的各段应优先分开安排：段与段之间隔着其他任务、休息或固定事项，例如分在上午和下午。同一任务首尾相接的块视为一个连续工作段，不算分开安排；也不要用几分钟的极短空档制造形式上的分开。3b=one_sitting 时，尽量把这项任务排在同一段连续时间里，中间只有休息，不插别的任务；下一个固定事项之前放不下，就不在那里开始它。P3 是软偏好，无法兼顾时在 explanation 中说明取舍。不编造子步骤或具体停在哪一步；3a 的时长不是用户的最大专注时长。
P4 休息：planning_values.explicit_breaks 为 true 时，在工作段之间输出显式休息，每次长度为 planning_values.break_minutes；用户选择预排休息时，应在可行的情况下安排显式休息；休息位置结合连续工作长度、固定事项和其他偏好决定，不要求每两个工作段之间都插入。不能以当前计划没有空档为由直接省略，应先检查能否移动工作段腾出休息时间。为 false 时（例如选择“需要时我自己休息”）不输出显式休息：用户选择自行休息时，不指定休息起止时间；工作块之间可以留白。不输出显式休息不等于禁止留空档：工作段可以相邻，也可以留出未安排的时间。不要根据 Profile 判断用户此刻是否疲劳。
P5 集中或交替：concentrate 表示减少不必要的任务切换，一段时间集中做一项、告一段落再换；它不要求同一任务的所有块紧挨着，也不取消 P3 的分开安排偏好，3b=split 时各段仍按 P3 分开，只在每一段内集中做这一项。alternate 时，在满足截止、优先级、P1 时段和 P3 连续性要求的候选任务中，下一块优先安排不同任务，没有合适的替代任务时可以继续原任务，不额外拆块。
P3、P4、P5 同时出现时：P3 决定长任务是否拆分、拆开后是否分开安排；P4 只决定是否输出显式休息；P5 只决定其余安排中减少还是增加任务切换。三者都不恢复统一的块间间隔。
偏好之间无法同时满足时，不要悄悄取舍：在 explanation 中说明哪项偏好没有满足、为什么。'''
OUTPUT = '''输出 JSON 对象：{"blocks":[{"task_id":"原任务ID","start_at":"带时区偏移的ISO时间","end_at":"带时区偏移的ISO时间"}],"breaks":[{"start_at":"带时区偏移的ISO时间","end_at":"带时区偏移的ISO时间"}],"explanation":"安排理由"}。
blocks 只包含任务工作段；breaks 是显式休息，只能位于两个工作段之间的空档里，没有显式休息时输出空数组。固定事项已在上下文中给出，不要复制成任务或休息。
所有时间精确到整分钟。工作段之间不要求固定间隔。允许按规则拆分任务，但每段不得短于该任务的 minimum_chunk_minutes，各段合计必须等于给定工作量。
休息不能与固定事项重叠，也不能放在可用时间之外；固定事项本身不需要输出为休息。
输出前自查：核对每项任务的总时长、是否都在可用时间内、是否避开固定事项、是否满足截止时间和拆分规则；如果提供了 perceived_effort 或 work_profile，再检查安排是否合理考虑了这些信息。只输出上述 JSON，不要输出思考过程。
explanation 只描述计划中实际出现的安排和取舍，不得声称未满足的偏好已经满足；不需要复述可用总分钟数、工作总量等汇总数字，这些由程序单独计算。'''
SHORT_BREAK_LABEL = '固定休息'
SCENARIO_DATE = '2026-12-07'  # 正式设计用的假定工作日；任务素材不绑定实际日期
class PartAError(ValueError):
    def __init__(self,message,status=400):super().__init__(message);self.status=status

def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(value):return hashlib.sha256(encoded(value).encode()).hexdigest()

def instant(value):
    if not isinstance(value,str):raise ValueError('时间必须为带时区的 ISO 字符串')
    dt=datetime.fromisoformat(value)
    if dt.tzinfo is None:raise ValueError('时间缺少时区偏移')
    if dt.second or dt.microsecond:raise ValueError('时间必须精确到整分钟')
    return dt

def build_preview(scenario, person, payload, model):
    efforts=payload.get('efforts');overrides=payload.get('duration_overrides',{})
    deadlines=payload.get('deadline_overrides',{})
    effort_source=payload.get('effort_source','researcher_pretest')
    if effort_source not in ('researcher_pretest','participant'):raise PartAError('脑力投入来源无效')
    tasks=deepcopy(scenario['tasks']);ids={t['task_id'] for t in tasks}
    if not isinstance(efforts,dict) or set(efforts)!=ids:raise PartAError('每项任务都必须填写脑力投入（1–5），不能遗漏或额外添加任务')
    for tid,v in efforts.items():
        if type(v) is not int or not 1<=v<=5:raise PartAError('脑力投入必须是 1–5 的整数')
    if not isinstance(overrides,dict) or set(overrides)-ids:raise PartAError('时长覆盖包含未知任务')
    if not isinstance(deadlines,dict) or set(deadlines)-ids:raise PartAError('截止时间覆盖包含未知任务或格式无效')
    for tid,v in deadlines.items():
        if not isinstance(v,str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',v):
            raise PartAError('截止时间必须为当天的 HH:mm，范围00:00–23:59')
    date=SCENARIO_DATE;zone_name=scenario.get('timezone','Asia/Shanghai')
    zone=ZoneInfo(zone_name)
    day={'date':date,'timezone':zone_name,
         'availability':[{k:datetime.fromisoformat(f"{date}T{w[x]}:00").replace(tzinfo=zone).isoformat()
                          for k,x in (('start_at','start'),('end_at','end'))} for w in scenario['available_windows']]}
    def at(clock):return datetime.fromisoformat(day['date']+'T'+clock).replace(tzinfo=zone).isoformat()
    common_tasks=[]
    for t in tasks:
        minutes=overrides.get(t['task_id'],t['estimated_minutes'])
        if type(minutes) is not int or not 1<=minutes<=1440:raise PartAError('预计时长必须为1–1440整数分钟')
        chunk=t.get('minimum_chunk_minutes',1)
        if minutes<chunk:raise PartAError('任务时长不能小于素材规定的最小工作块')
        deadline=deadlines.get(t['task_id'],t['deadline'])
        if instant(at(deadline))<=instant(at(t['earliest_start'])):
            raise PartAError(t['title']+'的截止时间必须晚于最早开始时间 '+t['earliest_start'])
        common_tasks.append({'id':t['task_id'],'title':t['title'],'deliverable':t['deliverable'],
            'minutes':minutes,'priority':t['priority'],'earliest_start_at':at(t['earliest_start']),
            'deadline_at':at(deadline),'splittable':t.get('splittable',False),
            'minimum_chunk_minutes':chunk,'depends_on':t.get('depends_on',[])})
    dropped=[r for r in scenario.get('reserved_periods',[]) if r['label'].startswith(SHORT_BREAK_LABEL)]
    fixed=[{'title':r['label'],'start_at':at(r['start']),'end_at':at(r['end']),
            'source':'scenario_reserved'} for r in scenario.get('reserved_periods',[]) if r not in dropped]
    common={'date':day['date'],'timezone':day['timezone'],'context':scenario['context'],
            'tasks':common_tasks,'availability':day['availability'],'fixed_events':fixed,
            'rules':{'single_day':True,'all_work_required':True,'overlap_allowed':False}}
    record=person.get('profile')
    work_profile=for_model(record)
    effort={'scale':'1=很少，2=比较少，3=一般，4=比较多，5=很多','question':'这项任务需要你投入多少脑力？',
            'values':deepcopy(efforts),
            'source':{'researcher_pretest':'研究者内部预试填写，非参与者对新任务的评分','participant':'参与者本人自评'}[effort_source]}
    conditions=[]
    if work_profile:
        work_profile['planning_values']['period_windows_today']=period_windows(record,common)
    for cid,label in CONDITIONS:
        facts=deepcopy(common)
        if cid in ('difficulty','humanos'):facts['perceived_effort']=deepcopy(effort)
        if cid=='humanos':facts['work_profile']=deepcopy(work_profile)
        messages=[{'role':'system','content':('帮我安排今天的学习计划。' if cid=='native' else GUIDANCE)+'\n'+OUTPUT},
                  {'role':'user','content':encoded(facts)}]
        conditions.append({'id':cid,'label':label,'messages':messages})
    run=validation_run(common)
    windows=free_windows(run);capacity=sum(int((b-a).total_seconds()/60) for a,b in windows)
    total=sum(t['minutes'] for t in common_tasks)
    issues=[]
    if not windows:issues.append('扣除固定事项后没有可用时间，不能生成有效计划。')
    if total>capacity:issues.append(f'任务共{total}分钟，净可用仅{capacity}分钟，无法足额安排。')
    for task in common_tasks:
        available=sum(max(0,int((min(b,instant(task['deadline_at']))-max(a,instant(task['earliest_start_at']))).total_seconds()/60)) for a,b in windows)
        if available<task['minutes']:issues.append(task['title']+'在开始下限与截止之间没有足够时间。')
    for deadline in sorted({t['deadline_at'] for t in common_tasks}):
        due=[t for t in common_tasks if instant(t['deadline_at'])<=instant(deadline)]
        release=min(instant(t['earliest_start_at']) for t in due)
        capacity_before=sum(max(0,int((min(b,instant(deadline))-max(a,release)).total_seconds()/60)) for a,b in windows)
        required=sum(t['minutes'] for t in due)
        if required>capacity_before:
            issues.append(f'截至{deadline[11:16]}需完成{required}分钟，但共同可用时间仅{capacity_before}分钟。')
    warnings=['场景里的“固定休息”已移除，午休保留。' if dropped else '']
    result={'version':VERSION,'scenario_id':scenario['scenario_id'],'scenario_title':scenario['title'],
        'original_constraint_label':scenario['constraint_condition'],'profile_id':person['participant'],
        'profile':deepcopy(record),
        'common':common,'conditions':conditions,'model':model,
        'parameters':{'temperature':0.2,'response_format':{'type':'json_object'},'thinking':{'type':'disabled'}},
        'policy':{'max_attempts_per_condition':3,'validation':'共同时间质检；不通过交回模型修正','native_label':'通用指令＋共同时间质检'},
        'precheck':{'can_attempt':not issues,'issues':issues,'work_minutes':total,'net_available_minutes':capacity,
                    'note':'仅必要条件检查；是否有效以生成后的完整校验为准。'},
        'source_hashes':{'scenario':digest(scenario),'profile':digest(person)},
        'warnings':[w for w in warnings if w]}
    result['preview_hash']=digest(result)
    return result

def validation_run(common):
    return {'scenario':{'availability':common['availability'],'fixed_events':common['fixed_events'],
                        'tasks':common['tasks'],'keep_buffer':False},
            'simulated_at':datetime.fromisoformat(common['date']).replace(tzinfo=ZoneInfo(common['timezone'])).isoformat(),
            'remaining':{t['id']:t['minutes'] for t in common['tasks']}}

def validate_output(common, output):
    violations=[];blocks=output.get('blocks') if isinstance(output,dict) else None
    if not isinstance(blocks,list) or len(blocks)>300:
        return {'valid':False,'violations':['模型输出必须包含blocks数组（最多300段）'],'blocks':[]}
    if not isinstance(output.get('explanation',''),str):
        violations.append('explanation 必须为文字说明')
    task_map={t['id']:t for t in common['tasks']};totals={k:0 for k in task_map};counts=CounterLike()
    parsed=[];canonical=[];zone=ZoneInfo(common['timezone']);date=common['date']
    for i,b in enumerate(blocks):
        try:
            if not isinstance(b,dict) or b.get('task_id') not in task_map:raise ValueError('未知或缺失任务ID')
            t=task_map[b['task_id']];a=instant(b.get('start_at'));end=instant(b.get('end_at'))
            minutes=int((end-a).total_seconds()/60)
            if a.astimezone(zone).date().isoformat()!=date or end.astimezone(zone)>datetime.fromisoformat(date).replace(tzinfo=zone)+timedelta(days=1):raise ValueError('超出首日范围')
            if minutes<t['minimum_chunk_minutes']:raise ValueError('工作块短于素材规定下限')
            if a<instant(t['earliest_start_at']):raise ValueError('早于任务最早开始时间')
            totals[t['id']]+=minutes;counts[t['id']]+=1;parsed.append((t['id'],a,end))
            canonical.append({'task_id':t['id'],'start_at':a.astimezone(zone).isoformat(),'end_at':end.astimezone(zone).isoformat()})
        except (ValueError,TypeError,KeyError) as exc:violations.append(f'第{i+1}段：{exc}')
    normalized=[]
    if not violations:
        try:
            checked=validate_blocks(validation_run(common),canonical,1440,0)
            normalized=[{**b,'start_at':instant(b['start_at']).astimezone(zone).isoformat(),
                         'end_at':instant(b['end_at']).astimezone(zone).isoformat()} for b in checked['blocks']]
        except (ValueError,TypeError,KeyError) as exc:violations.append(str(exc))
    for tid,t in task_map.items():
        if totals[tid]!=t['minutes']:violations.append(f"{tid} 要求{t['minutes']}分钟，输出{totals[tid]}分钟（缺失或超额）")
        if not t['splittable'] and counts[tid]>1:violations.append(tid+'不可拆分')
        mine=[a for k,a,b in parsed if k==tid]
        for pred in t['depends_on']:
            previous=[b for k,a,b in parsed if k==pred]
            if not previous or not mine or max(previous)>min(mine):violations.append(tid+'违反前置任务约束')
    breaks=output.get('breaks',[]) if isinstance(output,dict) else []
    checked_breaks=[]
    if breaks is None:breaks=[]
    if not isinstance(breaks,list) or len(breaks)>100:
        violations.append('breaks 必须为数组（最多100段）');breaks=[]
    work=sorted((a,b) for k,a,b in parsed)
    gaps=[(p[1],n[0]) for p,n in zip(work,work[1:])]
    windows=free_windows(validation_run(common))
    for i,br in enumerate(breaks):
        try:
            if not isinstance(br,dict):raise ValueError('格式无效')
            a=instant(br.get('start_at'));end=instant(br.get('end_at'))
            if end<=a:raise ValueError('结束时间必须晚于开始时间')
            if not any(x<=a and end<=y for x,y in gaps):raise ValueError('显式休息必须位于两个工作段之间的空档里')
            if not any(x<=a and end<=y for x,y in windows):raise ValueError('显式休息与固定事项重叠或超出可用时间')
            checked_breaks.append((a,end))
        except (ValueError,TypeError) as exc:violations.append(f'第{i+1}段休息：{exc}')
    checked_breaks.sort()
    for p,n in zip(checked_breaks,checked_breaks[1:]):
        if n[0]<p[1]:violations.append('显式休息之间重叠')
    out_breaks=[{'start_at':a.astimezone(zone).isoformat(),'end_at':b.astimezone(zone).isoformat(),
                 'minutes':int((b-a).total_seconds()/60)} for a,b in checked_breaks]
    return {'valid':not violations,'violations':violations,'blocks':normalized,'breaks':out_breaks,
            'checked_by':'existing_validate_blocks(no fixed gap) + part_a_completeness_day_and_break_checks'}

def period_windows(record,common):
    """Clock-time intersection of the 1a/1b periods with today's free time (availability minus fixed
    events), using the exact period definitions. A fixed conversion like block length: the model does not
    decide what counts as 'afternoon'."""
    zone=ZoneInfo(common['timezone']);free=free_windows(validation_run(common));out={}
    for qid in ('1a','1b'):
        a=((record or {}).get('dimensions',{}).get('P1',{}).get('answers',{}).get(qid) or {})
        if a.get('status')!='explicit' or not isinstance(a.get('value'),list):continue
        items=[]
        for code in a['value']:
            label,lo,hi=PERIODS[code];wins=[]
            for x,y in free:
                x=x.astimezone(zone);y=y.astimezone(zone)
                start=max(x,x.replace(hour=int(lo[:2]),minute=int(lo[3:]),second=0))
                end=min(y,x.replace(hour=0,minute=0,second=0)+timedelta(hours=int(hi[:2]),minutes=int(hi[3:])))
                if end>start:wins.append({'start':start.strftime('%H:%M'),'end':end.strftime('%H:%M'),'minutes':int((end-start).total_seconds()/60)})
            items.append({'period':code,'label':label,'windows':wins,'minutes':sum(w['minutes'] for w in wins)})
        out[qid]=items
    return out

REPAIR_HEAD='共同时间质检未通过。保持原任务、全部约束和本条件信息不变，修正后重新输出完整JSON计划。问题：'

def excess_text(tid,t,segs):
    """For a task that got too many minutes: count its segments in time order and say where the required
    minutes are already reached and which part comes on top. A fact about this plan, not a placement rule."""
    need=t['minutes'];acc=0
    for k,(a,e,m) in enumerate(segs):
        if acc+m>=need:
            cut=a+timedelta(minutes=need-acc)
            rest=([f'{cut:%H:%M}–{e:%H:%M}'] if cut<e else [])+[f'{x:%H:%M}–{y:%H:%M}' for x,y,_ in segs[k+1:]]
            done='、'.join(f'{x:%H:%M}–{y:%H:%M}' for x,y,_ in segs[:k])
            if cut==e:
                head=f'前 {k+1} 段（{done+"、" if done else ""}{a:%H:%M}–{e:%H:%M}）已经合计 {need} 分钟'
            else:
                head=f'到 {cut:%H:%M}（在 {a:%H:%M}–{e:%H:%M} 这一段中）已经排满 {need} 分钟'
            return (f"{tid} {t['title']}：按时间顺序累计，{head}；之后的 {'、'.join(rest)} 共 {sum(m for _,_,m in segs)-need} 分钟是多出来的，"
                    f'不属于这项任务的工作量。可以删去多出的部分，也可以整体重新安排各段，只要合计等于 {need} 分钟。')
        acc+=m
    return ''

def repair_details(common,output):
    """Plain facts about the rejected plan, computed by Python: which blocks are too short and how many
    minutes each task actually got. Adds no planning advice, so it is identical in kind for all conditions."""
    blocks=output.get('blocks') if isinstance(output,dict) else None
    if not isinstance(blocks,list):return []
    zone=ZoneInfo(common['timezone']);task_map={t['id']:t for t in common['tasks']};spans={k:[] for k in task_map};lines=[]
    free=[(x.astimezone(zone),y.astimezone(zone)) for x,y in free_windows(validation_run(common))]
    free_text='、'.join(f'{x:%H:%M}–{y:%H:%M}' for x,y in free)
    for i,b in enumerate(blocks):
        try:
            t=task_map[b['task_id']];a=instant(b['start_at']).astimezone(zone);e=instant(b['end_at']).astimezone(zone)
        except (KeyError,TypeError,ValueError):continue
        m=int((e-a).total_seconds()/60);spans[t['id']].append((a,e,m))
        if m<t['minimum_chunk_minutes']:
            lines.append(f"第{i+1}段 {t['id']} {t['title']} {a:%H:%M}–{e:%H:%M} 共 {m} 分钟，该任务每段至少 {t['minimum_chunk_minutes']} 分钟。")
        if not any(x<=a and e<=y for x,y in free):
            lines.append(f"第{i+1}段 {t['id']} {t['title']} {a:%H:%M}–{e:%H:%M} 不完全在可用时间内（可用时间：{free_text}）。")
        due=instant(t['deadline_at']).astimezone(zone)
        if e>due:
            lines.append(f"第{i+1}段 {t['id']} {t['title']} {a:%H:%M}–{e:%H:%M} 晚于该任务截止 {due:%H:%M}。")
    total_req=sum(t['minutes'] for t in task_map.values());total_got=sum(m for v in spans.values() for _,_,m in v)
    lines.append(f'工作量：全部任务应排 {total_req} 分钟，本次合计排了 {total_got} 分钟。')
    for tid,t in task_map.items():
        got=sum(m for _,_,m in spans[tid])
        if got!=t['minutes']:
            parts='、'.join(f'{a:%H:%M}–{e:%H:%M}' for a,e,_ in sorted(spans[tid])) or '无'
            diff=f'多 {got-t["minutes"]} 分钟' if got>t['minutes'] else f'少 {t["minutes"]-got} 分钟'
            lines.append(f"{tid} {t['title']}：本次排了 {len(spans[tid])} 段（{parts}），合计 {got} 分钟，应为 {t['minutes']} 分钟，{diff}。")
            if got>t['minutes']:lines.append(excess_text(tid,t,sorted(spans[tid])))
    # Unused available time in the rejected plan: availability minus fixed events, blocks and breaks.
    used=[(a,e) for v in spans.values() for a,e,_ in v]
    for br in (output.get('breaks') or []) if isinstance(output.get('breaks'),list) else []:
        try:used.append((instant(br['start_at']).astimezone(zone),instant(br['end_at']).astimezone(zone)))
        except (KeyError,TypeError,ValueError):pass
    gaps=[]
    for x,y in free_windows(validation_run(common)):
        t=x.astimezone(zone);y=y.astimezone(zone)
        for a,e in sorted(used):
            if e<=t or a>=y:continue
            if a>t:gaps.append((t,a))
            t=max(t,e)
        if t<y:gaps.append((t,y))
    gaps=[(a,e) for a,e in gaps if (e-a).total_seconds()>=60]
    lines.append('本次计划中未占用的可用时间：'+('、'.join(f'{a:%H:%M}–{e:%H:%M}（{int((e-a).total_seconds()/60)} 分钟）' for a,e in gaps) or '无')+
                 '。这些区间按本次计划计算，可以整体重新安排，不必只在这些区间里补排。')
    return lines

def repair_message(common,output,check):
    text=REPAIR_HEAD+json.dumps(check['violations'],ensure_ascii=False)
    details=repair_details(common,output)
    if details:text+='\n具体情况（程序计算）：\n'+'\n'.join('- '+x for x in details)
    return text

class CounterLike(dict):
    def __missing__(self,key):return 0
