"""Autorizaciones por operación. Los desafíos no contienen credenciales de Telegram."""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from urllib.parse import urlsplit

from ..passkey_enrollment import PURPOSES, digest, private_origin
from . import webauthn


class UserError(Exception):
    """Sólo mensajes aptos para mostrar en la Mini App."""


class Passkeys:
    def __init__(self, client):
        self.db = client.db
        self.origin = client.miniapp_url
        self.rp = urlsplit(self.origin).hostname
        self.portal = private_origin(client.service.arca_enrollment_base_url)
        self.allowed = client.allowed_chat_ids

    def keys(self, chat):
        with self.db.connect() as con:
            return con.execute(
                "SELECT * FROM passkeys WHERE chat_id=? AND rp_id=? ORDER BY id",
                (chat, self.rp)
            ).fetchall()

    def state(self, chat):
        return {"enrollment": bool(self.portal),
                "keys": [{"id": k["id"], "name": webauthn.key_name(k["user_handle"]),
                          "added": k["added_at"] + "Z",
                          "used": k["used_at"] + "Z" if k["used_at"] else None}
                         for k in self.keys(chat)]}

    def create(self, chat, stage, purpose, binding="", summary=""):
        token = secrets.token_urlsafe(32)
        private = stage == "PRIVATE"
        ttl = 300 if private else 60
        with self.db.connect() as con:
            con.execute("DELETE FROM passkey_flows WHERE expires<=?", (int(time.time()),))
            con.execute(
                """INSERT OR REPLACE INTO passkey_flows
                   (chat_id, token_hash, origin, stage, purpose, binding, summary,
                    challenge, user_handle, expires)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (chat, digest(token), self.origin, stage, purpose, binding, summary,
                 secrets.token_bytes(32), secrets.token_bytes(32) if private else None,
                 int(time.time()) + ttl)
            )
        if private:
            return {"private_url": self.portal + "/passkeys/" + token}
        return {"approval": token, "ttl": ttl, "summary": summary}

    def authorize(self, chat, data, facts, summary):
        """Sin aprobación, sólo se crea el desafío. Al volver, se recalculan los datos."""
        if not self.keys(chat):
            raise UserError("Activá una passkey en Cuenta → Seguridad para autorizar esta operación.")
        purpose = data["action"]
        binding = hashlib.sha256(json.dumps(
            [chat, self.origin, purpose, facts], sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()
        if "approval" not in data:
            return self.create(chat, "VERIFY", purpose, binding, summary)
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            used = con.execute(
                """DELETE FROM passkey_flows
                   WHERE chat_id=? AND token_hash=? AND stage='APPROVED' AND purpose=?
                   AND binding=? AND expires>?""",
                (chat, digest(data["approval"]), purpose, binding, int(time.time()))
            ).rowcount
        if not used:
            raise UserError("La autorización venció, ya se usó o cambió la operación. Revisá los datos.")

    def manage(self, chat, data):
        action = data["action"]
        if action in ("approval_status", "approval_cancel"):
            ref = digest(data.get("approval"))
            with self.db.connect() as con:
                if action == "approval_cancel":
                    con.execute("DELETE FROM passkey_flows WHERE chat_id=? AND token_hash=?", (chat, ref))
                    return {}
                flow = con.execute(
                    """SELECT stage FROM passkey_flows WHERE chat_id=? AND token_hash=?
                       AND expires>? AND origin=?""", (chat, ref, int(time.time()), self.origin)
                ).fetchone()
                return {"status": flow["stage"] if flow else "EXPIRED"}
        keys = self.keys(chat)
        if action == "revoke":
            key_id = data.get("id")
            key = next((k for k in keys if k["id"] == key_id), None)
            if type(key_id) is not int or not key:
                raise PermissionError
            if len(keys) < 2:
                raise UserError("Para reemplazar la última passkey usá Recuperar acceso.")
            name = webauthn.key_name(key["user_handle"])
            prompt = self.authorize(chat, data, key_id, f"Revocar la passkey {name}")
            if prompt:
                return prompt
            with self.db.connect() as con:
                con.execute("DELETE FROM passkeys WHERE id=? AND chat_id=?", (key_id, chat))
            return {"revoked": True}
        if action not in ("enroll", "recover", "add_key") or not self.portal:
            raise UserError("El alta privada de passkeys no está configurada.")
        if (action == "enroll") != (not keys):
            raise UserError("Actualizá el estado de tus passkeys.")
        if action == "add_key":
            if len(keys) >= 6:
                raise UserError("Ya hay seis passkeys. Revocá una para agregar otra.")
            prompt = self.authorize(chat, data, self.portal, "Autorizar el alta de otra passkey por Tailscale")
            if prompt:
                return prompt
        if action == "recover" and data.get("confirm") is not True:
            raise UserError("Confirmá que querés reemplazar todas las passkeys.")
        self.db.ensure_user(chat)
        return self.create(chat, "PRIVATE", "add" if action == "add_key" else action)

    def flow(self, token):
        with self.db.connect() as con:
            row = con.execute(
                """SELECT * FROM passkey_flows WHERE token_hash=? AND origin=?
                   AND stage IN ('REGISTER','VERIFY') AND expires>?""",
                (digest(token), self.origin, int(time.time()))
            ).fetchone()
        if not row or row["chat_id"] not in self.allowed:
            raise PermissionError
        return row

    def browser(self, data):
        flow = self.flow(data.get("token"))
        chat = flow["chat_id"]
        keys = self.keys(chat)
        registration = flow["stage"] == "REGISTER"
        if data["action"] == "options":
            summary = flow["summary"]
            if registration:
                summary = PURPOSES[flow["purpose"]] + " · Telegram terminado en " + str(chat)[-4:]
                if flow["purpose"] == "recover":
                    summary += "\nAl terminar se revocarán las passkeys anteriores."
            return {"summary": summary, **webauthn.options(flow, keys)}
        if data["action"] != "finish":
            raise PermissionError
        result = webauthn.verify(flow, keys, data.get("credential"))
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            # Consumir la autorización en la misma transacción que registra o valida la clave.
            if registration:
                used = con.execute(
                    """DELETE FROM passkey_flows WHERE token_hash=? AND stage='REGISTER'
                       AND expires>?""", (flow["token_hash"], int(time.time()))
                ).rowcount
                if not used:
                    raise PermissionError
                if flow["purpose"] == "recover":
                    con.execute("DELETE FROM passkeys WHERE chat_id=?", (chat,))
                con.execute(
                    """INSERT INTO passkeys (chat_id,rp_id,credential_id,credential,user_handle,counter)
                       VALUES (?,?,?,?,?,?)""",
                    (chat, self.rp, result["id"], result["key"], flow["user_handle"], result["counter"])
                )
            else:
                used = con.execute(
                    """UPDATE passkey_flows SET stage='APPROVED' WHERE token_hash=?
                       AND stage='VERIFY' AND expires>?""", (flow["token_hash"], int(time.time()))
                ).rowcount
                if not used:
                    raise PermissionError
                updated = con.execute(
                    """UPDATE passkeys SET counter=?, used_at=CURRENT_TIMESTAMP
                       WHERE chat_id=? AND credential_id=? AND (counter=0 OR counter<?)""",
                    (result["counter"], chat, result["id"], result["counter"])
                ).rowcount
                if not updated:
                    raise PermissionError
        return {"ok": True}
