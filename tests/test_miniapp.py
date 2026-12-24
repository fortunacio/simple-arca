import hmac
import json
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPConnection
from unittest.mock import Mock
from urllib.parse import urlencode

from contador_ai.health import SOURCE_POLICIES
from contador_ai.iibb_payment import IibbPaymentBotService, IibbPaymentProcessor, IibbPaymentStore
from contador_ai.invoice_bot import InvoiceBotService
from contador_ai.miniapp.api import MiniApp, UserError
from contador_ai.miniapp.server import authenticate, origin_for, start_server, stop_server
from contador_ai.notifications import NotificationBatch, NotificationDelivery
from contador_ai.service import TaxMonitorService
from contador_ai.telegram import TelegramClient
from tests import test_invoice_mvp, test_iibb_payment
from tests.passkey_fixture import Authenticator


TOKEN = "fixture-only"
ORIGIN = "https://app.example.test"
USER = {"id": 1001, "first_name": "Fede"}


def signed(user=USER, **extra):
    fields = dict(user=json.dumps(user), auth_date=str(int(time.time())), query_id="fixture")
    fields.update(extra)
    text = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    fields["hash"] = hmac.digest(key, text.encode(), "sha256").hex()
    return urlencode(fields)


class MiniAppTest(unittest.TestCase):
    def setUp(self):
        fixture = test_invoice_mvp.InvoiceMvpTest()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.db = fixture.db
        self.service = TaxMonitorService(
            self.db, today=date(2026, 8, 5), live_synchronizers={k: lambda _: None for k in SOURCE_POLICIES},
            arca_enrollment_base_url="http://test.example.ts.net:8091",
        )
        self.store = IibbPaymentStore(self.db)
        self.connector = test_iibb_payment.FakeConnector()
        self.worker = IibbPaymentProcessor(self.store, self.connector)
        self.client = TelegramClient(
            TOKEN, self.db, self.service, frozenset({1001, 1002}),
            invoice_bot=InvoiceBotService(fixture.store, fixture.gateway()),
            iibb_payment_bot=IibbPaymentBotService(self.store, frozenset({1001}), enabled=True),
            miniapp_url=ORIGIN,
        )
        self.client.request = Mock(return_value={})
        self.client.send_document = Mock()
        self.app = MiniApp(self.client)
        self.sf = {"account": "131-123456-7", "vepai": {"payments": []},
                   "next_obligation": {"period": "2026-07", "amount": "42882.00", "due_date": "2026-08-20"}}
        self.snapshot("SANTA_FE_IIBB", self.sf)
        self.seti()

    def snapshot(self, key, data, hours=0):
        now = self.service.now - timedelta(hours=hours)
        self.db.upsert_live_snapshot(1001, key, SOURCE_POLICIES[key].snapshot_kind, now.isoformat(),
                                     (now + timedelta(days=1)).isoformat(), json.dumps(data))

    def seti(self):
        now = datetime.now(timezone.utc)
        self.db.upsert_live_snapshot(
            1001, "ARCA_SETI", "payment_status", now.isoformat(), (now+timedelta(hours=1)).isoformat(),
            json.dumps(dict(complete=True, represented_cuit="20383717419", query_started_at=now.isoformat(), veps=[])))

    def call(self, action, **args):
        return self.app.handle(USER, dict(action=action, **args))

    def approved(self, action, **args):
        device = Authenticator(ORIGIN)
        device.enroll(self.app, self.call("enroll")["private_url"])
        token = self.call(action, **args)["approval"]
        device.sign(self.app, token)
        return self.call(action, approval=token, **args)

    def test_authentication(self):
        self.assertEqual(authenticate(signed(signature="test"), TOKEN, {1001}), USER)
        for payload in ("", signed()+ "&user=x", signed().replace("Fede", "Otro"), signed({"id": 1002}),
                        signed(auth_date="1"), signed(chat_type="group"), signed(auth_date=str(int(time.time())+120))):
            with self.assertRaises(PermissionError):
                authenticate(payload, TOKEN, {1001})
        self.assertEqual(origin_for(ORIGIN+"/"), ORIGIN)
        for url in ("http://example.com", ORIGIN + "/app", ORIGIN+"?x=y", "https://x@h.example"):
            with self.assertRaises(SystemExit):
                origin_for(url)

    def test_http_boundary(self):
        server = start_server(self.client, TOKEN, host="127.0.0.1", port=0)
        self.addCleanup(stop_server, server)

        def http(method, path, raw="", origin=ORIGIN):
            conn = HTTPConnection("127.0.0.1", int(server.effective_port), timeout=3)
            try:
                headers = {"Authorization": "tma "+raw, "Origin": origin, "Content-Type": "application/json"}
                conn.request(method, path, json.dumps({"action": "state", "chat_id": 1002}), headers)
                res = conn.getresponse()
                self.assertEqual(res.headers["Cache-Control"], "no-store")
                return res.status, res.read()
            finally:
                conn.close()

        for path in ("/", "/?view=payments", "/app.js", "/app.css", "/health", "/passkey", "/passkey.js"):
            code, payload = http("GET", path)
            self.assertEqual(code, 200)
            self.assertEqual(http("HEAD", path), (200, b""))
            self.assertNotIn(TOKEN.encode(), payload)
        self.assertEqual(http("GET", "/../server.py")[0], 404)
        self.assertEqual(http("POST", "/api")[0], 401)
        self.assertEqual(http("POST", "/passkey")[0], 403)
        self.assertEqual(http("POST", "/api", signed(), "https://other.test")[0], 403)
        code, payload = http("POST", "/api", signed())
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(payload)["connected"])
        self.assertNotIn(b"20383717419", payload)
        self.assertNotIn(b"131-123456", payload)

    def test_disconnected_and_read_only(self):
        other = {"id": 1002}
        self.assertFalse(self.app.handle(other, {"action": "state"})["connected"])
        self.db.ensure_user(1002)
        self.db.set_pending_tax_identity(1002, "20123456786", "production")
        self.db.mark_tax_identity_verified(1002)
        self.assertFalse(self.app.handle(other, {"action": "state"})["emit"])
        self.assertEqual(self.app.handle(other, {"action": "invoices"})["items"], [])
        for action in ("templates", "quote", "lookup", "issue", "send", "pdf"):
            with self.assertRaises(PermissionError):
                self.app.handle(other, dict(action=action, kind="invoice", id=1))
        self.client.send_document.assert_not_called()

    def test_first_connection_from_miniapp(self):
        other = {"id": 1002}
        self.service.live_synchronizers["ARCA_PROFILE"] = self.db.mark_tax_identity_verified
        result = self.app.handle(other, dict(action="connect", cuit="20123456786"))
        self.assertTrue(result["url"].startswith("http://test.example.ts.net:8091/arca/setup/"))
        self.assertTrue(self.app.handle(other, {"action": "state"})["connected"])
        with self.assertRaises(UserError):
            self.app.handle(other, dict(action="connect", cuit="20383717419"))

    def test_setup_and_disconnect(self):
        self.assertNotIn("url", self.call("state"))
        self.assertTrue(self.call("access")["url"].startswith("http://test.example.ts.net:8091/arca/setup/"))
        with self.assertRaises(UserError):
            self.call("disconnect")
        self.approved("disconnect", confirm=True)
        self.assertNotIn("sf", self.call("state"))
        with self.assertRaises(PermissionError):
            self.call("invoices")

    def test_dfe_and_incomplete_projection(self):
        self.snapshot("ARCA_DFE", {"communications": [dict(subject="Prueba", body="NO", has_attachment=True)]})
        self.snapshot("ARCA_INVOICES", {"monthly_totals": [{"period": "2026-07", "total": "3000"}]})
        s = self.call("state")
        self.assertEqual(s["messages"], [dict(subject="Prueba", has_attachment=True)])
        self.assertNotIn("category", s["billing"]["forecast"])
        self.assertTrue(s["billing"]["forecast"]["missing"])

    def test_invoice_review_issue_and_repeat(self):
        draft = self.call("template", id=self.call("templates")["items"][0]["id"])
        args = dict(id=draft["id"], description="Servicios", total="1280,50", service_from="2026-08-01",
                    service_to="2026-08-31", due_date="2026-09-01")
        first = self.call("review", **args)
        self.assertEqual(first["receiver_name"], "CONCEPT DESIGN S.A.")
        review = self.call("review", **dict(args, total="1599"))
        self.assertFalse(review["duplicate"])
        for confirm, rev in ((False, review["revision"]), (True, first["revision"])):
            with self.assertRaises(UserError):
                self.call("issue", confirm=confirm, id=draft["id"], revision=rev)
        result = self.approved("issue", confirm=True, id=draft["id"], revision=review["revision"])
        self.assertTrue(result["sent"])
        self.assertEqual(self.client.send_document.call_count, 1)
        self.assertTrue(self.call("pdf", kind="invoice", id=result["id"]).startswith(b"%PDF"))
        self.assertEqual(self.call("state")["billing"]["months"]["2026-08"], 1599)
        with self.assertRaises(UserError):
            self.call("issue", confirm=True, id=draft["id"], revision=review["revision"])
        repeated = self.call("repeat", id=result["id"])
        duplicate = self.call("review", **dict(args, id=repeated["id"], total="1599"))
        self.assertTrue(duplicate["duplicate"])
        with self.assertRaises(UserError):
            self.call("issue", confirm=True, id=repeated["id"], revision=duplicate["revision"])
        self.call("discard", id=repeated["id"])
        self.assertEqual(self.call("invoices")["drafts"], [])

    def test_receiver_changed_after_review(self):
        draft = self.call("template", id=self.call("templates")["items"][0]["id"])
        review = self.call("review", **draft)
        gateway = self.client.invoice_bot.gateway
        refresh = gateway.refresh_client
        gateway.refresh_client = lambda *a: dict(refresh(*a), name="OTRA RAZÓN SOCIAL")
        with self.assertRaises(UserError):
            self.approved("issue", id=draft["id"], revision=review["revision"], confirm=True)
        self.assertEqual(gateway.wsfe.requests, [])
        self.client.send_document.assert_not_called()

    def test_failed_delivery_never_reissues(self):
        draft = self.call("template", id=self.call("templates")["items"][0]["id"])
        review = self.call("review", **draft)
        self.client.send_document.side_effect = TimeoutError()
        args = dict(id=draft["id"], revision=review["revision"], confirm=True)
        invoice = self.approved("issue", **args)
        self.assertFalse(invoice["sent"])
        with self.assertRaises(UserError):
            self.call("issue", **args)
        self.client.send_document.side_effect = None
        self.assertTrue(self.call("send", kind="invoice", id=invoice["id"])["sent"])
        self.assertEqual(len(self.client.invoice_bot.gateway.wsfe.requests), 1)

    def test_failed_quote_is_safe_to_retry_and_hides_remote_errors(self):
        for _ in range(2):
            job = self.call("quote", period="2026-07", network="1002")
            self.store.claim_next()
            self.store.failed(job["id"], "siat_quote_action: PRIVATE_DETAILS")
        jobs = self.call("state")["sf"]["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["status"], "ERROR")
        self.assertEqual(jobs[0]["stage"], "siat_quote_action")
        self.assertNotIn("PRIVATE_DETAILS", str(jobs))
        self.assertEqual(self.connector.generation_calls, 0)

    def test_payment_appearing_during_review_blocks_generation(self):
        j = self.call("quote", period="2026-07", network="1001")
        self.worker.process_one()
        q = self.call("poll", id=j["id"])
        self.sf["vepai"]["payments"] = [{"period": j["period"], "amount": "42882.00"}]
        self.snapshot("SANTA_FE_IIBB", self.sf)
        state = self.call("state")
        self.assertNotIn("due", state["sf"])
        self.assertTrue(state["sf"]["jobs"][0]["period_paid"])
        self.assertEqual(state["agenda"], [])
        with self.assertRaises(UserError):
            self.call("generate", period=j["period"], id=j["id"], version=q["version"], confirm=True)
        self.assertEqual(self.connector.generation_calls, 0)

    def test_unknown_generation_blocks_retry(self):
        args = dict(period="2026-07", network="1001")
        j = self.call("quote", **args)
        self.worker.process_one()
        q = self.call("poll", id=j["id"])
        self.connector.generation_error = TimeoutError()
        self.approved("generate", period=j["period"], id=j["id"], version=q["version"], confirm=True)
        self.worker.process_one()
        result = self.call("quote", **args)
        self.assertEqual(result["id"], j["id"])
        self.assertEqual(result["status"], "UNKNOWN")
        with self.assertRaises(UserError):
            self.call("generate", period=j["period"], id=j["id"], version=q["version"], confirm=True)
        self.assertEqual(self.connector.generation_calls, 1)

    def test_quote_generate_and_receipt(self):
        job = self.call("quote", period="2026-07", network="1002")
        self.assertEqual(self.call("quote", period="2026-07", network="1002")["id"], job["id"])
        self.worker.process_one()
        quoted = self.call("poll", id=job["id"])
        self.client.run_iibb_payment_notifications()
        self.client.request.assert_not_called()
        args = dict(id=job["id"], period=job["period"], version=quoted["version"])
        with self.assertRaises(UserError):
            self.call("generate", **args)
        self.approved("generate", confirm=True, **args)
        self.worker.process_one()
        done = self.call("poll", id=job["id"])
        self.assertEqual(done["status"], "GENERATED")
        self.assertEqual(self.call("pdf", kind="vep", id=job["id"]), b"%PDF-test")
        self.client.run_iibb_payment_notifications()
        self.client.send_document.assert_called_once()
        with self.assertRaises(UserError):
            self.call("generate", confirm=True, **args)
        self.assertEqual(self.connector.generation_calls, 1)

    def test_changed_quote_and_stale_data(self):
        j = self.call("quote", period="2026-07", network="1001")
        self.worker.process_one()
        q = self.call("poll", id=j["id"])
        self.store.request_generation(j["id"], 1001)
        self.store.claim_next()
        self.store.quote_succeeded(j["id"], dict(test_iibb_payment.QUOTE, total="43000.00"), changed=True)
        self.assertEqual(self.store.request_generation(j["id"], 1001, version=q["version"])["status"], "QUOTED")
        with self.assertRaises(UserError):
            self.call("generate", period=j["period"], id=j["id"], version=q["version"], confirm=True)
        self.snapshot("SANTA_FE_IIBB", self.sf, hours=25)
        with self.assertRaises(UserError):
            self.call("quote", period=j["period"], network="1001")

    def test_menu_and_old_buttons(self):
        self.client.set_commands()
        calls = self.client.request.call_args_list
        menu = next(c.args[1] for c in calls if c.args[0]=="setChatMenuButton")
        self.assertEqual(json.loads(menu["menu_button"])["web_app"]["url"], ORIGIN+"/")
        self.client.request.reset_mock()
        self.client.request.side_effect = [[
            dict(update_id=11, callback_query=dict(id="123", message=dict(chat={"id":1001}, message_id=5),
                                                    data="iibbpay:confirm:bad")),
            dict(update_id=12, message=dict(chat={"id":1001}, text="/facturas")),
        ], True, True]
        self.client.poll_once()
        self.assertEqual(self.client.request.call_args_list[1].args[0], "answerCallbackQuery")
        button = json.loads(self.client.request.call_args.args[1]["reply_markup"])["inline_keyboard"][0][0]
        self.assertEqual(button["web_app"]["url"], ORIGIN+"/?view=bills")

    def test_menu_rollback(self):
        self.client.set_commands()
        self.client.request.reset_mock()
        self.client.miniapp_url = ""
        self.client.set_commands()
        calls = self.client.request.call_args_list
        menus = [json.loads(c.args[1]["menu_button"]) for c in calls if c.args[0] == "setChatMenuButton"]
        self.assertEqual(menus, [{"type": "commands"}] * 2)
        self.assertEqual(sum(c.args[0] == "setMyCommands" for c in calls), 2)

    def test_notifications_link_to_the_matching_section(self):
        monitor = self.client.notification_monitor = Mock()
        for key, view in (("health:ARCA_CCMA:problem", "sources"), ("portal-access", "access"),
                          ("confirmed:iibb:1", "history"), ("dfe:1", "inbox"), ("due:arca_ccma:1", "agenda")):
            batch = NotificationBatch("Revisá /resumen.", (NotificationDelivery(key, "v1"),))
            monitor.check_chat.side_effect = [batch, None]
            self.assertEqual(self.client.run_monitor_once(), 1)
            payload = self.client.request.call_args.args[1]
            self.assertNotIn("/resumen", payload["text"])
            button = json.loads(payload["reply_markup"])["inline_keyboard"][0][0]
            self.assertEqual(button["web_app"]["url"], ORIGIN+"/?view="+view)
