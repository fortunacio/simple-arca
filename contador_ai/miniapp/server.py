from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import threading
import time
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from waitress import create_server

from .api import MiniApp, UserError


LOG = logging.getLogger(__name__)
ASSETS = Path(__file__).parent / "static"
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/passkey": ("passkey.html", "text/html"), "/passkey.js": ("passkey.js", "text/javascript"),
         "/app.css": ("app.css", "text/css")}
PORT = 8080
MAX_AGE = 1800


def origin_for(value: str) -> str:
    if not value.strip():
        return ""
    url = urlsplit(value.strip())
    if (url.scheme != "https" or url.path not in ("", "/") or url.query or url.fragment
            or not re.fullmatch(r"[a-zA-Z0-9.-]+", url.netloc) or "." not in url.netloc):
        raise SystemExit("MINIAPP_URL debe ser un origen HTTPS sin rutas, puertos ni parámetros.")
    return "https://" + url.netloc.lower()


def authenticate(raw: str, token: str, allowed: frozenset[int]) -> dict:
    # https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True,
                          max_num_fields=32, errors="strict")
        fields = dict(pairs)
        if len(fields) != len(pairs) or not token:
            raise ValueError
        supplied = fields.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        key = hmac.digest(b"WebAppData", token.encode(), "sha256")
        expected = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied):
            raise ValueError
        age = time.time() - int(fields["auth_date"])
        if not -30 <= age <= MAX_AGE or fields.get("chat_type", "private") != "private":
            raise ValueError
        user = json.loads(fields["user"])
        uid = user["id"]
        if type(uid) is not int or uid < 1 or uid not in allowed or user.get("is_bot"):
            raise ValueError
        return user
    except (ValueError, KeyError, TypeError, RecursionError):
        raise PermissionError from None


class Application:
    def __init__(self, client, token):
        self.app = MiniApp(client)
        self.origin = client.miniapp_url
        self.token = token

    def __call__(self, env, start_response):
        method, path = env["REQUEST_METHOD"], env["PATH_INFO"]
        mime = "application/json"
        try:
            if method in ("GET", "HEAD") and path in FILES:
                name, mime = FILES[path]
                status, content = 200, (ASSETS / name).read_bytes()
            elif method in ("GET", "HEAD") and path == "/health":
                status, content = 200, {"ok": True}
            elif method == "POST" and path in ("/api", "/passkey"):
                status, content = self.post(env, path)
                if isinstance(content, bytes):
                    mime = "application/pdf"
            else:
                status, content = 404, {}
            if isinstance(content, dict):
                content = json.dumps(content, ensure_ascii=False, default=str, allow_nan=False).encode()
        except UserError as exc:
            status, content = 409, json.dumps({"error": str(exc)}).encode()
        except PermissionError:
            status, content = 403, b"{}"
        except Exception as exc:
            # No registrar URLs, cuerpos de solicitud, credenciales ni datos fiscales.
            LOG.warning("Falló una operación de la Mini App (%s)", type(exc).__name__)
            status, content = 503, json.dumps({
                "error": "No pude completar la operación. Revisá el estado antes de volver a intentar."
            }).encode()
        policy = (
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'"
            if path == "/passkey" else
            "default-src 'none'; script-src 'self' https://telegram.org/js/; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
            "frame-src blob:; frame-ancestors https://web.telegram.org https://*.web.telegram.org; "
            "base-uri 'none'; form-action 'none'; object-src 'none'"
        )
        start_response(f"{status} {HTTPStatus(status).phrase}", [
            ("Content-Type", mime if mime == "application/pdf" else mime + "; charset=utf-8"),
            ("Content-Length", str(len(content))),
            ("Cache-Control", "no-store"),
            ("Referrer-Policy", "no-referrer"),
            ("X-Content-Type-Options", "nosniff"),
            ("Permissions-Policy", "camera=(),microphone=(),geolocation=()"),
            ("Content-Security-Policy", policy),
        ])
        return [b"" if method == "HEAD" else content]

    def post(self, env, path):
        if env.get("HTTP_ORIGIN") != self.origin or env.get("QUERY_STRING"):
            return 403, {}
        if env.get("CONTENT_TYPE", "").partition(";")[0].strip().lower() != "application/json":
            return 400, {}
        if path == "/api":
            auth = env.get("HTTP_AUTHORIZATION", "")
            if not auth.startswith("tma ") or len(auth) > 16384:
                return 401, {}
            try:
                user = authenticate(auth[4:], self.token, self.app.client.allowed_chat_ids)
            except PermissionError:
                return 401, {}
        try:
            size = int(env.get("CONTENT_LENGTH") or 0)
            if not 0 < size <= (16384 if path == "/passkey" else 8192):
                return 413, {}
            data = json.loads(env["wsgi.input"].read(size))
            if not isinstance(data, dict) or not isinstance(data.get("action"), str):
                raise ValueError
        except (ValueError, RecursionError):
            return 400, {}
        if path == "/passkey":
            return 200, self.app.browser(data)
        return 200, self.app.handle(user, data)


def start_server(client, token: str, *, host="0.0.0.0", port=PORT):
    server = create_server(
        Application(client, token), host=host, port=port, threads=6, connection_limit=64,
        max_request_header_size=24576, max_request_body_size=32768, channel_timeout=20,
        cleanup_interval=5, asyncore_loop_timeout=1, expose_tracebacks=False, ident="SimpleARCA",
    )
    threading.Thread(target=server.run, name="miniapp", daemon=True).start()
    return server


def stop_server(server):
    server.close()
    server.task_dispatcher.shutdown()
