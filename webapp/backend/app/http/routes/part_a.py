"""Research-only same-origin signed proxy API.

The Next.js proxy signs every request with the caller identity it derived from an httpOnly cookie:
- researchers: `parta_researcher:<name>` (or the legacy single-link actor);
- participants before they have a session: `parta_entry:<1|2>`;
- participants with a session: `parta_session:<sha256 of the session token>`.
Participant identities can only reach /api/part-a/participant/*, and only their own session. Researcher
endpoints refuse participant identities, so hiding buttons is not the protection.
"""
import base64
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from ...application.part_a.planning import PartAError
from ...application.simulation.service import SimulationError
from ...infrastructure.simulation_runtime import verify_actor
from ...infrastructure.part_a_runtime import get_service, get_sessions


def export_data():
    """One zip with a consistent copy of the Part A database and every md record, for the researcher to
    download from the server. Only the export link can reach this."""
    service = get_service()
    buf = io.BytesIO()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / 'parta.sqlite3'
            src = sqlite3.connect(service.database)
            dst = sqlite3.connect(copy)
            with dst:
                src.backup(dst)
            src.close()
            dst.close()
            z.write(copy, f'humanos-parta-data-{stamp}/parta.sqlite3')
        root = Path(service.record_root)
        if root.exists():
            for f in sorted(root.rglob('*.md')):
                z.write(f, f'humanos-parta-data-{stamp}/参与者记录/' + f.relative_to(root).as_posix())
    return {'filename': f'humanos-parta-data-{stamp}.zip', 'zip_base64': base64.b64encode(buf.getvalue()).decode()}


def classify(actor, store):
    if actor == 'parta_export':
        return 'export', None
    link_actor = os.environ.get('HUMANOS_PARTA_LINK_ACTOR', '')
    if link_actor.startswith('parta_link_') and actor == link_actor:
        return 'researcher', '研究者'
    m = re.fullmatch(r'parta_researcher:([A-Za-z0-9_-]{1,32})', actor)
    if m:
        return 'researcher', m.group(1)
    m = re.fullmatch(r'parta_entry:([12])', actor)
    if m:
        return 'entry', m.group(1)
    m = re.fullmatch(r'parta_session:([a-f0-9]{64})', actor)
    if m:
        return 'session', m.group(1)
    user = store.user_row(actor)
    if not user or user['id'] != actor:
        raise PartAError('账号不存在', 401)
    researchers = {s.strip() for s in os.environ.get('HUMANOS_PARTA_RESEARCHERS', '').split(',') if s.strip()}
    if actor not in researchers:
        raise PartAError('此账号没有 Part A 研究者权限', 403)
    return 'researcher', actor


def need_key():
    if not os.environ.get('DEEPSEEK_API_KEY', '').strip():
        raise PartAError('后端尚未配置模型密钥', 503)


def participant_routes(kind, ident, method, path, payload):
    sessions = get_sessions()
    sub = path[len('/api/part-a/participant'):]
    if method == 'POST' and sub == '/start':
        if kind != 'entry':
            raise PartAError('已经有进行中的会话，请刷新页面', 409)
        token, state = sessions.start(ident, payload.get('pid'), payload.get('lang'))
        return {'session_token': token, 'state': state}, 201
    if kind != 'session':
        raise PartAError('请先填写参与者编号开始', 401)
    if method == 'GET' and sub == '/state':
        return sessions.state(ident), 200
    if method == 'POST' and sub == '/save':
        return sessions.save(ident, payload), 200
    m = re.fullmatch(r'/rounds/([01])/(generate|evaluation|continue|check)', sub)
    if m and method == 'POST':
        i = int(m.group(1))
        if m.group(2) == 'generate':
            need_key()
            return sessions.generate(ident, i), 202
        if m.group(2) == 'continue':
            return sessions.continue_failed(ident, i), 200
        if m.group(2) == 'check':
            return sessions.attention(ident, i, payload), 200
        return sessions.evaluation(ident, i, payload), 200
    raise PartAError('接口不存在', 404)


