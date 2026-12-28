"""Independent, persistent internal comparisons. No writes to participant calendars."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import json
import re
import sqlite3
import threading
import uuid

from .profile_match import profile_match, describe as describe_match
from .planning import PartAError, build_preview, encoded, digest, validate_output, repair_message
from .profile_schema import ProfileError, build_profile, questionnaire, answer_text, QUESTIONS


def now():
    return datetime.now(timezone.utc).isoformat()


class PartAService:
    def __init__(self, materials, database, model, complete):
        self.materials = Path(materials)
        self.database = Path(database)
        self.model = model
        self.complete = complete
        self.record_root = self.materials / '参与者记录'
        self.lock = threading.RLock()
        # All researchers share one owner key, so every researcher sees every run, including participant runs.
        self.owner = 'research'
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='part-a')
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS parta_runs (id TEXT PRIMARY KEY, actor TEXT NOT NULL, request_id TEXT NOT NULL, input_hash TEXT NOT NULL, created_at TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(actor, request_id))')
            for rid, body in db.execute('SELECT id,body FROM parta_runs').fetchall():
                run = json.loads(body)
                if run['status'] in ('queued', 'running'):
                    run['status'] = 'interrupted'
                    for c in run['results']:
                        if c['status'] in ('queued', 'running'):
                            c['status'] = 'interrupted'
                            c['error'] = '服务重启中断；已有尝试保留，未自动重跑。'
                    db.execute('UPDATE parta_runs SET body=? WHERE id=?', (encoded(run), rid))

    def db(self):
        return closing(sqlite3.connect(self.database, timeout=15))

    def catalog(self):
        try:
            scenarios = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((self.materials/'任务素材/改编场景').glob('*.json'))]
            if not scenarios:
                raise ValueError('empty')
        except (OSError, ValueError):
            raise PartAError('任务素材不可用，请检查素材目录。', 503)
        scenarios = [s for s in scenarios if s['scenario_id'] in self.ACTIVE_SCENARIOS]
        return {'scenarios': scenarios, 'model': self.model, 'questionnaire': questionnaire()}

    def preview(self, payload):
        scenario = next((s for s in self.catalog()['scenarios'] if s['scenario_id'] == payload.get('scenario_id')), None)
        if not scenario:
            raise PartAError('请选择任务素材')
        pid = payload.get('profile_id')
        if not isinstance(pid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', pid):
            raise PartAError('请填写参与者编号（字母、数字、短横线，最多 40 位）')
        try:
            record = build_profile(payload.get('profile'))
        except ProfileError as exc:
            raise PartAError(f'Profile 填写不完整：{exc}')
        self.check_background(payload.get('background'))
        self.check_timing(payload.get('timing'))
        return build_preview(scenario, {'participant': pid, 'profile': record}, payload, self.model)

    BG_STAGES = ('本科生', '硕士研究生', '博士研究生', '其他')
    BG_FREQ = ('从不', '很少', '有时', '经常', '几乎每天')
    BG_METHODS = ('脑中安排', '纸笔', '待办清单', '日历', 'AI 工具', '其他')
    BG_NONE = '不做计划'

    def check_background(self, bg):
        """Background describes the sample only. It is stored with the record and never sent to the model."""
        if bg is None:
            return
        if not isinstance(bg, dict) or set(bg) - {'stage', 'major', 'frequency', 'methods'}:
            raise PartAError('背景信息格式无效')
        major = bg.get('major')
        methods = bg.get('methods')
        if bg.get('stage') not in self.BG_STAGES or bg.get('frequency') not in self.BG_FREQ:
            raise PartAError('请选择学历阶段和做计划的频率')
        if not isinstance(major, str) or not major.strip() or len(major) > 80:
            raise PartAError('请填写专业方向（80 字以内）')
        if (not isinstance(methods, list) or not methods or len(set(methods)) != len(methods)
                or (self.BG_NONE in methods and len(methods) > 1)
                or any(m not in self.BG_METHODS + (self.BG_NONE,) for m in methods)):
            raise PartAError('请选择做计划的方式；“不做计划”不能和其他方式同时选')

    def get(self, actor, rid):
        with self.db() as db:
            row = db.execute('SELECT body FROM parta_runs WHERE id=? AND actor=?', (rid, actor)).fetchone()
        if not row:
            raise PartAError('运行记录不存在或无权查看', 404)
        return json.loads(row[0])

    def list(self, actor):
        with self.db() as db:
            rows = db.execute('SELECT body FROM parta_runs WHERE actor=? ORDER BY created_at DESC LIMIT 100', (actor,)).fetchall()
        out = []
        for r in map(lambda x: json.loads(x[0]), rows):
            item = {k: r[k] for k in ('id', 'created_at', 'status', 'scenario_id', 'profile_id')}
            item['evaluation_status'] = (r.get('evaluation') or {}).get('status')
            out.append(item)
        return out

    def start(self, actor, payload):
        request_id = payload.get('request_id', '')
        if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', request_id):
            raise PartAError('request_id 必须为8–80位字母数字或短横线')
        input_hash = digest(payload)
        with self.lock:
            with self.db() as db:
                existing = db.execute('SELECT id,input_hash FROM parta_runs WHERE actor=? AND request_id=?', (actor, request_id)).fetchone()
            if existing:
                if existing[1] != input_hash:
                    raise PartAError('同一 request_id 不可用于不同输入', 409)
                return self.get(actor, existing[0])
            preview = self.preview(payload)
            if payload.get('preview_hash') != preview['preview_hash']:
                raise PartAError('输入或素材已变化，请重新预览提示词', 409)
            if not preview['precheck']['can_attempt']:
                raise PartAError('共同时间预检不通过：'+'；'.join(preview['precheck']['issues']), 422)
            with self.db() as db:
                active = sum(json.loads(x[0])['status'] in ('queued', 'running') for x in db.execute('SELECT body FROM parta_runs'))
            if active >= 2:
                raise PartAError('已有两组比较运行中，请等待完成后再试', 429)
            rid = str(uuid.uuid4())
            run = {'id': rid, 'created_at': now(), 'status': 'running', 'scenario_id': preview['scenario_id'],
                   'profile_id': preview['profile_id'], 'input': deepcopy(payload), 'preview': preview,
                   'results': [{'id': c['id'], 'label': c['label'], 'status': 'queued', 'attempts': []} for c in preview['conditions']]}
            with self.db() as db, db:
                db.execute('INSERT INTO parta_runs VALUES (?,?,?,?,?,?)', (rid, actor, request_id, input_hash, run['created_at'], encoded(run)))
            for c in preview['conditions']:
                self.pool.submit(self.generate, actor, rid, deepcopy(preview), c)
            return run

    @staticmethod
    def check_timing(timing):
        """Optional browser timestamps for when the participant started and finished the Profile.
        Stored with the run for describing the session; never sent to the model."""
        if timing is None:
            return
        if not isinstance(timing, dict) or set(timing) - {'profile_started_at', 'profile_finished_at'}:
            raise PartAError('计时信息格式无效')
        for v in timing.values():
            try:
                if not isinstance(v, str) or len(v) > 40:
                    raise ValueError
                datetime.fromisoformat(v.replace('Z', '+00:00'))
            except ValueError:
                raise PartAError('计时信息格式无效')

    def regenerate(self, actor, rid, cid):
        """Run failed conditions again with fresh attempts; the other conditions' plans stay as they are.
        cid is one condition id, or 'failed' for every condition that did not pass. Only allowed before
        evaluation starts, so a participant never sees a plan change."""
        with self.lock:
            run = self.get(actor, rid)
            if run.get('evaluation'):
                raise PartAError('评估已经开始，计划已固定，不能重新生成', 409)
            if run['status'] in ('queued', 'running'):
                raise PartAError('还有条件在生成中，请等待完成', 409)
            failed = [x for x in run['results'] if x['status'] in ('invalid', 'error')]
            targets = failed if cid == 'failed' else [x for x in failed if x['id'] == cid]
            if not targets:
                raise PartAError('只有未通过的条件可以重新生成', 409)
            # Pilot rule: every condition has the same generation and repair budget; once it is used up, a
            # failed condition may be restarted at most once, and only because hard constraints failed.
            if any(len(x.get('previous_rounds', [])) >= self.MAX_RESTARTS for x in targets):
                raise PartAError(f'按预先规定，每个条件最多重新启动 {self.MAX_RESTARTS} 次；这个条件已经重新启动过', 409)
            with self.db() as db:
                active = sum(json.loads(x[0])['status'] in ('queued', 'running') for x in db.execute('SELECT body FROM parta_runs'))
            if active >= 2:
                raise PartAError('已有两组比较运行中，请等待完成后再试', 429)
            for c in targets:
                c.setdefault('first_round_status', c['status'])
                c.setdefault('previous_rounds', []).append({'attempts': c['attempts'], 'status': c['status'],
                                                            'error': c.get('error'), 'ended_at': now()})
                c.update(status='queued', attempts=[])
                c.pop('error', None)
                run.setdefault('regenerations', []).append({'condition': c['id'], 'at': now()})
            run['status'] = 'running'
            self._save(run)
            for c in targets:
                condition = next(x for x in run['preview']['conditions'] if x['id'] == c['id'])
                self.pool.submit(self.generate, actor, rid, deepcopy(run['preview']), deepcopy(condition))
            return run

    def update(self, actor, rid, cid, **changes):
        with self.lock:
            run = self.get(actor, rid)
            c = next(x for x in run['results'] if x['id'] == cid)
            c.update(changes)
            statuses = [x['status'] for x in run['results']]
            if all(s not in ('queued', 'running') for s in statuses):
                run['status'] = 'completed' if all(s == 'valid' for s in statuses) else 'completed_with_errors'
                run['finished_at'] = now()
                self.write_record(run)
            with self.db() as db, db:
                db.execute('UPDATE parta_runs SET body=? WHERE id=?', (encoded(run), rid))

    MAX_RESTARTS = 2
    MIN_REASON = 10  # minimum characters (spaces not counted) in the reason for the chosen plan
    # The study uses the simulated study day: same tasks, two time situations (D1-A ample, D1-R restricted).
    # The S1 to S3 files stay on disk for reference and for older records.
    ACTIVE_SCENARIOS = ('D1-A', 'D1-R')
    SCENARIO_LABELS = {'S1-L': 'S1 宽松', 'S1-T': 'S1 紧张', 'D1-A': '时间充足', 'D1-R': '时间受限'}
    EFFORT = {1: '很少', 2: '比较少', 3: '一般', 4: '比较多', 5: '很多'}
    LETTERS = ('A', 'B', 'C', 'D')
    # Williams Latin square over (native, task, difficulty, humanos): each condition appears once per
    # position, and each ordered pair of neighbours appears once across the four rows.
    ORDERS = (('native', 'task', 'humanos', 'difficulty'), ('task', 'difficulty', 'native', 'humanos'),
              ('difficulty', 'humanos', 'task', 'native'), ('humanos', 'native', 'difficulty', 'task'))
    OVERALL = ('fit', 'exec')
    DIMS = ('P1', 'P2', 'P3', 'P4', 'P5')
    ITEM_LABELS = {'fit': '整体契合度', 'exec': '感知可执行性', 'P1': 'P1 工作时段', 'P2': 'P2 任务顺序',
                   'P3': 'P3 工作块', 'P4': 'P4 休息安排', 'P5': 'P5 集中或交替'}
    FIT_SCALE = {1: '完全不符合', 2: '大部分不符合', 3: '部分符合', 4: '大部分符合', 5: '完全符合'}
    EXEC_SCALE = {1: '完全无法照着执行', 2: '大部分无法照着执行', 3: '部分可以照着执行',
                  4: '大部分可以照着执行', 5: '完全可以照着执行'}
    CHOICE_DIMS = {'P1': 'P1 工作时段', 'P2': 'P2 任务顺序', 'P3': 'P3 工作块', 'P4': 'P4 休息安排',
                   'P5': 'P5 集中或交替', 'other': '其他', 'none': '没有特别突出的因素'}

    def _save(self, run):
        with self.db() as db, db:
            db.execute('UPDATE parta_runs SET body=? WHERE id=?', (encoded(run), run['id']))
        self.write_record(run)

    def start_evaluation(self, actor, rid):
        with self.lock:
            run = self.get(actor, rid)
            if run.get('evaluation'):
                return self.participant_view(actor, rid)
            if run['status'] != 'completed':
                raise PartAError('四份计划没有全部通过校验，不能开始评估。请研究者处理后重新生成。', 409)
            with self.db() as db:
                started = sum(1 for (b,) in db.execute('SELECT body FROM parta_runs') if json.loads(b).get('evaluation'))
            index = started % len(self.ORDERS)
            run['evaluation'] = {'status': 'draft', 'order_index': index,
                                 'mapping': dict(zip(self.LETTERS, self.ORDERS[index])),
                                 'started_at': now(), 'updated_at': now(), 'submitted_at': None, 'step': 0,
                                 'ratings': {}, 'choice': None, 'choice_dims': [], 'choice_reason': '', 'feedback': '',
                                 'page_log': [{'page': 0, 'entered_at': now(), 'left_at': None}]}
            self._save(run)
        return self.participant_view(actor, rid)

    def participant_view(self, actor, rid):
        """Only what a participant may see: neutral letters, plans, task conditions. No labels or reasons."""
        run = self.get(actor, rid)
        ev = run.get('evaluation')
        if not ev:
            raise PartAError('这条记录还没有开始评估', 404)
        common = run['preview']['common']
        by_id = {r['id']: r for r in run['results']}
        plans = []
        for letter in self.LETTERS:
            fin = by_id[ev['mapping'][letter]]['final']
            plans.append({'letter': letter,
                          'blocks': [{k: b[k] for k in ('title', 'start_at', 'end_at', 'minutes')} for b in fin['blocks']],
                          'breaks': [{k: b[k] for k in ('start_at', 'end_at', 'minutes')} for b in fin.get('breaks', [])]})
        return {'run_id': rid, 'participant': run['profile_id'], 'scenario_title': run['preview']['scenario_title'],
                'timezone': common['timezone'], 'availability': common['availability'],
                'fixed_events': [{k: e[k] for k in ('title', 'start_at', 'end_at')} for e in common['fixed_events']],
                'tasks': [{k: t[k] for k in ('title', 'deliverable', 'minutes', 'priority', 'deadline_at')} for t in common['tasks']],
                'plans': plans,
                'evaluation': {k: ev[k] for k in ('status', 'step', 'ratings', 'choice', 'choice_dims', 'choice_reason',
                                                   'feedback', 'submitted_at')}}

    def _text(self, value, limit=4000):
        if value is None:
            return ''
        if not isinstance(value, str):
            raise PartAError('文本格式无效')
        return value.strip()[:limit]

    def save_evaluation(self, actor, rid, payload, submit=False):
        with self.lock:
            run = self.get(actor, rid)
            ev = run.get('evaluation')
            if not ev:
                raise PartAError('这条记录还没有开始评估', 404)
            if ev['status'] == 'submitted':
                raise PartAError('评估已经提交，不能再修改。', 409)
            ratings = payload.get('ratings', ev['ratings'])
            if not isinstance(ratings, dict) or set(ratings) - set(self.LETTERS):
                raise PartAError('评分格式无效')
            clean = {}
            for letter, items in ratings.items():
                if not isinstance(items, dict) or set(items) - set(self.OVERALL + self.DIMS):
                    raise PartAError('评分题目无效')
                # "Cannot judge" was removed on 2026-12-02. An old 'na' still in a draft counts as unanswered,
                # so the participant has to give a score before submitting; submitted records keep theirs.
                items = {k: v for k, v in items.items() if v != 'na'}
                for key, v in items.items():
                    if not (type(v) is int and 1 <= v <= 5):
                        raise PartAError('评分必须是 1 到 5')
                clean[letter] = dict(items)
            choice = payload.get('choice', ev['choice'])
            if choice not in (None,) + self.LETTERS + ('none',):
                raise PartAError('方案选择无效')
            dims = payload.get('choice_dims', ev['choice_dims'])
            if not isinstance(dims, list) or len(dims) > 2 or any(d not in self.CHOICE_DIMS for d in dims) or len(set(dims)) != len(dims):
                raise PartAError('影响选择的因素最多选两项')
            step = payload.get('step', ev['step'])
            if type(step) is not int or not 0 <= step <= 5:
                raise PartAError('步骤无效')
            # Page timing is taken on the server when the page number changes, so it does not rely on the browser clock.
            log = ev.setdefault('page_log', [])
            if step != ev['step']:
                if log and not log[-1]['left_at']:
                    log[-1]['left_at'] = now()
                log.append({'page': step, 'entered_at': now(), 'left_at': None})
            ev.update(ratings=clean, choice=choice, choice_dims=dims, step=step,
                      choice_reason=self._text(payload.get('choice_reason', ev['choice_reason'])),
                      feedback=self._text(payload.get('feedback', ev['feedback'])), updated_at=now())
            if submit:
                missing = [f'{l} {self.ITEM_LABELS[k]}' for l in self.LETTERS for k in self.OVERALL + self.DIMS
                           if k not in clean.get(l, {})]
                if missing:
                    raise PartAError('还有题目没有回答：' + '、'.join(missing[:6]))
                if choice is None or not ev['choice_reason']:
                    raise PartAError('请选择最愿意采用的方案，并填写原因。')
                if len(''.join(ev['choice_reason'].split())) < self.MIN_REASON:
                    raise PartAError(f'选择原因请至少写 {self.MIN_REASON} 个字。')
                if log and not log[-1]['left_at']:
                    log[-1]['left_at'] = now()
                ev.update(status='submitted', submitted_at=now(), step=5)
            self._save(run)
        return self.participant_view(actor, rid)

    def save_notes(self, actor, rid, payload, researcher=None):
        with self.lock:
            run = self.get(actor, rid)
            regenerated = payload.get('regenerated', False)
            if not isinstance(regenerated, bool):
                raise PartAError('是否重新生成必须是是或否')
            run['researcher_notes'] = {'interview': self._text(payload.get('interview'), 20000),
                                       'issues': self._text(payload.get('issues'), 8000),
                                       'regenerated': regenerated,
                                       'regenerate_reason': self._text(payload.get('regenerate_reason'), 4000),
                                       'by': researcher, 'updated_at': now()}
            self._save(run)
            return run

    @staticmethod
    def _totals_line(pv):
        # Totals are computed by Python, never taken from the model's explanation.
        pc = pv.get('precheck') or {}
        work, net = pc.get('work_minutes'), pc.get('net_available_minutes')
        if work is None or net is None:
            return '汇总（程序计算）：无'
        return f'汇总（程序计算）：任务共 {work} 分钟，扣除固定事项后可用 {net} 分钟，余量 {net - work} 分钟'

    def write_record(self, run):
        """One Markdown file per generation (four conditions together), updated whenever the record changes."""
        try:
            (self.record_root / run['profile_id']).mkdir(parents=True, exist_ok=True)
            stamp = run['created_at'][:16].replace(':', '').replace('-', '').replace('T', '_')
            path = self.record_root / run['profile_id'] / f'{run["profile_id"]}_{run["scenario_id"]}_{stamp}_{run["id"][:8]}.md'
            path.write_text(self.record_markdown(run), encoding='utf-8')
        except Exception:
            pass  # The Markdown file is a readable copy; the database stays the source of truth.

    def record_markdown(self, run):
        pv = run['preview']
        common = pv['common']
        hm = lambda x: x[11:16]
        label = {r['id']: r['label'] for r in run['results']}
        constraint = pv.get('original_constraint_label', '')
        req = next((a.get('request') for r in run['results'] for a in r['attempts'] if a.get('request')), None)
        params = {k: v for k, v in (req or pv.get('parameters', {})).items() if k not in ('messages', 'model')}
        L = [f'# {run["profile_id"]} {run["scenario_id"]} {pv["scenario_title"]}（{constraint}）', '',
             '## 1 基本信息', '',
             f'- 参与者编号：{run["profile_id"]}',
             f'- 任务集：{run["scenario_id"]} {pv["scenario_title"]}（{constraint}）',
             f'- 生成时间：{run["created_at"][:19].replace("T", " ")} UTC',
             f'- 计划中的时间按任务素材时区 {common["timezone"]} 表示，排程日 {common["date"]}',
             f'- 记录 ID：{run["id"]}',
             f'- 模型：{(req or {}).get("model", pv["model"])}',
             f'- 参数：{json.dumps(params, ensure_ascii=False)}' + ('' if req else '（尚无实际请求，显示的是预设参数）'),
             f'- 提示词版本：{pv.get("version", "")}',
             f'- 记录状态：{run["status"]}', '']
        tm = run['input'].get('timing') or {}
        if tm.get('profile_started_at') and tm.get('profile_finished_at'):
            t0 = datetime.fromisoformat(tm['profile_started_at'].replace('Z', '+00:00'))
            t1 = datetime.fromisoformat(tm['profile_finished_at'].replace('Z', '+00:00'))
            sec = int((t1 - t0).total_seconds())
            L += [f'- Profile 填写：开始 {t0.astimezone(timezone.utc):%H:%M:%S} UTC，完成 {t1.astimezone(timezone.utc):%H:%M:%S} UTC，'
                  f'用时 {sec // 60} 分 {sec % 60} 秒（' + ('服务器时间，从进入 Profile 到提交' if run['input'].get('session') else '浏览器时间') + '；两轮沿用同一次填写）', '']
        ses = run.get('session') or (run['input'].get('session') and {'id': run['input']['session']['id'], 'round': run['input']['session']['round']})
        if ses:
            order = ' → '.join(self.SCENARIO_LABELS.get(x, x) for x in ses.get('order', []))
            L += [f'- 参与者会话：{ses["id"]}；入口 {ses.get("entry", "")}（{order}）；本记录为第 {ses["round"]} 轮；'
                  f'界面语言：{"英文" if ses.get("lang") == "en" else "中文"}（发给模型的提示词和任务素材都是中文）', '']
            att = ses.get('attention')
            if att and att.get('attempts'):
                first = att['attempts'][0]
                L += [f'- 注意力检查（这一轮上午可用时间）：第一次{"答对" if first["correct"] else "答错（选了 " + ("上午不能用" if first["answer"] == "none" else first["answer"]) + "）"}；'
                      f'共作答 {len(att["attempts"])} 次', '']
            if ses.get('skipped_rounds'):
                L += ['- 生成失败、参与者点“继续”跳过的轮次：' + '、'.join(f'第 {x} 轮' for x in ses['skipped_rounds']), '']
        regen = run.get('regenerations') or []
        if regen:
            L += ['- 重新启动：' + '、'.join(f'{label[x["condition"]]}（{x["at"][11:19]} UTC，{"系统自动" if x.get("by") == "auto" else "研究者手动"}）' for x in regen), '']
        bg = run['input'].get('background')
        L += ['### 背景信息（只用于描述样本，不传给排程模型）', '']
        L += ([f'- 学历阶段：{bg["stage"]}', f'- 专业方向：{bg["major"]}', f'- 做学习计划的频率：{bg["frequency"]}',
               f'- 做计划的方式：{"、".join(bg["methods"])}', ''] if bg else ['未填写（研究者工作台生成的记录没有背景信息）', ''])
        L += [
             '## 2 任务与脑力投入', '',
             '| 任务 | 交付物 | 分钟 | 优先级 | 最早开始 | 截止 | 拆分规则 | 脑力投入 |', '|---|---|---|---|---|---|---|---|']
        efforts = run['input'].get('efforts', {})
        for t in common['tasks']:
            e = efforts.get(t['id'])
            split = f'可拆分，每段至少 {t["minimum_chunk_minutes"]} 分钟' if t.get('splittable') else '不可拆分'
            L.append(f'| {t["title"]} | {t["deliverable"]} | {t["minutes"]} | {t["priority"]} | {hm(t["earliest_start_at"])} | '
                     f'{hm(t["deadline_at"])} | {split} | {e} {self.EFFORT.get(e, "")} |')
        L += ['', '可用时间：' + '、'.join(f'{hm(w["start_at"])}–{hm(w["end_at"])}' for w in common['availability']) +
              '；固定事项：' + ('、'.join(f'{e["title"]} {hm(e["start_at"])}–{hm(e["end_at"])}' for e in common['fixed_events']) or '无'),
              '', self._totals_line(pv), '', '## 3 Profile', '']
        profile = pv.get('profile') or {}
        for key, d in profile.get('dimensions', {}).items():
            L += [f'### {key} {d["name"]}', '', f'- 回答状态：{d["status_label"]}', f'- 偏好：{d["preference"] or "无"}',
                  f'- 适用条件：{d["applies_when"] or "无"}', f'- 例外：{d["exceptions"] or "无"}',
                  f'- 用户确认：{"已确认" if d["user_confirmed"] else "未确认"}', '- 原题和原始回答：']
            for qid, a in d['answers'].items():
                L.append(f'  - {qid} {QUESTIONS[qid].split("（只在")[0]} → {answer_text(qid, a)}')
            L.append('')
        L += ['### 实际用于规划的转换值', '', '```json', json.dumps(profile.get('planning_values', {}), ensure_ascii=False, indent=2), '```', '',
              '## 4 四份计划', '']
        for i, r in enumerate(run['results'], 1):
            L += [f'### {i} {r["label"]}', '', f'- 状态：{r["status"]}；生成 {len(r["attempts"])} 次（第 1 次为初次生成，其余为校验未通过后的自动修正）']
            if r.get('first_round_status'):
                L.append(f'- 初次生成结果：{r["first_round_status"]}（未通过）；按预先规定重新启动 {len(r.get("previous_rounds", []))} 次，当前结果为 {r["status"]}。'
                         '初次未通过的记录保留，不被后来的结果覆盖。')
            for k, rd in enumerate(r.get('previous_rounds', []), 1):
                L.append(f'- 重新启动前的第 {k} 轮（{rd["ended_at"][:19].replace("T", " ")} UTC 结束，{len(rd["attempts"])} 次均未通过）：')
                for a in rd['attempts']:
                    v = a.get('validation')
                    L.append(f'  - 第 {a["number"]} 次：' + ('未通过：' + '；'.join(v['violations']) if v else (a.get('error') or a.get('status'))))
            if r.get('previous_rounds'):
                L.append('- 本轮：')
            if r.get('error'):
                L.append(f'- 问题：{r["error"]}')
            for a in r['attempts']:
                v = a.get('validation')
                res = '通过' if v and v['valid'] else ('未通过：' + '；'.join(v['violations']) if v else (a.get('error') or a.get('status')))
                L.append(f'  - 第 {a["number"]} 次：{res}')
            fin = r.get('final')
            if fin:
                rows = [(b['start_at'], f'{hm(b["start_at"])}–{hm(b["end_at"])} {b["title"]}（{b["minutes"]} 分钟）') for b in fin['blocks']]
                rows += [(b['start_at'], f'{hm(b["start_at"])}–{hm(b["end_at"])} 休息（{b["minutes"]} 分钟）') for b in fin.get('breaks', [])]
                rows += [(e['start_at'], f'{hm(e["start_at"])}–{hm(e["end_at"])} {e["title"]}（固定事项）') for e in common['fixed_events']]
                L += ['', '时间表：', *[f'- {x}' for _, x in sorted(rows)]]
            if r.get('explanation'):
                L += ['', f'模型生成说明（不展示给参与者；可能与实际计划不一致，安排事实以时间表和程序核验为准）：{r["explanation"]}']
            if r.get('profile_match'):
                L += ['', f'Profile 匹配记录和程序核验（仅研究者可见，不影响校验和生成）：{describe_match(r["profile_match"])}']
            L.append('')
        L += ['## 5 参与者评价', '']
        ev = run.get('evaluation')
        if not ev:
            L += ['尚未开始评估。', '']
        else:
            st = {'draft': '填写中（未提交）', 'submitted': '已提交'}[ev['status']]
            L += [f'- 状态：{st}', f'- 开始时间：{ev["started_at"][:19].replace("T", " ")} UTC',
                  f'- 提交时间：{ev["submitted_at"][:19].replace("T", " ") + " UTC" if ev["submitted_at"] else "未提交"}',
                  f'- 轮换表第 {ev["order_index"] + 1} 行；展示顺序 A → B → C → D', '',
                  '| 方案 | 真实条件 |', '|---|---|', *[f'| {l} | {label[c]} |' for l, c in ev['mapping'].items()], '',
                  '| 题目 | ' + ' | '.join(self.LETTERS) + ' |', '|---|' + '---|' * 4]
            for key in self.OVERALL + self.DIMS:
                cells = []
                for l in self.LETTERS:
                    v = ev['ratings'].get(l, {}).get(key)
                    cells.append('未答' if v is None else ('无法判断／不适用' if v == 'na' else str(v)))
                L.append(f'| {self.ITEM_LABELS[key]} | ' + ' | '.join(cells) + ' |')
            na = [f'{l} {self.ITEM_LABELS[k]}' for l in self.LETTERS for k, v in ev['ratings'].get(l, {}).items() if v == 'na']
            ch = ev['choice']
            L += ['', '量表：整体契合度和五个维度为 1 完全不符合到 5 完全符合；感知可执行性为 1 完全无法照着执行到 5 完全可以照着执行。', '',
                  f'- 选择“无法判断／不适用”的题：{"、".join(na) or "无"}',
                  '- 最愿意采用的方案：' + ('无明显偏好' if ch == 'none' else (ch + '（' + label[ev['mapping'][ch]] + '）' if ch else '未选择')),
                  f'- 影响选择的因素：{"、".join(self.CHOICE_DIMS[d] for d in ev["choice_dims"]) or "未选择"}',
                  f'- 选择原因：{ev["choice_reason"] or "未填写"}',
                  f'- 开放反馈（想修改的具体安排）：{ev["feedback"] or "未填写"}', '']
            pages = {0: '方案 A', 1: '方案 B', 2: '方案 C', 3: '方案 D', 4: '比较选择'}
            log = ev.get('page_log') or []
            if log:
                L += ['页面停留（服务器时间）：', '', '| 页面 | 进入 | 离开 | 停留 |', '|---|---|---|---|']
                for e in log:
                    stay = '未离开'
                    if e['left_at']:
                        sec = int((datetime.fromisoformat(e['left_at']) - datetime.fromisoformat(e['entered_at'])).total_seconds())
                        stay = f'{sec // 60} 分 {sec % 60} 秒'
                    L.append(f'| {pages.get(e["page"], e["page"])} | {e["entered_at"][11:19]} | {(e["left_at"] or "")[11:19] or "—"} | {stay} |')
                L.append('')
        notes = run.get('researcher_notes') or {}
        ask = self.short_break_plans(run)
        L += ['## 6 研究者记录', '']
        if ask:
            L += ['- 建议追问（P3）：' + '、'.join(ask) + ' 中，同一任务的几段之间只隔着短休息或空档。'
                  '可以问：“这种中间休息几分钟、再继续同一任务的安排，符合你说的‘分开安排’吗？”', '']
        long_runs = self.long_run_plans(run)
        if long_runs:
            L += ['- 建议追问（P4，参与者选了“需要时我自己休息”）：' + '、'.join(long_runs) + ' 中有连续 90 分钟以上没有空档的学习。'
                  '可以问：“像这样连着排 90 分钟，你觉得方便自己决定什么时候休息吗？”', '']
        L += [
              f'- 访谈内容：{notes.get("interview") or "未填写"}',
              f'- 过程问题：{notes.get("issues") or "未填写"}',
              f'- 记录人：{notes.get("by") or "未记录"}',
              f'- 是否重新生成：{"是" if notes.get("regenerated") else "否"}' +
              (f'；原因：{notes.get("regenerate_reason")}' if notes.get('regenerate_reason') else ''), '']
        return '\n'.join(L)

    def short_break_plans(self, run):
        """Plans in which one task is split but its parts are kept apart only by breaks or idle minutes.
        Named by the letter the participant saw when an evaluation exists, otherwise by condition."""
        ev = run.get('evaluation')
        letter = {c: l for l, c in ev['mapping'].items()} if ev else {}
        out = []
        for r in run['results']:
            pm = r.get('profile_match') or {}
            if any(t.get('separation') == 'break_only' for t in pm.get('split_tasks', [])):
                out.append(f'方案 {letter[r["id"]]}（{r["label"]}）' if r['id'] in letter else r['label'])
        return out

    def long_run_plans(self, run):
        """For a participant who said they take breaks themselves: plans with 90 or more minutes of study without
        any gap. Used only for the interview prompt."""
        p4 = ((run['input'].get('profile') or {}).get('answers') or {}).get('4a') or {}
        if not (p4.get('status') == 'explicit' and p4.get('value') == 'self'):
            return []
        ev = run.get('evaluation')
        letter = {c: l for l, c in ev['mapping'].items()} if ev else {}
        out = []
        for r in run['results']:
            longest = ((r.get('profile_match') or {}).get('longest_continuous') or {})
            if longest.get('minutes', 0) >= 90:
                h = lambda x: x[11:16]
                name = f'方案 {letter[r["id"]]}（{r["label"]}）' if r['id'] in letter else r['label']
                out.append(f'{name} {h(longest["start_at"])}–{h(longest["end_at"])}')
        return out

    def generate(self, actor, rid, preview, condition):
        messages = deepcopy(condition['messages'])
        attempts = []
        try:
            self.update(actor, rid, condition['id'], status='running')
            for n in range(1, 4):
                attempt = {'number': n, 'started_at': now(), 'messages': deepcopy(messages), 'status': 'calling'}
                attempts.append(attempt)
                self.update(actor, rid, condition['id'], attempts=attempts)
                response = self.complete(messages)
                attempt.update(response)
                attempt['finished_at'] = now()
                if response.get('error'):
                    attempt['status'] = 'error'
                    self.fail_or_restart(actor, rid, preview, condition, attempts, 'error', response['error'])
                    return
                check = validate_output(preview['common'], response.get('output'))
                attempt.update(validation=check, status='valid' if check['valid'] else 'invalid')
                self.update(actor, rid, condition['id'], attempts=attempts)
                if check['valid']:
                    explanation = response.get('output', {}).get('explanation', '')
                    self.update(actor, rid, condition['id'], status='valid', final=check, explanation=explanation,
                                profile_match=profile_match(preview.get('profile'), check, explanation, preview['common']['fixed_events']))
                    return
                raw_content = response.get('raw_content')
                if isinstance(raw_content, str) and raw_content.strip():
                    messages.append({'role': 'assistant', 'content': raw_content})
                messages += [{'role': 'user', 'content': repair_message(preview['common'], response.get('output'), check)}]
            self.fail_or_restart(actor, rid, preview, condition, attempts, 'invalid', '已用完3次生成，时间校验仍未通过。')
        except Exception:
            # Never expose transport credentials or arbitrary exception text to the UI.
            if attempts and attempts[-1]['status'] == 'calling':
                attempts[-1].update(status='error', finished_at=now())
            self.fail_or_restart(actor, rid, preview, condition, attempts, 'error', '生成过程发生内部错误，已保留此前尝试，请检查后端。')

    def fail_or_restart(self, actor, rid, preview, condition, attempts, status, error):
        """A condition used up its generation budget. Following the pre-set rule, the system restarts it
        automatically (up to MAX_RESTARTS times, the same for all four conditions), with no person involved.
        The first failure is kept and is never overwritten by a later success."""
        with self.lock:
            run = self.get(actor, rid)
            c = next(x for x in run['results'] if x['id'] == condition['id'])
            restart = len(c.get('previous_rounds', [])) < self.MAX_RESTARTS and not run.get('evaluation')
            if restart:
                c.setdefault('first_round_status', status)
                c.setdefault('previous_rounds', []).append({'attempts': attempts, 'status': status, 'error': error, 'ended_at': now()})
                c.update(status='queued', attempts=[])
                c.pop('error', None)
                run.setdefault('regenerations', []).append({'condition': c['id'], 'at': now(), 'by': 'auto'})
                with self.db() as db, db:
                    db.execute('UPDATE parta_runs SET body=? WHERE id=?', (encoded(run), rid))
        if restart:
            self.generate(actor, rid, preview, condition)
        else:
            self.update(actor, rid, condition['id'], status=status, attempts=attempts, error=error)
