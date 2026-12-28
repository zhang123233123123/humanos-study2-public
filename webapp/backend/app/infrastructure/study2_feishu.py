"""Feishu app-bot DM transport. No group webhook and no contact data in prompts."""

from . import study2_cards as cards
import base64
import hashlib
import hmac
import json
import logging
import re
from datetime import datetime
import threading
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from ..application.study2.contracts import (
    StudyError,
    encode,
    digest,
    instant,
    is_study_day,
)


def fresh_callback(timestamp, header):
    # Always sign the original wire string. Card timestamps can include
    # a timezone label and a process-local monotonic suffix (Go Time.String).
    def unix(value):
        value = str(value)
        if len(value) in (10, 13) and value.isascii() and value.isdecimal():
            return int(value) / (1000 if len(value) == 13 else 1)
        return None

    seconds = unix(timestamp)
    if (
        seconds is None
        and timestamp
        and header.get("event_type") == "card.action.trigger"
    ):
        match = re.fullmatch(
            r"([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2})"
            r"(?:[.][0-9]{1,9})? ([+-][0-9]{4})(?: [A-Za-z0-9+:-]+)?"
            r"(?: m=[+-][0-9]+[.][0-9]+)?",
            timestamp,
        )
        if match:
            try:
                seconds = datetime.strptime(
                    " ".join(match.groups()), "%Y-%m-%d %H:%M:%S %z"
                ).timestamp()
            except (ValueError, OverflowError):
                return False
        elif not timestamp.isdecimal():
            # The decrypted event creation time is covered by the body signature too.
            seconds = unix(header.get("create_time"))
    return seconds is not None and abs(time.time() - seconds) <= 300