def researcher_routes(name, method, path, payload):
    service = get_service()
    owner = service.owner
    status = 200
    m = re.fullmatch(r'/api/part-a/sessions(?:/([0-9a-f-]{36}))?', path)
    if m and method == 'GET':
        sessions = get_sessions()
        return (sessions.detail(m.group(1)) if m.group(1) else sessions.list()), status
    if method == 'GET' and path == '/api/part-a/catalog':
        result = service.catalog()
    elif method == 'POST' and path == '/api/part-a/preview':
        result = service.preview(payload)
    elif method == 'POST' and path == '/api/part-a/runs':
        need_key()
        result = service.start(owner, payload)
        status = 202
    elif method == 'GET' and path == '/api/part-a/runs':
        result = service.list(owner)
    elif method == 'GET' and path.startswith('/api/part-a/runs/') and path.endswith('/participant'):
        result = service.participant_view(owner, path.split('/')[-2])
    elif method == 'POST' and path.startswith('/api/part-a/runs/') and path.endswith('/evaluation'):
        rid = path.split('/')[-2]
        action = payload.get('action')
        if action == 'start':
            result = service.start_evaluation(owner, rid)
        elif action in ('save', 'submit'):
            result = service.save_evaluation(owner, rid, payload, submit=action == 'submit')
        else:
            raise PartAError('未知的评估操作')
    elif method == 'POST' and path.startswith('/api/part-a/runs/') and path.endswith('/regenerate'):
        need_key()
        result = service.regenerate(owner, path.split('/')[-2], payload.get('condition'))
        status = 202
    elif method == 'POST' and path.startswith('/api/part-a/runs/') and path.endswith('/notes'):
        result = service.save_notes(owner, path.split('/')[-2], payload, researcher=name)
    elif method == 'GET' and path == '/api/part-a/whoami':
        result = {'name': name}
    elif method == 'GET' and path.startswith('/api/part-a/runs/'):
        result = service.get(owner, path.rsplit('/', 1)[-1])
    else:
        raise PartAError('接口不存在', 404)
    return result, status


def part_a(request, store, runtime, method, path, query):
    if path != '/api/part-a' and not path.startswith('/api/part-a/'):
        return False
    try:
        if os.environ.get('HUMANOS_PARTA_MODE') != '1':
            raise PartAError('Part A 内部工具未启用', 404)
        secret = os.environ.get('HUMANOS_PARTA_PROXY_SECRET', '')
        if len(secret) < 32:
            raise PartAError('Part A 身份代理未配置', 503)
        size = int(request.headers.get('Content-Length', '0'))
        if not 0 <= size <= 512000:
            raise PartAError('请求过大', 413)
        raw = request.rfile.read(size) if size else b''
        actor = verify_actor(request.headers, method, request.path, raw, secret)
        kind, ident = classify(actor, store)
        if method not in ('GET', 'POST'):
            raise PartAError('不支持此方法', 405)
        payload = json.loads(raw or b'{}')
        if not isinstance(payload, dict):
            raise PartAError('请求必须是 JSON 对象')
        is_participant_path = path == '/api/part-a/participant' or path.startswith('/api/part-a/participant/')
        if kind == 'export':
            if method != 'GET' or path != '/api/part-a/export':
                raise PartAError('接口不存在', 404)
            result, status = export_data(), 200
        elif kind in ('entry', 'session'):
            if not is_participant_path:
                raise PartAError('参与者无权访问此接口', 403)
            result, status = participant_routes(kind, ident, method, path, payload)
        else:
            if is_participant_path:
                raise PartAError('研究者请使用研究者界面', 403)
            result, status = researcher_routes(ident, method, path, payload)
        request.send_json({'data': result}, status=status)
    except (PartAError, SimulationError) as exc:
        request.send_json({'error': 'part_a_error', 'message': str(exc)}, status=exc.status)
    except (ValueError, TypeError):
        request.send_json({'error': 'invalid_input', 'message': '请求格式无效'}, status=400)
    return True
