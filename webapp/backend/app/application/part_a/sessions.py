"""Participant sessions for the remote one-to-one study.

A participant opens one of two entry links (entry 1: ample then restricted time, entry 2: the reverse), types the
participant number assigned in the recruitment sheet, and gets an independent session with an unguessable
token. Knowing someone's number is not enough to open their record. Background, Profile and effort ratings
are filled once and reused for both rounds; each round has its own run and its own evaluation.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re
import secrets
import uuid

from .planning import PartAError
from .profile_schema import build_profile, questionnaire, ProfileError

# Entry 1: ample time first; entry 2: restricted time first. Same tasks in both.
ORDERS = {'1': ('D1-A', 'D1-R'), '2': ('D1-R', 'D1-A')}


def now():
    return datetime.now(timezone.utc).isoformat()


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class SessionService:
    def __init__(self, runs):
        self.runs = runs
        with runs.db() as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS parta_sessions (id TEXT PRIMARY KEY, pid TEXT NOT NULL UNIQUE, '
                       'token_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, body TEXT NOT NULL)')

    # storage -----------------------------------------------------------------------------------------------
    def _load(self, sid=None, thash=None):
        with self.runs.db() as db:
            row = (db.execute('SELECT body FROM parta_sessions WHERE id=?', (sid,)) if sid else
                   db.execute('SELECT body FROM parta_sessions WHERE token_hash=?', (thash,))).fetchone()
        if not row:
            raise PartAError('会话不存在或已失效，请联系研究者', 404)
        return json.loads(row[0])

    def _store(self, s):
        s['updated_at'] = now()
        with self.runs.db() as db, db:
            db.execute('UPDATE parta_sessions SET body=? WHERE id=?', (json.dumps(s, ensure_ascii=False), s['id']))
        self._sync_runs(s)

    def _summary(self, s):
        """Session facts copied into each run so its md record shows them."""
        return {'id': s['id'], 'entry': s['entry'], 'order': list(s['order']), 'lang': s.get('lang', 'zh'),
                'ended': s.get('ended'),
                'skipped_rounds': [i + 1 for i, r in enumerate(s['rounds']) if r.get('skipped')]}

    def _sync_runs(self, s):
        for i, r in enumerate(s['rounds']):
            if not r.get('run_id'):
                continue
            with self.runs.lock:
                run = self.runs.get(self.runs.owner, r['run_id'])
                run['session'] = {**self._summary(s), 'round': i + 1, 'attention': r.get('attention')}
                self.runs._save(run)

    # participant side --------------------------------------------------------------------------------------
    def start(self, entry, pid, lang='zh'):
        if entry not in ORDERS:
            raise PartAError('入口无效，请使用研究者发给你的链接', 403)
        pid = (pid or '').strip().upper() if isinstance(pid, str) else ''
        if not re.fullmatch(r'[A-Z0-9_-]{1,40}', pid):
            raise PartAError('请填写研究者给你的参与者编号（字母和数字）')
        token = secrets.token_urlsafe(32)
        s = {'id': str(uuid.uuid4()), 'pid': pid, 'entry': entry, 'order': list(ORDERS[entry]), 'created_at': now(),
             'updated_at': now(), 'background': None, 'efforts': None,
             'profile': {'answers': {}, 'confirmed': False, 'submitted_at': None, 'started_at': None},
             'rounds': [{'scenario_id': sc, 'run_id': None, 'skipped': None} for sc in ORDERS[entry]],
             'transition_seen': False, 'ended': None, 'lang': 'en' if lang == 'en' else 'zh'}
        try:
            with self.runs.db() as db, db:
                db.execute('INSERT INTO parta_sessions VALUES (?,?,?,?,?)',
                           (s['id'], pid, token_hash(token), s['created_at'], json.dumps(s, ensure_ascii=False)))
        except Exception as exc:
            if 'UNIQUE' in str(exc):
                raise PartAError('这个编号已经有记录。请不要重复开始，联系研究者核对编号。', 409)
            raise
        return token, self.state(token_hash(token))

    def _scenario(self, sid):
        sc = next((x for x in self.runs.catalog()['scenarios'] if x['scenario_id'] == sid), None)
        if not sc:
            raise PartAError('任务素材不可用', 503)
        return sc

    def _round_view(self, s, i):
        r = s['rounds'][i]
        sc = self._scenario(r['scenario_id'])
        view = {'index': i, 'available_windows': sc['available_windows'],
                'fixed': [{'label': p['label'], 'start': p['start'], 'end': p['end']} for p in sc.get('reserved_periods', [])],
                'tasks': [{'task_id': t['task_id'], 'title': t['title'], 'minutes': t['estimated_minutes'],
                           'priority': t['priority'], 'earliest_start': t['earliest_start'], 'deadline': t['deadline']}
                          for t in sc['tasks']],
                'skipped': bool(r.get('skipped')), 'run': None, 'evaluation': None,
                'check': {'options': self._check_options(s, i), 'passed': bool((r.get('attention') or {}).get('passed_at'))}}
        if r.get('run_id'):
            run = self.runs.get(self.runs.owner, r['run_id'])
            status = run['status']
            view['run'] = 'generating' if status in ('queued', 'running') else 'ready' if status == 'completed' else 'failed'
            ev = run.get('evaluation')
            view['evaluation'] = ev['status'] if ev else None
        return view

    # attention check ------------------------------------------------------------------------------------------
    # Before the plans of a round are generated the participant answers which morning time can be used today.
    # The options are this round's morning window, the other round's morning window and "not usable", so the
    # question also checks that the change of available time in round 2 was noticed. Correctness is decided here.
    def _morning(self, scenario_id):
        w = [x for x in self._scenario(scenario_id)['available_windows'] if int(x['start'][:2]) < 12]
        return f"{w[0]['start']}–{w[0]['end']}" if w else 'none'

    def _check_options(self, s, i):
        times = sorted({self._morning(sc) for sc in s['order']} - {'none'})
        return times + ['none']

    def attention(self, thash, i, payload):
        with self.runs.lock:
            s = self._load(thash=thash)
            if i not in (0, 1):
                raise PartAError('轮次无效', 404)
            if s['ended']:
                raise PartAError('本次实验已结束', 409)
            answer = payload.get('answer')
            if answer not in self._check_options(s, i):
                raise PartAError('请选择一个选项')
            r = s['rounds'][i]
            a = r.setdefault('attention', {'attempts': [], 'passed_at': None})
            if a['passed_at']:
                return {'correct': True, 'state': self.state(thash)}
            correct = answer == self._morning(r['scenario_id'])
            a['attempts'].append({'answer': answer, 'correct': correct, 'at': now()})
            if correct:
                a['passed_at'] = now()
            self._store(s)
        return {'correct': correct, 'state': self.state(thash)}

    def state(self, thash):
        s = self._load(thash=thash)
        base = self._scenario(s['order'][0])
        return {'pid': s['pid'], 'background': s['background'],
                'efforts': s['efforts'], 'profile': {k: s['profile'][k] for k in ('answers', 'confirmed', 'submitted_at')},
                'tasks': [{'task_id': t['task_id'], 'title': t['title'], 'deliverable': t['deliverable'],
                           'minutes': t['estimated_minutes'], 'priority': t['priority']} for t in base['tasks']],
                'questionnaire': questionnaire(), 'rounds': [self._round_view(s, i) for i in range(len(s['rounds']))],
                'transition_seen': s['transition_seen'], 'ended': bool(s['ended']), 'lang': s.get('lang', 'zh')}

    def _locked(self, s):
        return any(r.get('run_id') for r in s['rounds'])

    def save(self, thash, payload):
        with self.runs.lock:
            s = self._load(thash=thash)
            if s['ended']:
                raise PartAError('本次实验已结束', 409)
            mark = payload.get('mark')
            if payload.get('lang') in ('zh', 'en') and set(payload) == {'lang'}:
                s['lang'] = payload['lang']
                self._store(s)
                return self.state(thash)
            if mark == 'transition_seen':
                s['transition_seen'] = True
                self._store(s)
                return self.state(thash)
            if self._locked(s) and any(k in payload for k in ('background', 'efforts', 'profile')):
                raise PartAError('计划已经开始生成，背景、Profile 和脑力评分不能再修改', 409)
            if mark == 'profile_started' and not s['profile']['started_at']:
                s['profile']['started_at'] = now()
            if 'background' in payload:
                self.runs.check_background(payload['background'])
                s['background'] = payload['background']
            if 'efforts' in payload:
                e = payload['efforts']
                ids = {t['task_id'] for t in self._scenario(s['order'][0])['tasks']}
                if not isinstance(e, dict) or set(e) != ids or any(type(v) is not int or not 1 <= v <= 5 for v in e.values()):
                    raise PartAError('每项任务都需要 1 到 5 的脑力评分')
                s['efforts'] = e
            if 'profile' in payload:
                p = payload['profile']
                if not isinstance(p, dict) or not isinstance(p.get('answers', {}), dict):
                    raise PartAError('Profile 格式无效')
                s['profile']['answers'] = p.get('answers', {})
                s['profile']['confirmed'] = bool(p.get('confirmed'))
                if p.get('submit'):
                    try:
                        build_profile(self._profile_payload(s))
                    except ProfileError as exc:
                        raise PartAError(str(exc))
                    if not s['profile']['confirmed']:
                        raise PartAError('请确认以上回答')
                    s['profile']['submitted_at'] = now()
                    s['profile'].setdefault('started_at', None)
            self._store(s)
        return self.state(thash)

    def _profile_payload(self, s):
        meta = {g['dimension']: {'user_confirmed': s['profile']['confirmed']} for g in questionnaire()}
        return {'answers': deepcopy(s['profile']['answers']), 'dimension_meta': meta}

    def _ready_for(self, s, i):
        if s['ended']:
            raise PartAError('本次实验已结束', 409)
        if not (s['background'] and s['efforts'] and s['profile']['submitted_at']):
            raise PartAError('请先完成背景信息、脑力评分和 Profile', 409)
        if i == 1:
            first = s['rounds'][0]
            done = first.get('skipped')
            if first.get('run_id') and not done:
                ev = self.runs.get(self.runs.owner, first['run_id']).get('evaluation')
                done = bool(ev and ev['status'] == 'submitted')
            if not done or not s['transition_seen']:
                raise PartAError('请先完成第一轮', 409)

    def generate(self, thash, i):
        with self.runs.lock:
            s = self._load(thash=thash)
            if i not in (0, 1):
                raise PartAError('轮次无效', 404)
            self._ready_for(s, i)
            r = s['rounds'][i]
            if r.get('skipped'):
                raise PartAError('这一轮已跳过', 409)
            if r.get('run_id'):
                return self.state(thash)
            if not (r.get('attention') or {}).get('passed_at'):
                raise PartAError('请先回答上面的问题', 409)
            p = s['profile']
            payload = {'scenario_id': r['scenario_id'], 'profile_id': s['pid'], 'profile': self._profile_payload(s),
                       'efforts': deepcopy(s['efforts']), 'effort_source': 'participant',
                       'background': deepcopy(s['background']),
                       'session': {'id': s['id'], 'round': i + 1}}
            if p.get('started_at') and p.get('submitted_at'):
                payload['timing'] = {'profile_started_at': p['started_at'], 'profile_finished_at': p['submitted_at']}
            pv = self.runs.preview(payload)
        # start() takes the lock itself; a fixed request id makes a repeated click return the same run.
        run = self.runs.start(self.runs.owner, {**payload, 'preview_hash': pv['preview_hash'],
                                                'request_id': f'session-{s["id"]}-round{i + 1}'})
        with self.runs.lock:
            s = self._load(thash=thash)
            s['rounds'][i]['run_id'] = run['id']
            self._store(s)
        return self.state(thash)

    def _run_id(self, s, i):
        if i not in (0, 1) or not s['rounds'][i].get('run_id'):
            raise PartAError('这一轮还没有生成计划', 404)
        return s['rounds'][i]['run_id']

    def evaluation(self, thash, i, payload):
        s = self._load(thash=thash)
        if s['ended']:
            raise PartAError('本次实验已结束', 409)
        rid = self._run_id(s, i)
        action = payload.get('action')
        if action == 'start':
            return self.runs.start_evaluation(self.runs.owner, rid)
        if action in ('save', 'submit'):
            return self.runs.save_evaluation(self.runs.owner, rid, payload, submit=action == 'submit')
        raise PartAError('未知的评估操作')

    # researcher side ---------------------------------------------------------------------------------------
    def list(self):
        with self.runs.db() as db:
            rows = db.execute('SELECT body FROM parta_sessions ORDER BY created_at DESC LIMIT 200').fetchall()
        return [self._researcher_summary(json.loads(r[0])) for r in rows]

    def _researcher_summary(self, s):
        rounds = []
        for i, r in enumerate(s['rounds']):
            item = {'scenario_id': r['scenario_id'], 'run_id': r.get('run_id'), 'skipped': r.get('skipped')}
            if r.get('run_id'):
                run = self.runs.get(self.runs.owner, r['run_id'])
                item['run_status'] = run['status']
                item['evaluation_status'] = (run.get('evaluation') or {}).get('status')
            rounds.append(item)
        if s['ended']:
            stage = '已结束'
        elif not s['background']:
            stage = '背景信息'
        elif not s['efforts']:
            stage = '脑力评分'
        elif not s['profile']['submitted_at']:
            stage = 'Profile'
        else:
            stage = '第 1 轮'
            for i, r in enumerate(rounds):
                if r.get('skipped') or r.get('evaluation_status') == 'submitted':
                    stage = '已完成' if i == len(rounds) - 1 else f'第 {i + 2} 轮'
                    continue
                stage = f'第 {i + 1} 轮' + ('：生成失败' if r.get('run_status') == 'completed_with_errors' else
                                           '：正在生成' if r.get('run_status') in ('running', 'queued') else
                                           '：评估中' if r.get('run_status') == 'completed' else '：查看时间条件')
                break
        return {'id': s['id'], 'pid': s['pid'], 'entry': s['entry'], 'order': s['order'], 'created_at': s['created_at'],
                'updated_at': s.get('updated_at'), 'stage': stage,
                'rounds': rounds, 'ended': s['ended'],
                'profile_started_at': s['profile'].get('started_at'), 'profile_submitted_at': s['profile'].get('submitted_at')}

    def detail(self, sid):
        return self._researcher_summary(self._load(sid=sid))

    def continue_failed(self, thash, i):
        """A round whose generation still failed after the automatic restarts is not rated. The participant sees
        a neutral message and continues to the next round (or the end). The failed run stays as it is."""
        with self.runs.lock:
            s = self._load(thash=thash)
            if i not in (0, 1):
                raise PartAError('轮次无效', 404)
            r = s['rounds'][i]
            if not r.get('run_id') or self.runs.get(self.runs.owner, r['run_id'])['status'] != 'completed_with_errors':
                raise PartAError('这一轮没有生成失败，不能跳过', 409)
            if not r.get('skipped'):
                r['skipped'] = {'by': 'participant', 'at': now()}
                self._store(s)
        return self.state(thash)
