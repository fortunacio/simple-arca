"""La autorización privada sólo se canjea en el listener de portal-worker."""
from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
import time
from urllib.parse import urlsplit


TAILNET = ipaddress.ip_network("100.64.0.0/10")
PURPOSES = {
    "enroll": "Activar la primera passkey",
    "add": "Agregar otra passkey",
    "recover": "Recuperar el acceso",
}


def private_origin(value):
    url = urlsplit(value)
    if (url.scheme not in ("http", "https") or url.path not in ("", "/")
            or url.query or url.fragment or url.username or url.password or not url.hostname):
        return ""
    try:
        private = ipaddress.ip_address(url.hostname) in TAILNET
    except ValueError:
        private = url.hostname.endswith(".ts.net")
    return f"{url.scheme}://{url.netloc}" if private else ""


def digest(token):
    if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        raise PermissionError
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def request_private(db, token, *, approve=False):
    """El permiso devuelto al navegador privado nunca se devuelve a la Mini App."""
    with db.connect() as con:
        if approve:
            con.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        flow = con.execute(
            """SELECT * FROM passkey_flows
               WHERE token_hash=? AND stage='PRIVATE' AND expires>?""",
            (digest(token), now),
        ).fetchone()
        if not flow or flow["purpose"] not in PURPOSES:
            raise PermissionError
        if not approve:
            return flow
        registration = secrets.token_urlsafe(32)
        con.execute(
            """UPDATE passkey_flows SET stage='REGISTER',token_hash=?,expires=?
               WHERE chat_id=?""", (digest(registration), now + 180, flow["chat_id"])
        )
        return flow["origin"] + "/passkey#" + registration
