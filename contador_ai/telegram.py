from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone

from .db import Database
from .commands import CommandCatalog
from .health import SourceCondition, render_health_brief, source_health
from .bot_reply import BotReply
from .invoice_bot import InvoiceBotService
from .iibb_payment import IibbPaymentBotService
from .notifications import TaxNotificationMonitor
from .service import TaxMonitorService


LOGGER = logging.getLogger(__name__)


class TelegramClient:
    def __init__(
        self,
        token: str,
        db: Database,
        service: TaxMonitorService,
        allowed_chat_ids: frozenset[int],
        invoice_bot: InvoiceBotService | None = None,
        iibb_payment_bot: IibbPaymentBotService | None = None,
        notification_monitor: TaxNotificationMonitor | None = None,
        monitor_interval_seconds: int = 300,
        command_catalog: CommandCatalog | None = None,
        miniapp_url: str = "",
    ):
        self.base_url = f"https://api.telegram.org/bot{token}"
        self.db = db
        self.service = service
        self.allowed_chat_ids = allowed_chat_ids
        self.miniapp_url = miniapp_url
        self.invoice_bot = invoice_bot
        self.iibb_payment_bot = iibb_payment_bot
        self.notification_monitor = notification_monitor
        self.monitor_interval_seconds = max(60, monitor_interval_seconds)
        if command_catalog is not None:
            self.command_catalog = command_catalog
        elif hasattr(service, "command_catalog"):
            self.command_catalog = service.command_catalog
        else:
            self.command_catalog = CommandCatalog(
                db, enabled_sources=service.live_synchronizers
            )

    def request(self, method: str, payload: dict) -> dict:
        data = urllib.parse.urlencode(payload).encode()
        request = urllib.request.Request(f"{self.base_url}/{method}", data=data)
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                result = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            try:
                error = json.loads(exc.read())
                description = error.get("description", str(exc))
            except (json.JSONDecodeError, UnicodeDecodeError):
                description = str(exc)
            raise RuntimeError(f"Telegram rechazó {method}: {description}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Telegram no respondió: {exc}") from exc
        if not result.get("ok"):
            raise RuntimeError(f"Telegram rechazó {method}: {result}")
        return result["result"]

    @staticmethod
    def _reply_markup(keyboard) -> str:
        def button(label: str, target: str) -> dict[str, str]:
            scheme = urllib.parse.urlsplit(target).scheme
            if scheme in {"http", "https"}:
                return {"text": label, "url": target}
            return {"text": label, "callback_data": target}

        return json.dumps(
            {
                "inline_keyboard": [
                    [button(label, target) for label, target in row]
                    for row in keyboard
                ]
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def send_message(self, chat_id: int, text: str, keyboard=()) -> None:
        payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        if keyboard:
            payload["reply_markup"] = self._reply_markup(keyboard)
        self.request("sendMessage", payload)

    def _set_chat_commands(self, chat_id: int) -> None:
        menu_key = f"miniapp_menu:{chat_id}"
        if self.miniapp_url:
            self.request("setChatMenuButton", {
                "chat_id": chat_id,
                "menu_button": json.dumps({"type": "web_app", "text": "Abrir app",
                                           "web_app": {"url": self.miniapp_url + "/"}}),
            })
            self.db.set_bot_state(menu_key, "enabled")
            self.request("deleteMyCommands", {"scope": json.dumps({"type": "chat", "chat_id": chat_id})})
            return
        if self.db.get_bot_state(menu_key):
            self.request("setChatMenuButton", {
                "chat_id": chat_id, "menu_button": json.dumps({"type": "commands"}),
            })
            self.db.set_bot_state(menu_key, "")
        self.request(
            "setMyCommands",
            {
                "commands": json.dumps(
                    [
                        {"command": command, "description": description}
                        for command, description in self.command_catalog.menu_commands(
                            chat_id
                        )
                    ],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                "scope": json.dumps(
                    {"type": "chat", "chat_id": chat_id},
                    separators=(",", ":"),
                ),
            },
        )

    def _refresh_commands_safely(self, chat_id: int) -> None:
        try:
            self._set_chat_commands(chat_id)
        except Exception:
            LOGGER.exception(
                "No pude actualizar el menú de comandos para el chat %s", chat_id
            )

    def set_commands(self) -> None:
        try:
            self.request(
                "deleteMyCommands",
                {
                    "scope": json.dumps(
                        {"type": "all_private_chats"}, separators=(",", ":")
                    )
                },
            )
        except Exception:
            LOGGER.exception("No pude eliminar el menú privado global anterior")
        for chat_id in self.allowed_chat_ids:
            self._refresh_commands_safely(chat_id)

    def app_notice(self, chat_id: int, text: str, view: str = "home", label: str = "Abrir app") -> None:
        button = {"text": label, "web_app": {"url": self.miniapp_url + "/?view=" + view}}
        self.request("sendMessage", {
            "chat_id": chat_id, "disable_web_page_preview": True,
            "text": text.replace("/resumen", "la app").replace("/estado", "Estado de las fuentes"),
            "reply_markup": json.dumps({"inline_keyboard": [[button]]}),
        })

    def edit_message(self, chat_id: int, message_id: int, text: str, keyboard=()) -> None:
        payload = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if keyboard:
            payload["reply_markup"] = self._reply_markup(keyboard)
        self.request("editMessageText", payload)

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        payload = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text[:200]
        self.request("answerCallbackQuery", payload)

    def send_document(
        self, chat_id: int, content: bytes, filename: str, caption: str = ""
    ) -> None:
        boundary = f"----ContadorAI{uuid.uuid4().hex}"
        pieces = []

        def field(name: str, value: object) -> None:
            pieces.extend(
                [
                    f"--{boundary}\r\n".encode(),
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                    str(value).encode("utf-8"),
                    b"\r\n",
                ]
            )

        field("chat_id", chat_id)
        if caption:
            field("caption", caption)
        pieces.extend(
            [
                f"--{boundary}\r\n".encode(),
                (
                    f'Content-Disposition: form-data; name="document"; filename="{filename}"\r\n'
                    "Content-Type: application/pdf\r\n\r\n"
                ).encode("utf-8"),
                content,
                b"\r\n",
                f"--{boundary}--\r\n".encode(),
            ]
        )
        request = urllib.request.Request(
            f"{self.base_url}/sendDocument",
            data=b"".join(pieces),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                result = json.loads(response.read())
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Telegram no respondió: {exc}") from exc
        if not result.get("ok"):
            raise RuntimeError(f"Telegram rechazó sendDocument: {result}")

    def deliver(
        self,
        chat_id: int,
        reply: BotReply,
        *,
        message_id: int | None = None,
    ) -> None:
        if reply.replace_message and message_id is not None:
            self.edit_message(chat_id, message_id, reply.text, reply.keyboard)
        else:
            self.send_message(chat_id, reply.text, reply.keyboard)
        if reply.document is not None:
            self.send_document(chat_id, reply.document, reply.filename)

    def poll_once(self, timeout: int = 30) -> int:
        offset = int(self.db.get_bot_state("telegram_offset", "0") or 0)
        updates = self.request(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": json.dumps(["message", "callback_query"]),
            },
        )
        handled = 0
        for update in updates:
            next_offset = int(update["update_id"]) + 1
            self.db.set_bot_state("telegram_offset", str(next_offset))
            callback = update.get("callback_query") or {}
            if callback:
                callback_id = callback.get("id")
                message = callback.get("message") or {}
                chat_id = (message.get("chat") or {}).get("id")
                message_id = message.get("message_id")
                data = callback.get("data")
                if not isinstance(chat_id, int) or chat_id not in self.allowed_chat_ids:
                    continue
                if self.miniapp_url:
                    self.answer_callback(callback_id, "Abrí la app para continuar.")
                    handled += 1
                    continue
                if isinstance(message_id, int) and isinstance(data, str):
                    try:
                        if data.startswith("tax:"):
                            reply = self.service.navigation(
                                data.split(":", 1)[1],
                                chat_id,
                                replace=True,
                            )
                        elif data.startswith("iibbpay:") and self.iibb_payment_bot is not None:
                            reply = self.iibb_payment_bot.handle_callback(data, chat_id)
                        elif self.invoice_bot is not None:
                            reply = self.invoice_bot.handle_callback(data, chat_id)
                        else:
                            raise ValueError("Esa opción no está disponible")
                        if reply.callback_only:
                            self.answer_callback(callback_id, reply.text)
                        else:
                            self.answer_callback(callback_id)
                            self.deliver(chat_id, reply, message_id=message_id)
                    except Exception as exc:
                        LOGGER.exception("Falló una acción del bot")
                        self.answer_callback(callback_id, "No pude completar la acción")
                        self.send_message(chat_id, f"No pude completar la acción: {exc}")
                    handled += 1
                continue

            message = update.get("message") or {}
            chat_id = (message.get("chat") or {}).get("id")
            text = message.get("text")
            if not isinstance(chat_id, int) or chat_id not in self.allowed_chat_ids:
                continue
            if self.miniapp_url:
                # Los atajos viejos sólo abren una pantalla, sin efectos fiscales.
                if isinstance(text, str) and text.startswith("/"):
                    cmd = text.split()[0].split("@")[0].lower()
                    view = {"/estado": "sources", "/vencimientos": "agenda", "/monotributo": "mono",
                            "/deuda_arca": "mono", "/iibb": "iibb", "/pagos_arca": "history",
                            "/categoria": "stats", "/facturacion": "billing", "/bandeja": "inbox",
                            "/facturas": "bills", "/nueva_factura": "choose", "/nuevo_cliente": "client",
                            "/configurar_arca": "access", "/desconectar": "me", "/ayuda": "help",
                            "/help": "help", "/cancelar": "bills"}.get(cmd, "home")
                    self.app_notice(chat_id, "Abrí Simple ARCA para consultar tus impuestos y facturas.", view)
                    handled += 1
                continue
            if not text:
                self.send_message(chat_id, "Por ahora sólo entiendo comandos de texto. Usá /ayuda.")
                continue
            command = text.strip().split(maxsplit=1)[0].split("@", 1)[0].lower()
            navigation_action = {
                "/start": "start",
                "/resumen": "summary",
                "/estado": "status",
                "/ayuda": "help",
                "/help": "help",
            }.get(command)
            if navigation_action is not None:
                self.deliver(chat_id, self.service.navigation(navigation_action, chat_id))
                handled += 1
                continue
            if self.invoice_bot is not None and self.invoice_bot.handles(text, chat_id):
                reply = self.invoice_bot.handle_message(text, chat_id)
                if reply is not None:
                    self.deliver(chat_id, reply)
                    handled += 1
                    continue
            response = self.service.dispatch(text, chat_id)
            keyboard = ()
            if command in {"/conectar", "/configurar_arca"}:
                setup_url = next(
                    (
                        line.strip()
                        for line in response.splitlines()
                        if urllib.parse.urlsplit(line.strip()).scheme in {"http", "https"}
                    ),
                    "",
                )
                if setup_url:
                    label = (
                        "Completar conexión"
                        if command == "/conectar"
                        else "Abrir configuración de ARCA"
                    )
                    keyboard = (((label, setup_url),),)
            self.send_message(chat_id, response, keyboard)
            if command in {"/conectar", "/desconectar"}:
                self._refresh_commands_safely(chat_id)
            handled += 1
        return handled

    def run_monitor_once(self) -> int:
        if self.notification_monitor is None:
            return 0
        sent = 0
        for chat_id in sorted(self.allowed_chat_ids):
            try:
                batch = self.notification_monitor.check_chat(chat_id)
                if batch is None:
                    continue
                if self.miniapp_url:
                    keys = {d.event_key.split(":")[0] for d in batch.deliveries}
                    view, label = {
                        "dfe": ("inbox", "Ver bandeja"), "category": ("stats", "Ver categoría"),
                        "portal-access": ("access", "Completar acceso"), "due": ("agenda", "Ver vencimientos"),
                        "seti": ("history", "Ver pagos"), "confirmed": ("history", "Ver pagos"),
                        "health": ("sources", "Ver estado"), "debt": ("payments", "Ver pagos"),
                        "residual-interest": ("mono", "Ver Monotributo"),
                        "partial-posting": ("mono", "Ver Monotributo"),
                        "pending": ("mono", "Ver Monotributo"), "review": ("mono", "Ver Monotributo"),
                    }.get(next(iter(keys)) if len(keys) == 1 else "", ("events", "Ver avisos"))
                    self.app_notice(chat_id, batch.text, view, label)
                else:
                    self.send_message(chat_id, batch.text)
                self.notification_monitor.mark_sent(chat_id, batch)
                sent += 1
            except Exception:
                LOGGER.exception("Falló el resumen automático para chat_id=%s", chat_id)
        return sent

    def run_iibb_payment_notifications(self) -> int:
        if self.iibb_payment_bot is None:
            return 0
        sent = 0
        for chat_id, row_id, reply, version in self.iibb_payment_bot.pending_replies():
            if chat_id not in self.allowed_chat_ids:
                continue
            try:
                if self.miniapp_url:
                    row = self.iibb_payment_bot.store.get(row_id, chat_id)
                    identity = self.db.get_tax_identity(chat_id)
                    if (not row or not identity or identity["status"] != "VERIFIED"
                            or row["represented_cuit"] != identity["represented_cuit"]):
                        continue
                    notice = {
                        "GENERATED": "El VEP de Ingresos Brutos está listo. Falta confirmar el pago.",
                        "EXPIRED": "El VEP venció. Revisá si ya figura el pago.",
                        "PAID": "Pago de Ingresos Brutos confirmado.",
                        "UNKNOWN": "Estoy verificando la emisión en ARCA. No repitas la operación.",
                        "ERROR": "No pude consultar el importe en Santa Fe. No se generó el VEP.",
                    }.get(row["status"])
                    if row["status"] == "QUOTED" and row["last_error"]:
                        notice = "No pude completar la generación. Revisá el VEP."
                    if notice:
                        self.app_notice(chat_id, notice, "iibb", "Ver Ingresos Brutos")
                    if reply.document is not None and row["status"] == "GENERATED":
                        self.send_document(chat_id, reply.document, reply.filename)
                else:
                    self.deliver(chat_id, reply)
                self.iibb_payment_bot.store.mark_notified(row_id, version)
                sent += 1
            except Exception:
                LOGGER.exception("No pude entregar una novedad de pago de Ingresos Brutos")
        return sent

    def run_portal_access_notifications(self) -> int:
        sent = 0
        for row in self.db.pending_portal_access_notifications(self.allowed_chat_ids):
            chat_id = int(row["chat_id"])
            try:
                now = datetime.now(timezone.utc)
                healths = [
                    source_health(self.db, chat_id, provider, now)
                    for provider in ("ARCA_CCMA", "ARCA_SETI", "SANTA_FE_IIBB")
                    if provider in self.service.live_synchronizers
                ]
                problems = [
                    health
                    for health in healths
                    if health.condition != SourceCondition.HEALTHY
                ]
                if not problems:
                    message = (
                        "Tu acceso quedó guardado y la primera actualización terminó "
                        "correctamente. Ya podés usar /resumen."
                    )
                else:
                    lines = [
                        "Tu acceso quedó guardado. La primera actualización terminó "
                        "con novedades:",
                        "",
                    ]
                    lines.extend(f"• {render_health_brief(health)}" for health in problems)
                    message = "\n".join(lines)
                if self.miniapp_url:
                    self.app_notice(chat_id, message, "sources" if problems else "home")
                else:
                    self.send_message(chat_id, message, ((("Ver resumen", "tax:summary"),),))
                self.db.mark_portal_access_notified(
                    chat_id, datetime.now(timezone.utc).isoformat()
                )
                self._refresh_commands_safely(chat_id)
                sent += 1
            except Exception:
                LOGGER.exception("No pude confirmar que la cuenta quedó lista")
        return sent

    def run(self) -> None:
        try:
            self.set_commands()
        except Exception:
            LOGGER.exception("No pude actualizar el menú de comandos de Telegram")
        self.run_portal_access_notifications()
        self.run_monitor_once()
        next_monitor = time.monotonic() + self.monitor_interval_seconds
        LOGGER.info("Bot multiusuario iniciado")
        while True:
            try:
                self.poll_once(timeout=10 if self.iibb_payment_bot is not None else 30)
                self.run_iibb_payment_notifications()
                self.run_portal_access_notifications()
                if time.monotonic() >= next_monitor:
                    self.run_monitor_once()
                    next_monitor = time.monotonic() + self.monitor_interval_seconds
            except KeyboardInterrupt:
                raise
            except Exception:
                LOGGER.exception("Falló el ciclo de Telegram; se reintentará")
                time.sleep(3)
