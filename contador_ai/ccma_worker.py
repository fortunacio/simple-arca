from __future__ import annotations

import argparse
import json
import logging
import os
import re
import signal
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .arca_http_auth import ArcaHttpAuthenticator
from .ccma import (
    CcmaCredentialsRejected,
    CcmaError,
    CcmaSessionRequired,
    parse_ccma_account,
)
from .db import Database
from .external import (
    ExternalContractError,
    ExternalRejected,
    ExternalUnavailable,
    failure_detail,
)
from .health import FailureDetail
from .iibb_payment import IibbPaymentProcessor, IibbPaymentStore
from .santa_fe import ARGENTINA_TIMEZONE, SantaFeIibbWorker
from .siat import SiatIibbConnector
from .seti import BrowserSetiConnector, SetiPaymentsWorker


LOGGER = logging.getLogger(__name__)
MONOTRIBUTO_URL = "https://monotributo.afip.gob.ar/app/Inicio.aspx"
CCMA_URL_PART = "/tramites_con_clave_fiscal/ccam/"


def _encryption_key() -> str:
    direct = os.environ.get("SESSION_ENCRYPTION_KEY", "").strip()
    filename = os.environ.get("SESSION_ENCRYPTION_KEY_FILE", "").strip()
    if direct and filename:
        raise SystemExit("Configurar sólo una fuente para SESSION_ENCRYPTION_KEY")
    if filename:
        try:
            direct = Path(filename).read_text(encoding="ascii").strip()
        except OSError as exc:
            raise SystemExit("No pude leer la clave de cifrado de sesiones") from exc
    if not direct:
        raise SystemExit("SESSION_ENCRYPTION_KEY es obligatoria para CCMA")
    return direct


