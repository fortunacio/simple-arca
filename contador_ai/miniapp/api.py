"""Acciones de la Mini App. El chat viene exclusivamente de initData autenticado."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import date
from decimal import Decimal

from ..arca.errors import ArcaError
from ..health import SourceCondition, source_health
from ..identity import is_valid_cuit, mask_cuit, normalize_cuit
from ..iibb_payment import NETWORKS, NETWORK_GUIDANCE, NETWORK_HELP_URLS, PAYMENT_URL
from ..invoice_store import decimal_text
from ..service import format_money
from .overview import observations, payment_jobs, pick
from .passkeys import Passkeys, UserError


def require(condition, message):
    if not condition:
        raise UserError(message)


def cuit_input(data):
    raw = data.get("cuit")
    require(isinstance(raw, str) and re.fullmatch(r"[0-9 -]{11,16}", raw)
            and is_valid_cuit(raw), "Revisá el CUIT. Tiene que tener 11 dígitos válidos.")
    return normalize_cuit(raw)


def item_values(data):
    desc = data.get("description")
    value = data.get("total")
    require(isinstance(desc, str) and 0 < len(desc.strip()) <= 500,
            "Escribí una descripción de hasta 500 caracteres.")
    require(isinstance(value, str) and re.fullmatch(r"\d{1,13}(?:[.,]\d{1,2})?", value)
            and Decimal(value.replace(",", ".")) > 0,
            "Usá un importe positivo, sin separador de miles y con hasta dos decimales.")
    return desc.strip(), decimal_text(value.replace(",", "."))


def invoice_view(row):
    values = pick(row, "id receiver_name description total service_from service_to due_date "
                       "issue_date point_of_sale number cae cae_expiry sale_condition status")
    values["cuit"] = mask_cuit(row["receiver_cuit"])
    return values


def revision(row, issuer):
    # Vincula la confirmación con los valores que se mostraron, incluso entre dispositivos.
    values = pick(row, "receiver_cuit receiver_address receiver_iva_condition_id quantity unit_price")
    values.update(invoice_view(row), issuer=issuer)
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


class MiniApp:
    def __init__(self, client):
        self.client = client
        self.db = client.db
        self.service = client.service
        self.passkeys = Passkeys(client)
        self.locks = {chat: threading.Lock() for chat in client.allowed_chat_ids}

    def browser(self, data):
        # El navegador externo nunca recibe initData ni puede ejecutar acciones fiscales.
        flow = self.passkeys.flow(data.get("token"))
        with self.locks[flow["chat_id"]]:
            return self.passkeys.browser(data)

    def handle(self, user, data):
        chat = user["id"]
        if chat not in self.client.allowed_chat_ids or chat <= 0:
            raise PermissionError
        if not self.locks[chat].acquire(blocking=False):
            raise UserError("Hay una operación en curso. Esperá unos segundos.")
        try:
            return self.dispatch(user, data)
        except ArcaError:
            raise UserError("ARCA no confirmó la operación. Revisá el estado antes de continuar.") from None
        finally:
            self.locks[chat].release()

    def dispatch(self, user, data):
        chat, action = user["id"], data.get("action")
        identity = self.db.get_tax_identity(chat)
        if action == "state":
            state = observations(self.client, user)
            state["security"] = self.passkeys.state(chat)
            if state["connected"]:
                state["networks"] = [
                    dict(id=k, name=NETWORKS[k], help=NETWORK_HELP_URLS[k], tip=NETWORK_GUIDANCE[k])
                    for k in ("1002", "1001", "1003")
                ]
                state["arca"] = PAYMENT_URL
            return state
        if action in ("enroll", "recover", "add_key", "revoke", "approval_status", "approval_cancel"):
            return self.passkeys.manage(chat, data)
        if action == "disconnect":
            require(identity and data.get("confirm") is True, "Confirmá la desvinculación.")
            with self.db.connect() as con:
                busy = con.execute(
                    """SELECT 1 FROM iibb_payment_drafts WHERE chat_id=?
                       AND status IN ('GENERATION_REQUESTED','GENERATING','UNKNOWN')
                       UNION ALL SELECT 1 FROM invoice_drafts WHERE chat_id=?
                       AND status IN ('CONFIRMING','UNKNOWN') LIMIT 1""", (chat, chat)
                ).fetchone()
            require(not busy, "Hay una emisión pendiente de confirmar. Revisá su estado primero.")
            cuit = identity["represented_cuit"]
            prompt = self.passkeys.authorize(
                chat, data, [cuit, identity["status"], identity["updated_at"]],
                f"Desconectar la cuenta de ARCA\nCUIT {mask_cuit(cuit)}\nSe detienen las consultas y los avisos."
            )
            if prompt:
                return prompt
            self.service.disconnect(chat)
            return {}
        if action == "connect":
            cuit = cuit_input(data)
            require(not identity or identity["represented_cuit"] == cuit,
                    "Ya hay otro CUIT vinculado. Desconectalo antes de cambiarlo.")
            self.db.ensure_user(chat)
            message = self.service.connect(chat, cuit)
            identity = self.db.get_tax_identity(chat)
            require(identity and identity["status"] == "VERIFIED" and identity["represented_cuit"] == cuit,
                    "No pude verificar el CUIT en ARCA. Revisá la delegación y volvé a intentar.")
            return self.setup_link(message)
        if not identity or identity["status"] != "VERIFIED":
            raise PermissionError
        cuit = identity["represented_cuit"]
        if action == "access":
            require(self.service.arca_enrollment_base_url, "El alta privada no está configurada.")
            return self.setup_link(self.service.configure_arca(chat))
        if action in ("pdf", "send"):
            return self.document(chat, cuit, data)
        if action in ("poll", "quote", "generate", "cancel_quote"):
            return self.payment(chat, cuit, data)
        return self.invoice(chat, cuit, data)

    def setup_link(self, message):
        prefix = self.service.arca_enrollment_base_url + "/arca/setup/"
        return {"url": next((s for s in message.splitlines() if s.startswith(prefix)), None)}

    def payment(self, chat, cuit, data):
        action, pb = data["action"], self.client.iibb_payment_bot
        if not pb or not pb._authorized(chat):
            raise PermissionError
        jobs = payment_jobs(self.db, chat, cuit)
        job = next((j for j in jobs if j["id"] == data.get("id")), None)
        if action != "quote":
            require(job, "No encontré esa operación en tu cuenta.")
        if action == "poll":
            return job
        if action == "cancel_quote":
            require(job["status"] in ("QUOTE_REQUESTED", "QUOTING", "QUOTED"),
                    "La operación ya no se puede cancelar.")
            pb.store.cancel(job["id"], chat)
            return {}
        health = source_health(self.db, chat, "SANTA_FE_IIBB", self.service.now)
        require(health.condition == SourceCondition.HEALTHY and health.snapshot.is_fresh,
                "Necesito una consulta actualizada de Santa Fe para continuar.")
        sf = health.snapshot.payload
        due = sf.get("next_obligation") or {}
        period = due.get("period")
        require(period and period == data.get("period") and sf.get("account"),
                "Cambió la cuota pendiente. Actualizá los pagos.")
        paid = self.service._paid_iibb_periods(chat)
        payments = (sf.get("vepai") or {}).get("payments") or sf.get("payments", [])
        paid.update(p.get("period") for p in payments)
        require(period not in paid, "Ya hay un pago registrado para este período.")
        today = self.service.today
        if action == "quote":
            network = data.get("network")
            require(isinstance(network, str) and network in NETWORKS, "Elegí una red válida.")
            require(not any(j["period"] == period and j["status"] in ("EXPIRED", "PAID")
                            for j in jobs), "Revisá el VEP existente en ARCA antes de continuar.")
            result = pb.store.request_quote(chat_id=chat, represented_cuit=cuit, account=sf["account"],
                                            period=period, network_id=network, payment_date=today)
        else:
            require(job["period"] == period and job["status"] == "QUOTED" and job["total"]
                    and job["payment_date"] == today.isoformat()
                    and (not job["vep_expires_on"] or job["vep_expires_on"] >= today.isoformat()),
                    "La cotización ya no está vigente. Revisá la cuota.")
            require(data.get("confirm") is True and type(data.get("version")) is int
                    and job["version"] == data["version"], "Cambió la cotización. Revisá el total nuevamente.")
            active = pb.store.active_for_period(chat, sf["account"], period)
            require(active and active["id"] == job["id"], "Cambió la cuota pendiente.")
            facts = [cuit, sf["account"], job["id"], job["version"], period, job["network_id"],
                     job["payment_date"], job["principal"], job["interest"], job["total"], job["vep_expires_on"]]
            prompt = self.passkeys.authorize(
                chat, data, facts,
                f"Generar VEP de Ingresos Brutos\nCUIT {mask_cuit(cuit)} · {period}\n"
                f"{job['network_name']} · {job['payment_date']}\nTotal {format_money(job['total'])}"
            )
            if prompt:
                return prompt
            result = pb.store.request_generation(job["id"], chat, version=job["version"])
        return next(j for j in payment_jobs(self.db, chat, cuit) if j["id"] == result["id"])

    def owned_invoice(self, chat, cuit, key):
        ib = self.client.invoice_bot
        if not ib or type(key) is not int:
            raise PermissionError
        row = ib.store.get_invoice(chat, key)
        if not row or row["emitter_cuit"] != cuit:
            raise PermissionError
        return row

    def document(self, chat, cuit, data):
        key = data.get("id")
        if data.get("kind") == "invoice":
            self.owned_invoice(chat, cuit, key)
            reply = self.client.invoice_bot.invoice_pdf(chat, key)
            pdf, filename = reply.document, reply.filename
        elif data.get("kind") == "vep" and isinstance(key, str):
            pb = self.client.iibb_payment_bot
            row = pb.store.get(key, chat) if pb else None
            if not row or row["represented_cuit"] != cuit:
                raise PermissionError
            require(row["status"] in ("GENERATED", "PAID", "EXPIRED") and not row["last_error"],
                    "El PDF no está disponible. Consultá el comprobante en ARCA.")
            pdf, filename = row["official_pdf"], "VEP-IIBB.pdf"
        else:
            raise PermissionError
        require(pdf, "No pude recuperar el PDF. La emisión no se va a repetir.")
        if data["action"] == "pdf":
            return bytes(pdf)
        self.client.send_document(chat, bytes(pdf), filename)
        return {"sent": True}

    def invoice(self, chat, cuit, data):
        ib, action = self.client.invoice_bot, data["action"]
        if not ib:
            raise PermissionError
        store = ib.store
        key = data.get("id")
        today = self.service.today
        if action == "invoices":
            offset, month = data.get("offset", 0), data.get("month", "")
            require(type(offset) is int and 0 <= offset < 1000000 and isinstance(month, str)
                    and (not month or re.fullmatch(r"\d{4}-\d{2}", month)), "Revisá el período.")
            with self.db.connect() as con:
                rows = con.execute(
                    """SELECT * FROM invoices WHERE chat_id=? AND emitter_cuit=?
                       AND (?='' OR substr(issue_date,1,7)=?)
                       ORDER BY issue_date DESC,id DESC LIMIT 4 OFFSET ?""",
                    (chat, cuit, month, month, offset)
                ).fetchall()
                drafts = con.execute(
                    """SELECT * FROM invoice_drafts WHERE chat_id=? AND
                       ((status='DRAFT' AND issue_date=?) OR status IN ('UNKNOWN','CONFIRMING'))
                       ORDER BY rowid DESC LIMIT 5""", (chat, today.isoformat())
                ).fetchall() if chat in ib.emission_chat_ids else []
            return {"items": [invoice_view(r) for r in rows[:3]], "more": len(rows)>3,
                    "drafts": [invoice_view(r) for r in drafts]}
        if chat not in ib.emission_chat_ids:
            raise PermissionError
        if action == "templates":
            return {"items": [dict(id=r["id"], name=r["client_name"], cuit=mask_cuit(r["client_cuit"]),
                                   description=r["description"], total=Decimal(r["quantity"])*Decimal(r["unit_price"]))
                              for r in store.list_templates(chat)]}
        if action == "lookup":
            client = ib.gateway.refresh_client(chat, cuit_input(data))
            return dict(id=client["id"], name=client["name"], cuit=mask_cuit(client["cuit"]))
        if action in ("template", "repeat", "new_client"):
            require(type(key) is int, "Elegí un cliente o una factura.")
            if action == "new_client":
                desc, price = item_values(data)
                with self.db.connect() as con:
                    client = con.execute("SELECT name FROM invoice_clients WHERE id=? AND chat_id=? AND active=1",
                                         (key, chat)).fetchone()
                require(client, "No encontré el cliente.")
                template = store.create_template(chat, key, f"{client['name'][:40]} mensual · {key}", desc, price)
                key = template["id"]
            if action == "repeat":
                self.owned_invoice(chat, cuit, key)
                draft = store.create_draft_from_invoice(chat, key, today)
            else:
                require(store.get_template(chat, key), "La plantilla no está disponible.")
                draft = store.create_draft_from_template(chat, key, today)
            return invoice_view(draft)
        require(isinstance(key, str) and action in ("review", "discard", "issue"), "Acción no disponible.")
        draft = store.get_draft(chat, key)
        require(draft and draft["status"] == "DRAFT" and draft["issue_date"] == today.isoformat(),
                "El borrador se procesó o cambió de fecha. Revisá tus facturas.")
        if action == "discard":
            store.update_draft(chat, key, status="CANCELLED")
            return {}
        if action == "review":
            desc, price = item_values(data)
            try:
                start, end, due = (date.fromisoformat(data[k]) for k in ("service_from", "service_to", "due_date"))
            except (ValueError, TypeError, KeyError):
                raise UserError("Revisá las fechas del servicio y el vencimiento.") from None
            require(start <= end and due >= today, "Revisá el período y el vencimiento de pago.")
            unit = decimal_text(Decimal(price)/Decimal(draft["quantity"]))
            require(Decimal(unit)*Decimal(draft["quantity"]) == Decimal(price),
                    "El total no coincide con la cantidad. Creá un borrador nuevo.")
            client = ib.gateway.refresh_client(chat, draft["receiver_cuit"])
            draft = store.update_draft(chat, key, description=desc, total=price, unit_price=unit,
                                       receiver_name=client["name"],
                                       receiver_iva_condition_id=client["iva_condition_id"],
                                       receiver_iva_condition=client["iva_condition"],
                                       receiver_address=client["address"],
                                       service_from=start.isoformat(), service_to=end.isoformat(),
                                       due_date=due.isoformat(), manual_duplicate_confirmed=0)
            return dict(**invoice_view(draft), duplicate=store.known_duplicate(draft), revision=revision(draft, cuit))
        require(data.get("confirm") is True and data.get("revision") == revision(draft, cuit),
                "Revisá la última versión del borrador y confirmá el control de duplicados.")
        require(not store.known_duplicate(draft), "Ya existe una factura con ese cliente, período e importe.")
        with self.db.connect() as con:
            busy = con.execute("""SELECT 1 FROM invoice_drafts WHERE chat_id=?
                                  AND status IN ('CONFIRMING','UNKNOWN') LIMIT 1""", (chat,)).fetchone()
        require(not busy, "Hay otra factura sin confirmar. Revisá el estado en ARCA antes de emitir.")
        prompt = self.passkeys.authorize(
            chat, data, [revision(draft, cuit), ib.gateway.point_of_sale],
            f"Emitir Factura C · PV {ib.gateway.point_of_sale:05d}\nEmisor {mask_cuit(cuit)}\n"
            f"{draft['receiver_name']} · CUIT {draft['receiver_cuit']}\n"
            f"{draft['service_from']} al {draft['service_to']}\nTotal {format_money(draft['total'])}"
        )
        if prompt:
            return prompt
        store.update_draft(chat, key, manual_duplicate_confirmed=1)
        try:
            invoice_id = ib.gateway.issue(chat, key, require_same_receiver=True)
        except (ArcaError, ValueError):
            raise UserError("No pude confirmar la emisión. Revisá tus facturas y el estado en ARCA.") from None
        invoice = self.owned_invoice(chat, cuit, invoice_id)
        try:
            reply = ib.invoice_pdf(chat, invoice_id)
            self.client.send_document(chat, reply.document, reply.filename)
            sent = True
        except Exception:
            # La emisión fiscal ya terminó. Nunca reintentar un CAE por un error de entrega.
            sent = False
        return dict(**invoice_view(invoice), sent=sent)
