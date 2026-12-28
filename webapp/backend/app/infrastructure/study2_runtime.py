"""Study 2 opt-in runtime, signed identity, bounded workers and real model adapter."""

import hashlib
import hmac
import json
import os
import fcntl
import threading
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlparse
from ..application.study2.service import StudyService
from ..application.study2.contracts import StudyError, encode, model_parameters
from .study2_feishu import Feishu, send_due


def verify_actor(headers, method, path, raw, secret):
    if len(secret) < 32:
        raise StudyError("研究二代理密钥尚未配置", 503)
    actor = headers.get("X-Study2-Actor", "")
    timestamp = headers.get("X-Study2-Time", "")
    try:
        valid = (
            bool(actor)
            and len(actor) <= 128
            and abs(time.time() - int(timestamp)) <= 60
        )
    except ValueError:
        valid = False
    signature = hmac.new(
        secret.encode(),
        "\n".join(
            [timestamp, actor, method, path, hashlib.sha256(raw).hexdigest()]
        ).encode(),
        hashlib.sha256,
    ).hexdigest()
    if not valid or not hmac.compare_digest(
        signature, headers.get("X-Study2-Signature", "")
    ):
        raise StudyError("代理身份无效", 401)
    return actor


def model_adapter(env):
    if not env.get("DEEPSEEK_API_KEY", "").strip():
        return None

    def complete(messages):
        base = env.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
        if urlparse(base).scheme != "https":
            raise StudyError("模型服务必须使用 HTTPS", 503)
        model = env.get("DEEPSEEK_MODEL", "deepseek-chat")
        body = {"model": model, "messages": messages, **model_parameters(model)}
        request = Request(
            base + "/chat/completions",
            data=encode(body).encode(),
            method="POST",
            headers={
                "Authorization": "Bearer " + env["DEEPSEEK_API_KEY"],
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(
                request,
                timeout=min(
                    300, max(1, float(env.get("DEEPSEEK_TIMEOUT_SECONDS", "90")))
                ),
            ) as r:
                raw = json.loads(r.read(4_000_000))
            content = raw["choices"][0]["message"]["content"]
            try:
                output = json.loads(content)
            except (ValueError, TypeError):
                output = {"invalid_json_response": content}
            return {
                "output": output,
                "response_text": content,
                "usage": raw.get("usage"),
                "response_id": raw.get("id"),
            }
        except HTTPError as exc:
            raise StudyError(
                f"模型调用 HTTP {exc.code}，请检查供应商额度、权限或限流", 502
            )
        except Exception:
            raise StudyError("模型请求超时、网络失败或响应不是有效 JSON", 502)

    return complete


_lock = threading.Lock()
_service = None
_process_lock = None
_stop = threading.Event()


def get_service(store):
    global _service, _process_lock
    with _lock:
        if _service is None:
            env = dict(os.environ)
            if len(env.get("HUMANOS_STUDY2_PROXY_SECRET", "")) < 32:
                raise StudyError("研究二代理密钥至少 32 字符", 503)
            try:
                workers = max(1, min(4, int(env.get("HUMANOS_STUDY2_WORKERS", "2"))))
            except ValueError:
                raise StudyError("HUMANOS_STUDY2_WORKERS 必须是整数", 503)
            _process_lock = open(str(store.path) + ".study2.lock", "a")
            try:
                fcntl.flock(_process_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                _process_lock.close()
                _process_lock = None
                raise StudyError(
                    "已有研究二进程使用此数据库；本版仅允许一个后端进程", 503
                )
            _service = StudyService(
                store.path,
                evening_test_day_id=env.get(
                    "HUMANOS_STUDY2_EVENING_TEST_DAY_ID", ""
                ).strip(),
                resolve_user=lambda owner: (
                    row["id"] if (row := store.user_row(owner)) else None
                ),
                complete=model_adapter(env),
                feishu=Feishu(env),
                researchers=[
                    x.strip()
                    for x in env.get("HUMANOS_STUDY2_RESEARCHERS", "").split(",")
                    if x.strip()
                ],
                model=env.get("DEEPSEEK_MODEL", "unconfigured"),
            )

            def loop(fn):
                while not _stop.is_set():
                    try:
                        worked = fn()
                    except Exception:
                        worked = False
                        # Do not log request bodies, tokens or personal state.
                        print("Study2 worker failed; pending records retained")
                    _stop.wait(0.1 if worked else 3)

            for i in range(workers):
                threading.Thread(
                    target=loop,
                    args=(_service.process_one,),
                    daemon=True,
                    name=f"study2-model-{i}",
                ).start()
            threading.Thread(
                target=loop,
                args=(lambda: send_due(_service),),
                daemon=True,
                name="study2-reminders",
            ).start()
        return _service


def close():
    _stop.set()