class EncryptedBrowserState:
    def __init__(self, directory: str | Path, encryption_key: str):
        self.directory = Path(directory).expanduser().resolve()
        try:
            self.fernet = Fernet(encryption_key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise SystemExit("SESSION_ENCRYPTION_KEY no es una clave Fernet válida") from exc

    def _path(self, chat_id: int) -> Path:
        return self.directory / f"ccma-{chat_id}.enc"

    def load(self, chat_id: int) -> dict | None:
        path = self._path(chat_id)
        try:
            clear = self.fernet.decrypt(path.read_bytes())
            value = json.loads(clear)
        except FileNotFoundError:
            return None
        except (InvalidToken, json.JSONDecodeError, TypeError, ValueError):
            path.unlink(missing_ok=True)
            return None
        return value if isinstance(value, dict) else None

    def save(self, chat_id: int, state: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(chat_id)
        temporary = path.with_suffix(".tmp")
        payload = json.dumps(state, separators=(",", ":")).encode("utf-8")
        temporary.write_bytes(self.fernet.encrypt(payload))
        temporary.chmod(0o600)
        temporary.replace(path)

    def delete(self, chat_id: int) -> None:
        self._path(chat_id).unlink(missing_ok=True)


class EncryptedArcaCredentials:
    def __init__(self, directory: str | Path, encryption_key: str):
        self.directory = Path(directory).expanduser().resolve()
        try:
            self.fernet = Fernet(encryption_key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise SystemExit("SESSION_ENCRYPTION_KEY no es una clave Fernet válida") from exc

    def _path(self, chat_id: int) -> Path:
        return self.directory / f"ccma-credentials-{chat_id}.enc"

    def load(self, chat_id: int) -> dict[str, str] | None:
        path = self._path(chat_id)
        try:
            value = json.loads(self.fernet.decrypt(path.read_bytes()))
        except FileNotFoundError:
            return None
        except (InvalidToken, json.JSONDecodeError, TypeError, ValueError):
            path.unlink(missing_ok=True)
            return None
        if not isinstance(value, dict):
            path.unlink(missing_ok=True)
            return None
        cuit = re.sub(r"\D", "", str(value.get("cuit", "")))
        password = value.get("password")
        if len(cuit) != 11 or not isinstance(password, str) or not password:
            path.unlink(missing_ok=True)
            return None
        return {"cuit": cuit, "password": password}

    def save(self, chat_id: int, cuit: str, password: str) -> None:
        if not re.fullmatch(r"\d{11}", cuit) or not password:
            raise ValueError("Las credenciales de ARCA son inválidas")
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(chat_id)
        temporary = path.with_suffix(".tmp")
        clear = json.dumps(
            {"version": 1, "cuit": cuit, "password": password},
            separators=(",", ":"),
        ).encode("utf-8")
        temporary.write_bytes(self.fernet.encrypt(clear))
        temporary.chmod(0o600)
        temporary.replace(path)

    def delete(self, chat_id: int) -> None:
        self._path(chat_id).unlink(missing_ok=True)


class CcmaBrowserConnector:
    def __init__(
        self,
        state: EncryptedBrowserState,
        credentials: EncryptedArcaCredentials | None = None,
        authenticator: ArcaHttpAuthenticator | None = None,
    ):
        self.state = state
        self.credentials = credentials
        self.authenticator = authenticator or ArcaHttpAuthenticator()
        self.operation_lock = threading.Lock()

    @staticmethod
    def _launch(playwright, *, headless: bool):
        configured_headless = os.environ.get("CCMA_BROWSER_HEADLESS", "true").strip().lower()
        if headless and configured_headless in {"0", "false", "no"}:
            headless = False
        return playwright.chromium.launch(
            headless=headless,
            args=("--disable-dev-shm-usage", "--no-sandbox"),
        )

    @staticmethod
    def _check_identity(text: str, represented_cuit: str) -> None:
        matches = re.findall(
            r"\bCUIT\b\s*:?\s*(\d{2})[-\s]?(\d{8})[-\s]?(\d)",
            text,
            re.IGNORECASE,
        )
        observed = {"".join(parts) for parts in matches}
        if represented_cuit not in observed:
            raise CcmaError("CCMA devolvió un CUIT distinto del vinculado al chat")

    @staticmethod
    def _open_account(context, button):
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        try:
            with context.expect_page(timeout=30_000) as popup:
                button.click()
        except PlaywrightTimeoutError as exc:
            raise ExternalUnavailable(
                host="monotributo.afip.gob.ar",
                stage="ccma_account_popup",
            ) from exc
        account = popup.value
        try:
            account.wait_for_url(
                re.compile(r"/tramites_con_clave_fiscal/ccam/"),
                wait_until="domcontentloaded",
                timeout=60_000,
            )
        except PlaywrightTimeoutError as exc:
            raise ExternalUnavailable(
                host="monotributo.afip.gob.ar",
                stage="ccma_account_navigation",
            ) from exc
        if CCMA_URL_PART not in account.url:
            raise ExternalContractError(
                host="monotributo.afip.gob.ar",
                stage="ccma_account_destination",
            )
        return account

    @staticmethod
    def _calculate_account(account) -> None:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        try:
            account.get_by_role("button", name="CALCULO DE DEUDA").click()
            account.wait_for_url(re.compile(r"/P04_ctacte\.asp"), timeout=60_000)
        except PlaywrightTimeoutError as exc:
            raise ExternalUnavailable(
                host="monotributo.afip.gob.ar",
                stage="ccma_calculation",
            ) from exc

    def _authenticate(self, page, cuit: str, password: str) -> None:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        cookies = self.authenticator.authenticate(cuit, password)
        if not cookies:
            raise CcmaSessionRequired("ARCA no devolvió una sesión autenticada")
        page.context.add_cookies(cookies)
        try:
            page.goto(MONOTRIBUTO_URL, wait_until="domcontentloaded", timeout=60_000)
        except PlaywrightTimeoutError as exc:
            raise ExternalUnavailable(
                host="monotributo.afip.gob.ar",
                stage="monotributo_navigation",
            ) from exc
        try:
            account_button = page.get_by_role("button", name="Ver Saldo / Pagar")
            account_button.wait_for(state="visible", timeout=20_000)
        except PlaywrightTimeoutError as exc:
            raise CcmaSessionRequired(
                "ARCA requiere completar la validación del acceso"
            ) from exc

    def verify_and_store_credentials(
        self,
        chat_id: int,
        represented_cuit: str,
        password: str,
    ) -> None:
        if self.credentials is None:
            raise CcmaError("El almacén cifrado de credenciales no está configurado")
        from playwright.sync_api import sync_playwright

        if not password:
            raise CcmaError("La clave fiscal está vacía")
        with self.operation_lock, sync_playwright() as playwright:
            browser = self._launch(playwright, headless=True)
            context = browser.new_context()
            page = context.new_page()
            try:
                self._authenticate(page, represented_cuit, password)
                button = page.get_by_role("button", name="Ver Saldo / Pagar")
                account = self._open_account(context, button)
                self._calculate_account(account)
                self._check_identity(account.locator("body").inner_text(), represented_cuit)
                self.credentials.save(chat_id, represented_cuit, password)
                self.state.save(chat_id, context.storage_state())
                LOGGER.info("Credenciales de ARCA verificadas y cifradas para chat_id=%s", chat_id)
            finally:
                context.close()
                browser.close()

    def login(self, chat_id: int, represented_cuit: str) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = self._launch(playwright, headless=False)
            context = browser.new_context()
            page = context.new_page()
            page.goto(MONOTRIBUTO_URL, wait_until="domcontentloaded", timeout=60_000)
            LOGGER.info("Esperando inicio de sesión de CCMA para chat_id=%s", chat_id)
            while True:
                try:
                    button = page.get_by_role("button", name="Ver Saldo / Pagar")
                except Exception:
                    LOGGER.debug("ARCA todavía no completó el ingreso", exc_info=True)
                    time.sleep(2)
                    continue
                if button.is_visible():
                    account = self._open_account(context, button)
                    self._calculate_account(account)
                    self._check_identity(account.locator("body").inner_text(), represented_cuit)
                    self.state.save(chat_id, context.storage_state())
                    LOGGER.info("Sesión de CCMA guardada para chat_id=%s", chat_id)
                    return
                time.sleep(2)

    def sync(self, chat_id: int, represented_cuit: str) -> dict[str, object]:
        with self.operation_lock:
            return self._sync(chat_id, represented_cuit)

    def _sync(self, chat_id: int, represented_cuit: str) -> dict[str, object]:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright

        storage_state = self.state.load(chat_id)
        credentials = self.credentials.load(chat_id) if self.credentials is not None else None
        if storage_state is None and credentials is None:
            raise CcmaSessionRequired("Falta vincular el acceso de ARCA")
        with sync_playwright() as playwright:
            browser = self._launch(playwright, headless=True)
            context = (
                browser.new_context(storage_state=storage_state)
                if storage_state is not None
                else browser.new_context()
            )
            page = context.new_page()
            try:
                page.goto(MONOTRIBUTO_URL, wait_until="domcontentloaded", timeout=60_000)
                button = page.get_by_role("button", name="Ver Saldo / Pagar")
                if not button.is_visible():
                    if credentials is None:
                        raise CcmaSessionRequired("La sesión de ARCA venció")
                    try:
                        self._authenticate(
                            page,
                            credentials["cuit"],
                            credentials["password"],
                        )
                    except CcmaCredentialsRejected:
                        self.credentials.delete(chat_id)
                        self.state.delete(chat_id)
                        raise
                    button = page.get_by_role("button", name="Ver Saldo / Pagar")
                account = self._open_account(context, button)
                self._calculate_account(account)
                range_selector = account.locator('select[name="rango"]')
                if range_selector.count():
                    range_selector.select_option("48")
                    account.wait_for_timeout(400)
                body = account.locator("body").inner_text()
                self._check_identity(body, represented_cuit)
                rows = account.locator("tr").evaluate_all(
                    """rows => rows.map(row =>
                        Array.from(row.cells || []).map(cell =>
                            (cell.innerText || '').replace(/\\s+/g, ' ').trim()
                        )
                    )"""
                )
                try:
                    result = parse_ccma_account(body, rows)
                except CcmaError as exc:
                    raise ExternalContractError(
                        host="monotributo.afip.gob.ar",
                        stage="ccma_account_contract",
                    ) from exc
                self.state.save(chat_id, context.storage_state())
                return result
            except PlaywrightTimeoutError as exc:
                raise ExternalUnavailable(
                    host="monotributo.afip.gob.ar",
                    stage="ccma_browser",
                ) from exc
            finally:
                context.close()
                browser.close()


class CcmaWorker:
    def __init__(
        self,
        db: Database,
        connector: CcmaBrowserConnector,
        *,
        snapshot_ttl: timedelta,
    ):
        self.db = db
        self.connector = connector
        self.snapshot_ttl = snapshot_ttl

    def sync_chat(self, chat_id: int) -> None:
        identity = self.db.get_tax_identity(chat_id)
        if identity is None or identity["status"] != "VERIFIED":
            raise CcmaError("El chat no tiene un CUIT verificado")
        try:
            payload = self.connector.sync(chat_id, identity["represented_cuit"])
        except CcmaCredentialsRejected as exc:
            self.db.record_connection_failure(
                chat_id,
                "ARCA_CCMA",
                "CREDENTIALS_REQUIRED",
                FailureDetail(
                    "CREDENTIALS_REJECTED",
                    stage="ccma_authentication",
                ).to_json(),
            )
            raise
        except CcmaSessionRequired as exc:
            self.db.record_connection_failure(
                chat_id,
                "ARCA_CCMA",
                "LOGIN_REQUIRED",
                FailureDetail("AUTH_REQUIRED", stage="ccma_session").to_json(),
            )
            raise
        except ExternalUnavailable as exc:
            self.db.record_connection_failure(
                chat_id,
                "ARCA_CCMA",
                "EXTERNAL_UNAVAILABLE",
                failure_detail(exc).to_json(),
            )
            raise
        except ExternalRejected as exc:
            self.db.record_connection_failure(
                chat_id,
                "ARCA_CCMA",
                "UPSTREAM_ERROR",
                failure_detail(exc).to_json(),
            )
            raise
        except ExternalContractError as exc:
            self.db.record_connection_failure(
                chat_id,
                "ARCA_CCMA",
                "UNEXPECTED_RESPONSE",
                failure_detail(exc).to_json(),
            )
            raise
        except Exception as exc:
            self.db.record_connection_failure(
                chat_id,
                "ARCA_CCMA",
                "INTERNAL_ERROR",
                FailureDetail(
                    "INTERNAL_ERROR",
                    stage="ccma_sync",
                    code=exc.__class__.__name__,
                ).to_json(),
            )
            raise
        fetched_at = datetime.now(timezone.utc)
        payload_json = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        self.db.record_ccma_observation(
            chat_id,
            fetched_at.isoformat(),
            str(payload.get("calculated_on", "")),
            str(payload.get("debtor_total", "0")),
            payload_json,
        )
        self.db.upsert_live_snapshot(
            chat_id,
            "ARCA_CCMA",
            "account_status",
            fetched_at.isoformat(),
            (fetched_at + self.snapshot_ttl).isoformat(),
            payload_json,
        )
        self.db.record_connection_success(
            chat_id,
            "ARCA_CCMA",
            fetched_at.isoformat(),
        )


def _chat_ids(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as exc:
        raise SystemExit("CCMA_CHAT_IDS debe contener números separados por coma") from exc


def sync_portal_sources(
    chat_id: int,
    database: Database,
    ccma_worker: CcmaWorker,
    seti_worker: SetiPaymentsWorker | None,
    santa_fe_worker: SantaFeIibbWorker | None,
    iibb_payment_store: IibbPaymentStore,
) -> bool:
    ccma_ready = False
    try:
        ccma_worker.sync_chat(chat_id)
        ccma_ready = True
    except CcmaCredentialsRejected:
        database.clear_portal_access(chat_id)
        LOGGER.error("ARCA rechazó las credenciales guardadas para chat_id=%s", chat_id)
    except CcmaSessionRequired:
        LOGGER.warning("CCMA necesita validación manual para chat_id=%s", chat_id)
    except ExternalUnavailable as exc:
        LOGGER.warning(
            "Una dependencia externa no está disponible para chat_id=%s: %s",
            chat_id,
            exc,
        )
    except ExternalContractError as exc:
        LOGGER.error(
            "La integración externa devolvió un contrato inesperado para chat_id=%s: %s",
            chat_id,
            exc,
        )
    except ExternalRejected as exc:
        LOGGER.error(
            "La dependencia externa rechazó la consulta para chat_id=%s: %s",
            chat_id,
            exc,
        )
    except Exception:
        LOGGER.exception("Falló la sincronización CCMA para chat_id=%s", chat_id)

    if seti_worker is not None:
        try:
            seti_worker.sync_chat(chat_id)
        except Exception:
            LOGGER.exception("Falló la consulta de pagos de ARCA para chat_id=%s", chat_id)

    if santa_fe_worker is not None:
        try:
            santa_fe_worker.sync_chat(chat_id)
        except CcmaCredentialsRejected:
            database.clear_portal_access(chat_id)
            LOGGER.warning(
                "Ingresos Brutos rechazó las credenciales para chat_id=%s",
                chat_id,
            )
        except CcmaSessionRequired:
            LOGGER.warning(
                "Ingresos Brutos no pudo completar el ingreso para chat_id=%s; "
                "se conserva el acceso de ARCA verificado",
                chat_id,
            )
        except ExternalUnavailable as exc:
            LOGGER.warning(
                "Ingresos Brutos no está disponible para chat_id=%s: %s",
                chat_id,
                exc,
            )
        except ExternalContractError as exc:
            LOGGER.error(
                "La integración de Ingresos Brutos cambió para chat_id=%s: %s",
                chat_id,
                exc,
            )
        except ExternalRejected as exc:
            LOGGER.error(
                "Ingresos Brutos rechazó la consulta para chat_id=%s: %s",
                chat_id,
                exc,
            )
        except Exception:
            LOGGER.exception(
                "Falló la sincronización de Ingresos Brutos para chat_id=%s",
                chat_id,
            )

    iibb_payment_store.reconcile_generation(chat_id)
    iibb_payment_store.reconcile_paid(chat_id)

    return ccma_ready


def sync_initial_portal_sources(
    chat_id: int,
    database: Database,
    ccma_worker: CcmaWorker,
    seti_worker: SetiPaymentsWorker | None,
    santa_fe_worker: SantaFeIibbWorker | None,
    iibb_payment_store: IibbPaymentStore,
) -> bool:
    access_before = database.get_portal_access(chat_id)
    try:
        return sync_portal_sources(
            chat_id,
            database,
            ccma_worker,
            seti_worker,
            santa_fe_worker,
            iibb_payment_store,
        )
    finally:
        ready_at = datetime.now(timezone.utc).isoformat()
        if database.get_portal_access(chat_id) is None and access_before is not None:
            database.mark_portal_access_verified(
                chat_id,
                str(access_before["represented_cuit"]),
                str(access_before["verified_at"]),
            )
            database.set_bot_state(
                f"portal_access:clear_after_notification:{chat_id}",
                ready_at,
            )
        if database.get_portal_access(chat_id) is not None:
            database.mark_portal_access_ready(chat_id, ready_at)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sincronizador personal de CCMA")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--login", action="store_true")
    parser.add_argument("--chat-id", type=int)
    args = parser.parse_args()
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    database = Database(os.environ.get("TAX_MONITOR_DB", "/data/tax_monitor.sqlite3"))
    database.initialize()
    state = EncryptedBrowserState(
        os.environ.get("CCMA_SESSION_DIR", "/portal-state"),
        _encryption_key(),
    )
    credentials = EncryptedArcaCredentials(
        os.environ.get("CCMA_SESSION_DIR", "/portal-state"),
        _encryption_key(),
    )
    connector = CcmaBrowserConnector(state, credentials)
    worker = CcmaWorker(
        database,
        connector,
        snapshot_ttl=timedelta(
            seconds=int(os.environ.get("CCMA_SNAPSHOT_TTL_SECONDS", "86400"))
        ),
    )
    seti_worker = None
    if os.environ.get("ARCA_SETI_ENABLED", "true").strip().lower() in {
        "1",
        "true",
        "yes",
    }:
        seti_worker = SetiPaymentsWorker(
            database,
            BrowserSetiConnector(credentials),
            snapshot_ttl=timedelta(
                seconds=int(os.environ.get("ARCA_SETI_SNAPSHOT_TTL_SECONDS", "86400"))
            ),
        )
    santa_fe_worker = None
    iibb_payment_store = IibbPaymentStore(database)
    iibb_payment_store.recover_stale_jobs()
    iibb_payment_processor = None
    if os.environ.get("SANTA_FE_IIBB_ENABLED", "true").strip().lower() in {
        "1",
        "true",
        "yes",
    }:
        santa_fe_worker = SantaFeIibbWorker(
            database,
            SiatIibbConnector(credentials),
            snapshot_ttl=timedelta(
                seconds=int(os.environ.get("SANTA_FE_IIBB_SNAPSHOT_TTL_SECONDS", "86400"))
            ),
        )
        if os.environ.get("IIBB_PAYMENTS_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
        }:
            payment_chat_ids = frozenset(
                _chat_ids(
                    os.environ.get("IIBB_PAYMENT_CHAT_IDS", "").strip()
                    or os.environ.get("INVOICE_EMISSION_CHAT_IDS", "")
                )
            )
            if payment_chat_ids and seti_worker is not None:
                iibb_payment_processor = IibbPaymentProcessor(
                    iibb_payment_store,
                    SiatIibbConnector(credentials),
                    payment_chat_ids,
                    seti_sync=lambda chat_id: seti_worker.sync_chat(chat_id, require_ccma=False),
                )
            else:
                LOGGER.warning("La generación de VEP requiere chats autorizados y ARCA_SETI_ENABLED=true")
    configured = _chat_ids(
        os.environ.get("CCMA_CHAT_IDS", "")
        or os.environ.get("INVOICE_EMISSION_CHAT_IDS", "")
    )
    chat_ids = (args.chat_id,) if args.chat_id is not None else configured
    if not chat_ids:
        raise SystemExit("Falta configurar CCMA_CHAT_IDS")

    if args.login:
        for chat_id in chat_ids:
            identity = database.get_tax_identity(chat_id)
            if identity is None or identity["status"] != "VERIFIED":
                raise SystemExit(f"El chat {chat_id} no tiene un CUIT verificado")
            connector.login(chat_id, identity["represented_cuit"])
        return

    enrollment_server = None
    if os.environ.get("ARCA_ENROLLMENT_ENABLED", "true").strip().lower() in {
        "1",
        "true",
        "yes",
    }:
        from .enrollment import ArcaEnrollmentServer

        enrollment_server = ArcaEnrollmentServer(
            (
                os.environ.get("ARCA_ENROLLMENT_BIND", "0.0.0.0"),
                int(os.environ.get("ARCA_ENROLLMENT_PORT", "8090")),
            ),
            database,
            connector,
            enrollment_url=os.environ.get("ARCA_ENROLLMENT_BASE_URL", ""),
            on_verified=lambda chat_id: sync_initial_portal_sources(
                chat_id,
                database,
                worker,
                seti_worker,
                santa_fe_worker,
                iibb_payment_store,
            ),
        )
        enrollment_server.start()
        LOGGER.info("Alta privada de ARCA disponible en el puerto %s", enrollment_server.server_port)

    interval = int(os.environ.get("CCMA_SYNC_INTERVAL_SECONDS", "21600"))
    running = True

    def stop(_signum, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    next_sync = 0.0
    while running:
        if iibb_payment_processor is not None:
            iibb_payment_processor.process_one()
            iibb_payment_store.expire_generated(datetime.now(ARGENTINA_TIMEZONE).date())
        now = time.monotonic()
        if now < next_sync:
            time.sleep(1)
            continue
        for chat_id in chat_ids:
            sync_portal_sources(
                chat_id,
                database,
                worker,
                seti_worker,
                santa_fe_worker,
                iibb_payment_store,
            )
        if args.once:
            return
        next_sync = time.monotonic() + max(1, interval)


if __name__ == "__main__":
    main()
