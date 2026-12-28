"""Authenticated Study 2 API; only the Feishu event endpoint uses platform auth."""

import json
import os
from ...application.study2.contracts import StudyError, uid
from ...infrastructure.study2_runtime import get_service, verify_actor


def study2(request, store, runtime, method, path, query):
    if path != "/api/study2" and not path.startswith("/api/study2/"):
        return False
    request_id = uid("request")
    try:
        if os.environ.get("HUMANOS_STUDY2_ENABLED") != "1":
            raise StudyError("研究二未启用", 404, "not_found")
        size = int(request.headers.get("Content-Length", "0"))
        if size < 0 or size > 512000:
            raise StudyError("请求过大", 413)
        raw = request.rfile.read(size) if size else b""
        parts = path.split("/")[3:]
        if parts == ["feishu", "events"] and method == "POST":
            service = get_service(store)
            request.send_json(service.feishu.receive(service, request.headers, raw))
            return True
        actor = verify_actor(
            request.headers,
            method,
            request.path,
            raw,
            os.environ.get("HUMANOS_STUDY2_PROXY_SECRET", ""),
        )
        row = store.user_row(actor)
        if not row or row["id"] != actor:
            raise StudyError("账号不存在，请重新登录", 401)
        service = get_service(store)
        if (
            method == "GET"
            and parts[:2] == ["researcher", "export-archive"]
            and parts[2:] in ([], ["main"], ["supplement"])
        ):
            from ...application.study2.exports import archive

            raw_export = archive(
                service.get(actor, ["researcher", "export", *parts[2:]])
            )
            request.send_response(200)
            request.send_header("Content-Type", "application/zip")
            request.send_header(
                "Content-Disposition",
                f'attachment; filename="humanos-study2-{parts[-1]}.zip"',
            )
            request.send_header("Content-Length", str(len(raw_export)))
            request.send_header("Cache-Control", "no-store")
            request.end_headers()
            request.wfile.write(raw_export)
            return True
        if method == "GET":
            result = service.get(actor, parts)
        elif method in ("POST", "PUT"):
            result = service.mutate(actor, parts, json.loads(raw or b"{}"))
        else:
            raise StudyError("不支持此方法", 405)
        request.send_json(
            {"data": result, "meta": {"request_id": request_id}},
            status=(
                202
                if parts[-1:] in (["initial-plan"], ["suggestion"], ["retry"])
                else 200
            ),
        )
    except StudyError as exc:
        request.send_json(
            {
                "error": {"code": exc.code, "message": str(exc)},
                "meta": {"request_id": request_id},
            },
            status=exc.status,
        )
    except KeyError:
        request.send_json(
            {
                "error": {"code": "not_found", "message": "资源不存在或不属于当前用户"},
                "meta": {"request_id": request_id},
            },
            status=404,
        )
    except (ValueError, TypeError, AttributeError):
        request.send_json(
            {
                "error": {"code": "invalid_input", "message": "请求字段格式无效"},
                "meta": {"request_id": request_id},
            },
            status=422,
        )
    except Exception:
        request.send_json(
            {
                "error": {
                    "code": "internal_error",
                    "message": "保存或处理失败，请刷新核对后重试",
                },
                "meta": {"request_id": request_id},
            },
            status=500,
        )
    return True