class Feishu:
    def __init__(self, env, open_url=urlopen):
        self.env = env
        self.open_url = open_url
        self.token = None
        self.expires = 0
        self.lock = threading.Lock()

    @property
    def configured(self):
        return all(
            self.env.get(k)
            for k in (
                "HUMANOS_FEISHU_APP_ID",
                "HUMANOS_FEISHU_APP_SECRET",
                "HUMANOS_FEISHU_ENCRYPT_KEY",
                "HUMANOS_FEISHU_VERIFICATION_TOKEN",
                "HUMANOS_FEISHU_TENANT_KEY",
                "HUMANOS_STUDY2_PUBLIC_URL",
            )
        )

    def post(self, path, body, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = Request(
            "https://open.feishu.cn/open-apis/" + path,
            data=encode(body).encode(),
            headers=headers,
            method="POST",
        )
        try:
            with self.open_url(req, timeout=15) as r:
                result = json.loads(r.read(2_000_000))
        except HTTPError as exc:
            raise StudyError(f"飞书 HTTP {exc.code}", 502)
        if result.get("code") != 0:
            raise StudyError("飞书平台拒绝请求，错误码 " + str(result.get("code")), 502)
        return result

    def access_token(self):
        with self.lock:
            if self.token and time.time() < self.expires:
                return self.token
            r = self.post(
                "auth/v3/tenant_access_token/internal",
                {
                    "app_id": self.env["HUMANOS_FEISHU_APP_ID"],
                    "app_secret": self.env["HUMANOS_FEISHU_APP_SECRET"],
                },
            )
            self.token = r["tenant_access_token"]
            self.expires = time.time() + max(0, r["expire"] - 60)
            return self.token

    def send(self, open_id, reminder):
        if not self.configured:
            raise StudyError("飞书应用尚未配置", 503)
        if "card" in reminder:
            return self.send_card(open_id, reminder["id"], reminder["card"])
        if reminder["purpose"] == "progress":
            return self.send_card(
                open_id,
                reminder["id"],
                cards.choices(
                    reminder["id"], reminder["card_period"], reminder.get("formal")
                ),
            )
        if reminder["purpose"] != "test":
            raise StudyError("未知提醒类型")
        url = self.env["HUMANOS_STUDY2_PUBLIC_URL"].rstrip("/") + "/app/study2"
        msg = "这是一条 HumanOS 提醒测试。请打开链接并确认收到。"
        return self.send_card(
            open_id,
            reminder["id"],
            {
                "config": {"wide_screen_mode": True},
                "header": {
                    "template": "indigo",
                    "title": {"tag": "plain_text", "content": "HumanOS · 学习计划"},
                },
                "elements": [
                    {"tag": "div", "text": {"tag": "plain_text", "content": msg}},
                    {
                        "tag": "action",
                        "actions": [
                            {
                                "tag": "button",
                                "type": "primary",
                                "text": {
                                    "tag": "plain_text",
                                    "content": "确认测试消息",
                                },
                                "url": url,
                            }
                        ],
                    },
                ],
            },
        )

    def send_card(self, open_id, key, card):
        r = self.post(
            "im/v1/messages?receive_id_type=open_id",
            {
                "receive_id": open_id,
                "msg_type": "interactive",
                "content": encode(card),
                "uuid": digest(key)[:32],
            },
            self.access_token(),
        )
        return r["data"]["message_id"]

    def receive(self, service, headers, raw):
        # URL verification precedes tenant/event setup, but still requires
        # authenticated decryption and the application's verification token.
        if not all(
            self.env.get(k)
            for k in ("HUMANOS_FEISHU_ENCRYPT_KEY", "HUMANOS_FEISHU_VERIFICATION_TOKEN")
        ):
            raise StudyError("飞书回调加密参数尚未配置", 503)
        try:
            envelope = json.loads(raw)
            encrypted = base64.b64decode(envelope["encrypt"], validate=True)
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from cryptography.hazmat.primitives.padding import PKCS7

            key = hashlib.sha256(
                self.env["HUMANOS_FEISHU_ENCRYPT_KEY"].encode()
            ).digest()
            decryptor = Cipher(
                algorithms.AES(key), modes.CBC(encrypted[:16])
            ).decryptor()
            padded = decryptor.update(encrypted[16:]) + decryptor.finalize()
            unpad = PKCS7(128).unpadder()
            data = json.loads(unpad.update(padded) + unpad.finalize())
        except Exception:
            raise StudyError("飞书事件无法验证", 401)
        header = data.get("header", {})
        token = (
            data.get("token")
            if data.get("type") == "url_verification"
            else header.get("token")
        )
        if not isinstance(token, str) or not hmac.compare_digest(
            token, self.env["HUMANOS_FEISHU_VERIFICATION_TOKEN"]
        ):
            raise StudyError("飞书事件无法验证", 401)
        if data.get("type") == "url_verification":
            return {"challenge": data["challenge"]}
        if not self.configured:
            raise StudyError("飞书应用尚未配置", 503)
        timestamp = headers.get("X-Lark-Request-Timestamp", "")
        nonce = headers.get("X-Lark-Request-Nonce", "")
        signature = hashlib.sha256(
            (timestamp + nonce + self.env["HUMANOS_FEISHU_ENCRYPT_KEY"]).encode() + raw
        ).hexdigest()
        supplied = headers.get("X-Lark-Signature", "")
        signed = supplied.isascii() and hmac.compare_digest(signature, supplied)
        valid = signed and fresh_callback(timestamp, header)
        if not valid or not signed or not nonce:
            logging.warning(
                "Feishu callback rejected: timestamp_length=%d fresh=%s nonce_present=%s signature_length=%d signed=%s",
                len(timestamp),
                valid,
                bool(nonce),
                len(supplied),
                signed,
            )
            raise StudyError("飞书签名无效或事件已过期", 401)
        is_card = header.get("event_type") == "card.action.trigger"
        tenant = header.get("tenant_key")
        if is_card:
            operator_tenant = (
                data.get("event", {}).get("operator", {}).get("tenant_key")
            )
            if operator_tenant and tenant and operator_tenant != tenant:
                raise StudyError("飞书组织不匹配", 403)
            tenant = tenant or operator_tenant
        if (
            header.get("app_id") != self.env["HUMANOS_FEISHU_APP_ID"]
            or tenant != self.env["HUMANOS_FEISHU_TENANT_KEY"]
        ):
            raise StudyError("飞书应用或组织不匹配", 403)
        event_id = header.get("event_id")
        if not isinstance(event_id, str) or not event_id:
            raise StudyError("事件 ID 缺失")
        if is_card:
            try:
                with service.repo.transaction() as db:
                    if db.execute(
                        "SELECT 1 FROM study2_feishu_events WHERE id=?", (event_id,)
                    ).fetchone():
                        return cards.response("操作已处理", level="info")
                    result = cards.callback(service, db, data["event"], self.env)
                    # A real, persisted progress submission also proves the form callback works.
                    if (
                        data["event"]["action"]["value"]["action"] == "submit"
                        and result.get("toast", {}).get("type") == "success"
                    ):
                        db.execute(
                            "INSERT OR IGNORE INTO study2_feishu_events VALUES(?,?)",
                            (cards.marker(self.env), service.clock()),
                        )
                    db.execute(
                        "INSERT INTO study2_feishu_events VALUES(?,?)",
                        (event_id, service.clock()),
                    )
                    return result
            except StudyError as exc:
                return cards.response(str(exc), level="error")
            except (KeyError, TypeError, AttributeError, ValueError):
                return cards.response("卡片无效，请核对账号和消息", level="error")
        with service.repo.transaction() as db:
            if db.execute(
                "SELECT 1 FROM study2_feishu_events WHERE id=?", (event_id,)
            ).fetchone():
                return {}
            db.execute(
                "INSERT INTO study2_feishu_events VALUES(?,?)",
                (event_id, service.clock()),
            )
            if header.get("event_type") != "im.message.receive_v1":
                return {}
            event = data.get("event", {})
            message = event.get("message", {})
            sender = event.get("sender", {})
            if (
                message.get("chat_type") != "p2p"
                or message.get("message_type") != "text"
                or sender.get("sender_type") != "user"
            ):
                return {}
            try:
                content = (
                    json.loads(message.get("content", "{}")).get("text", "").strip()
                )
            except ValueError:
                return {}
            if not content.startswith("BIND "):
                return {}
            code = content[5:].strip()
            row = db.execute(
                "SELECT owner,expires_at FROM study2_bindings WHERE code_hash=?",
                (digest(code),),
            ).fetchone()
            if not row or instant(row["expires_at"]) < instant(service.clock()):
                return {}
            owner = row["owner"]
            service.enrollment(db, owner)
            open_id = sender.get("sender_id", {}).get("open_id")
            if not isinstance(open_id, str) or not open_id:
                return {}
            prior = db.execute(
                "SELECT owner FROM study2_bindings WHERE open_id=? AND owner<>?",
                (open_id, owner),
            ).fetchone()
            # Legacy withdrawals may still occupy the unique open_id.
            if prior and not service.release_withdrawn_binding(db, prior["owner"]):
                return {}
            body = {"status": "bound", "bound_at": service.clock()}
            db.execute(
                "UPDATE study2_bindings SET code_hash=NULL,expires_at=NULL,open_id=?,app_id=?,tenant_key=?,body=? WHERE owner=?",
                (open_id, header["app_id"], header["tenant_key"], encode(body), owner),
            )
            service.repo.event(db, owner, "feishu_bound", app_id=header["app_id"])
        return {}


def send_due(service):
    repo = service.repo
    with repo.transaction() as db:
        for r in repo.list(db, "reminder"):
            if r["status"] != "queued" or instant(r["due_at"]) > instant(
                service.clock()
            ):
                continue
            e = repo.get(db, "enrollment_" + r["owner"])
            if e["status"] != "active":
                r["status"] = "cancelled"
                repo.save(db, r)
                continue
            if r.get("day_id"):
                d = repo.get(db, r["day_id"])
                n = repo.get(db, r["node_id"]) if r["purpose"] == "progress" else None
                if (
                    not is_study_day(d, service.clock())
                    or d["status"] != "active"
                    or (
                        n
                        and (
                            n["status"] != "pending"
                            or n["plan_id"] != d["active_plan_id"]
                        )
                    )
                    or (
                        not n
                        and r["purpose"] != "evening"
                        and r["revision"] != d["revision"]
                    )
                ):
                    r["status"] = "cancelled"
                    repo.save(db, r)
                    continue
            limit = e["protocol"]["reminder_expiry_minutes"]
            if (
                instant(service.clock()) - instant(r["due_at"])
            ).total_seconds() > limit * 60:
                r["status"] = "missed"
                repo.save(db, r)
                continue
            row = db.execute(
                "SELECT open_id,app_id,tenant_key,body FROM study2_bindings WHERE owner=?",
                (r["owner"],),
            ).fetchone()
            if (
                not service.feishu
                or not service.feishu.configured
                or not row
                or not row["open_id"]
            ):
                continue
            if (
                row["app_id"] != service.feishu.env["HUMANOS_FEISHU_APP_ID"]
                or row["tenant_key"] != service.feishu.env["HUMANOS_FEISHU_TENANT_KEY"]
            ):
                continue
            if (
                r["purpose"] != "test"
                and json.loads(row["body"]).get("status") != "confirmed"
            ):
                continue
            r.update(status="sending", claimed_at=service.clock())
            repo.save(db, r)
            recipient = row["open_id"]
            outgoing = r
            if r["purpose"] == "progress":
                outgoing = dict(
                    r, card_period=cards.period(d, n), formal=bool(d.get("track"))
                )
            elif r.get("day_id"):
                outgoing = dict(r, card=cards.followup(service, db, d, r))
            break
        else:
            return False
    # Linearization is the durable claim above. A report after it cannot unsend a message.
    try:
        message_id = service.feishu.send(recipient, outgoing)
        r.update(
            status="platform_accepted", message_id=message_id, sent_at=service.clock()
        )
    except StudyError as exc:
        r.update(status="failed", error=str(exc))
    except Exception:
        r.update(status="unknown", error="消息请求结果未知；不会自动重复发送")
    with repo.transaction() as db:
        repo.save(db, r)
        repo.event(
            db,
            r["owner"],
            "reminder_" + r["status"],
            reminder_id=r["id"],
            day_id=r.get("day_id"),
        )
    return True
