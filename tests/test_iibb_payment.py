from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import httpx

from contador_ai.db import Database
from contador_ai.external import ExternalContractError
from contador_ai.telegram import TelegramClient
from contador_ai.iibb_payment import (
    IibbPaymentBotService,
    IibbPaymentProcessor,
    IibbPaymentStore,
    PAYMENT_URL,
)
from contador_ai.santa_fe import (
    IibbGenerationUnknown,
    IibbQuoteChanged,
    REGSIM_AJAX_HEADERS,
    SantaFeIibbConnector,
    SantaFeIibbError,
)
from contador_ai.arca_http_auth import ArcaHttpLogin


QUOTE = {
    "period": "2026-07",
    "due_date": "2026-08-20",
    "payment_date": "2026-08-06",
    "principal": "42882.00",
    "interest": "0.00",
    "total": "42882.00",
}


class FakeConnector:
    def __init__(self):
        self.quote_calls = 0
        self.generation_calls = 0
        self.quote_result = dict(QUOTE)
        self.generation_error = None
        self.preparation_error = None

    def quote_payment(self, *args, **kwargs):
        self.quote_calls += 1
        return dict(self.quote_result)

    def generate_vep(self, *args, **kwargs):
        if self.preparation_error:
            raise self.preparation_error
        if kwargs.get("before_emit"):
            kwargs["before_emit"]()
        self.generation_calls += 1
        if self.generation_error:
            raise self.generation_error
        return {
            "vep_number": "1234567890",
            "quote": dict(self.quote_result),
            "pdf": b"%PDF-test",
        }


class FakeResponse:
    def __init__(self, text="", content=None, *, status_code=200, url="https://example.test"):
        self.text = text
        self.content = text.encode() if content is None else content
        self.status_code = status_code
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("POST", self.url)
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}", request=request, response=response
            )


class FakeHttpClient:
    def __init__(self, *, generation_status=200):
        self.posts = []
        self.generation_status = generation_status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def post(self, url, data, headers=None):
        self.posts.append((url, data, headers or {}))
        if "actualizarPeriodoVep" in url:
            return FakeResponse(
                '<input id="fe_vencimi_periodo_vep" value="20/08/2026">'
                '<input id="importe_periodo_vep" value="42882,00">'
            )
        if "actualizarInteres" in url:
            return FakeResponse("0.00")
        if "liquidar_VEP" in url:
            return FakeResponse("1234567890", status_code=self.generation_status, url=url)
        return FakeResponse("ok")

    def get(self, url):
        if "imprimirVEP" in url:
            return FakeResponse(content=b"%PDF-official")
        return FakeResponse(
            '<input id="nro_cuenta_iibb_vep" value="1311234567">',
            url=url,
        )


class ConnectorUnderTest(SantaFeIibbConnector):
    def __init__(self, client):
        self.client = client
        self.timeout = 30

    def _login(self, chat_id, represented_cuit, system):
        return ArcaHttpLogin([], "https://www.santafe.gob.ar/", "")

    def _client(self, login):
        return self.client


class IibbPaymentTest(TestCase):
    def setUp(self):
        self.tempdir = TemporaryDirectory()
        self.db = Database(Path(self.tempdir.name) / "test.sqlite3")
        self.db.initialize()
        self.db.ensure_user(1001)
        self.db.set_pending_tax_identity(1001, "20123456786", "production")
        self.db.mark_tax_identity_verified(1001)
        fetched_at = datetime.now(timezone.utc)
        self.db.upsert_live_snapshot(
            1001,
            "SANTA_FE_IIBB",
            "account_status",
            fetched_at.isoformat(),
            (fetched_at + timedelta(days=1)).isoformat(),
            json.dumps(
                {
                    "account": "131-123456-7",
                    "next_obligation": {
                        "period": "2026-07",
                        "due_date": "2026-08-20",
                        "amount": "42882.00",
                    },
                    "vepai": {"status": "AVAILABLE", "payments": []},
                }
            ),
        )
        self.store = IibbPaymentStore(self.db)
        self.connector = FakeConnector()
        self.processor = IibbPaymentProcessor(self.store, self.connector)
        self.bot = IibbPaymentBotService(self.store, frozenset({1001}), enabled=True)
        self.seti_snapshot([])

    def tearDown(self):
        self.tempdir.cleanup()

    def request(self):
        return self.store.request_quote(
            chat_id=1001,
            represented_cuit="20123456786",
            account="131-123456-7",
            period="2026-07",
            network_id="1002",
            payment_date=date(2026, 8, 6),
        )

    def seti_snapshot(self, items, **overrides):
        now = datetime.now(timezone.utc)
        payload = {"represented_cuit": "20123456786", "complete": True,
                   "query_started_at": now.isoformat(), "veps": items}
        payload.update(overrides)
        self.db.upsert_live_snapshot(
            1001, "ARCA_SETI", "payment_status", now.isoformat(),
            (now + timedelta(hours=1)).isoformat(), json.dumps(payload),
        )

    @staticmethod
    def existing_vep(**overrides):
        result = {"number": "1234567890", "status": "UNKNOWN", "seti_state": 1,
                  "description": "SF-RGS07/26", "tax_type": "SANTA_FE_IIBB",
                  "tax_period": "2026-07", "amount": "42882.00", "payment_entity": "BANELCO"}
        result.update(overrides)
        return result

    def uncertain_draft(self, **kwargs):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row["id"], 1001)
        claimed = self.store.claim_next()
        self.assertEqual(claimed["status"], "GENERATING")
        self.store.generation_unknown(row["id"], "respuesta perdida", **kwargs)
        return row

    def test_complete_flow_requires_quote_and_explicit_confirmation(self):
        row = self.request()
        self.assertEqual(row["status"], "QUOTE_REQUESTED")
        self.assertTrue(self.processor.process_one())
        quoted = self.store.get(row["id"])
        self.assertEqual(quoted["status"], "QUOTED")
        self.assertEqual(quoted["total"], "42882.00")

        reply = self.bot.render(quoted)
        self.assertIn("Generar VEP", str(reply.keyboard))
        self.assertIn("Transacciones → Pago de Servicios → Nuevo pago", reply.text)
        self.store.request_generation(row["id"], 1001)
        self.assertTrue(self.processor.process_one())

        generated = self.store.get(row["id"])
        self.assertEqual(generated["status"], "GENERATED")
        self.assertEqual(generated["vep_number"], "1234567890")
        reply = self.bot.render(generated)
        self.assertEqual(reply.document, b"%PDF-test")
        self.assertIn(PAYMENT_URL, str(reply.keyboard))
        self.assertIn("puede tardar al menos 3 horas", reply.text)

    def test_recovers_missing_pdf_from_seti_without_reissuing_or_inventing_expiration(self):
        row = self.uncertain_draft()
        self.seti_snapshot([self.existing_vep()])
        self.assertEqual(self.store.reconcile_generation(1001), 1)
        recovered = self.store.get(row["id"])
        self.assertEqual(recovered["status"], "GENERATED")
        self.assertEqual(recovered["vep_number"], "1234567890")
        self.assertIsNone(recovered["vep_expires_on"])
        reply = self.bot.render(recovered)
        self.assertIn("confirmado en ARCA", reply.text)
        self.assertIn("1234567890", reply.text)
        self.assertIn("vigencia", reply.text)
        self.assertIsNone(reply.document)
        self.assertEqual(self.store.expire_generated(date(2030, 1, 1)), 0)
        self.store.request_generation(row["id"], 1001)
        self.assertFalse(self.processor.process_one())
        self.assertEqual(self.connector.generation_calls, 0)
        self.assertEqual(self.store.reconcile_generation(1001), 0)
        with self.db.connect() as connection:
            count = connection.execute(
                "SELECT count(*) FROM iibb_payment_events WHERE event_type='GENERATION_RECONCILED'"
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_existing_vep_is_reused_before_sending_a_generation(self):
        row = self.request()
        self.processor.process_one()
        self.seti_snapshot([self.existing_vep()])
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "GENERATED")
        self.assertEqual(self.connector.generation_calls, 0)

    def test_preflight_blocks_existing_veps_with_other_values(self):
        row = self.request()
        self.processor.process_one()
        self.seti_snapshot([self.existing_vep(amount="1.00")])
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "UNKNOWN")
        self.assertEqual(self.connector.generation_calls, 0)

    def test_recovery_rejects_wrong_or_ambiguous_official_values(self):
        row = self.uncertain_draft()
        cases = [
            {"amount": "1.00"}, {"amount": "NaN"}, {"amount": "not-money"},
            {"description": "MONOTRIBUTO"}, {"number": "invalid"},
            {"tax_period": "2026-08"}, {"tax_type": "ARCA"},
            {"payment_entity": "LINK"}, {"seti_state": 3},
            {"status": "PAID"}, {"is_consolidated": True}, {"is_sub_vep": True},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                self.seti_snapshot([self.existing_vep(**changes)])
                self.assertEqual(self.store.reconcile_generation(1001), 0)
                self.assertEqual(self.store.get(row["id"])["status"], "UNKNOWN")
        self.seti_snapshot([self.existing_vep(), self.existing_vep(number="1234567891", amount="1.00")])
        self.assertEqual(self.store.reconcile_generation(1001), 0)

    def test_recovery_requires_fresh_complete_identity_scoped_data_after_the_attempt(self):
        row = self.uncertain_draft()
        for changes in [
            {"complete": False}, {"represented_cuit": "20999999999"},
            {"query_started_at": "2026-01-01T00:00:00+00:00"},
            {"query_started_at": datetime.now().isoformat()},
            {"query_started_at": "broken"}, {"veps": [None]},
            {"query_started_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
        ]:
            with self.subTest(changes=changes):
                self.seti_snapshot([self.existing_vep()], **changes)
                self.assertEqual(self.store.reconcile_generation(1001), 0)
        # A still-fresh query taken before emission cannot resolve its outcome.
        self.seti_snapshot([self.existing_vep()], query_started_at=(
            datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
        self.assertEqual(self.store.reconcile_generation(1001), 0)
        self.db.set_pending_tax_identity(1001, "20999999999", "production")
        self.db.mark_tax_identity_verified(1001)
        self.seti_snapshot([self.existing_vep()], represented_cuit="20999999999")
        self.assertEqual(self.store.reconcile_generation(1001), 0)
        self.assertEqual(self.store.get(row["id"])["status"], "UNKNOWN")

    def test_recovery_preserves_unvalidated_pdf_as_evidence_without_delivering_it(self):
        document = b"%PDF-invalid\n%%EOF"
        row = self.uncertain_draft(pdf=document)
        self.seti_snapshot([self.existing_vep()])
        self.assertEqual(self.store.reconcile_generation(1001), 1)
        recovered = self.store.get(row["id"])
        self.assertEqual(recovered["official_pdf"], document)
        self.assertIsNone(self.bot.render(recovered).document)

    def test_seti_can_confirm_payment_when_both_pdf_and_local_number_are_missing(self):
        row = self.uncertain_draft()
        self.seti_snapshot([self.existing_vep(seti_state=2, status="PAID")])
        self.assertEqual(self.store.reconcile_generation(1001), 1)
        self.assertEqual(self.store.get(row["id"])["status"], "PAID")

    def test_delayed_visibility_is_rechecked_with_backoff_without_another_post(self):
        row = self.request()
        self.processor.process_one()
        self.connector.generation_error = IibbGenerationUnknown("respuesta perdida")
        queries = []
        def refresh(chat_id):
            queries.append(chat_id)
            self.seti_snapshot([self.existing_vep()] if len(queries) >= 3 else [])
        processor = IibbPaymentProcessor(self.store, self.connector, seti_sync=refresh)
        self.store.request_generation(row["id"], 1001)
        with patch("contador_ai.iibb_payment.time.monotonic", return_value=100):
            processor.process_one()
            self.assertEqual(len(queries), 2)
            self.assertEqual(self.store.get(row["id"])["status"], "UNKNOWN")
            for _ in range(5):
                processor.process_one()
            self.assertEqual(len(queries), 2)
        with patch("contador_ai.iibb_payment.time.monotonic", return_value=131):
            processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "GENERATED")
        self.assertEqual(self.connector.generation_calls, 1)

    def test_seti_outage_before_emission_does_not_send_a_post(self):
        row = self.request()
        self.processor.process_one()
        def unavailable(chat_id):
            raise RuntimeError("SETI unavailable")
        processor = IibbPaymentProcessor(self.store, self.connector, seti_sync=unavailable)
        self.store.request_generation(row["id"], 1001)
        processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "QUOTED")
        self.assertEqual(self.connector.generation_calls, 0)

    def test_unexpected_error_during_generation_never_reenables_confirmation(self):
        row = self.request()
        self.processor.process_one()
        self.connector.generation_error = RuntimeError("interrupted")
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "UNKNOWN")
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.assertEqual(self.connector.generation_calls, 1)

    def test_preparation_failure_before_post_allows_a_safe_new_confirmation(self):
        row = self.request()
        self.processor.process_one()
        self.connector.preparation_error = RuntimeError("failed before submission")
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "QUOTED")
        self.assertEqual(self.connector.generation_calls, 0)
        self.connector.preparation_error = None
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "GENERATED")
        self.assertEqual(self.connector.generation_calls, 1)

    def test_a_stale_worker_cannot_emit_after_its_generation_was_recovered(self):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row["id"], 1001)
        def recovered_elsewhere(row_id):
            self.store.generation_unknown(row_id, "another worker recovered the job")
            raise RuntimeError("not owned anymore")
        with patch.object(self.store, "emission_started", side_effect=recovered_elsewhere):
            self.processor.process_one()
        self.assertEqual(self.connector.generation_calls, 0)
        self.assertEqual(self.store.get(row["id"])["status"], "UNKNOWN")

    def test_restart_recovers_stale_generation_even_after_the_first_worker_iteration(self):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row["id"], 1001)
        self.store.claim_next()
        with self.db.connect() as connection:
            connection.execute("UPDATE iibb_payment_drafts SET updated_at=datetime('now','-11 minutes') WHERE id=?",
                               (row["id"],))
        processor = IibbPaymentProcessor(
            self.store, self.connector,
            seti_sync=lambda chat_id: self.seti_snapshot([self.existing_vep()]),
        )
        processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "GENERATED")
        self.assertEqual(self.connector.generation_calls, 0)

    def test_account_format_and_paid_records_cannot_bypass_duplicate_protection(self):
        row = self.request()
        same = self.store.request_quote(
            chat_id=1001, represented_cuit="20123456786", account="1311234567",
            period="2026-07", network_id="1001", payment_date=date(2026, 8, 6),
        )
        self.assertEqual(row["id"], same["id"])
        with self.db.connect() as connection:
            connection.execute("UPDATE iibb_payment_drafts SET status='PAID' WHERE id=?", (row["id"],))
        self.assertEqual(self.store.active_for_period(1001, "131-123456-7", "2026-07")["id"], row["id"])

    def test_a_late_notification_ack_cannot_hide_the_recovered_vep(self):
        row = self.uncertain_draft()
        _, _, _, old_version = self.bot.pending_replies()[0]
        self.seti_snapshot([self.existing_vep()])
        self.store.reconcile_generation(1001)
        self.store.mark_notified(row["id"], old_version)
        pending = self.bot.pending_replies()
        self.assertEqual(len(pending), 1)
        _, _, reply, version = pending[0]
        self.assertIn("confirmado en ARCA", reply.text)
        self.store.mark_notified(row["id"], version)
        self.assertEqual(self.bot.pending_replies(), [])

    def test_ambiguous_recovery_requests_review_once_without_repeated_notifications(self):
        row = self.uncertain_draft()
        self.seti_snapshot([self.existing_vep(), self.existing_vep(number="1234567891")])
        self.assertEqual(self.store.reconcile_generation(1001), 0)
        self.assertIn("no puedo asociarlos con seguridad", self.bot.render(self.store.get(row["id"])).text)
        _, _, _, version = self.bot.pending_replies()[0]
        self.store.mark_notified(row["id"], version)
        self.store.reconcile_generation(1001)
        self.assertEqual(self.bot.pending_replies(), [])

    def test_concurrent_recovery_records_the_confirmation_only_once(self):
        row = self.uncertain_draft()
        self.seti_snapshot([self.existing_vep()])
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.store.reconcile_generation(1001), range(2)))
        self.assertEqual(sorted(results), [0, 1])
        self.assertEqual(self.store.get(row["id"])["status"], "GENERATED")

    def test_timeout_is_recovered_immediately_when_seti_already_has_the_vep(self):
        row = self.request()
        self.processor.process_one()
        self.connector.generation_error = IibbGenerationUnknown(
            "response lost", diagnostic={"stage": "emission_transport", "error": "ReadTimeout"},
        )
        queries = []
        def refresh(chat_id):
            queries.append(chat_id)
            self.seti_snapshot([self.existing_vep()] if len(queries) > 1 else [])
        processor = IibbPaymentProcessor(self.store, self.connector, seti_sync=refresh)
        self.store.request_generation(row["id"], 1001)
        processor.process_one()
        self.assertEqual(self.store.get(row["id"])["status"], "GENERATED")
        self.assertEqual(self.connector.generation_calls, 1)
        with self.db.connect() as connection:
            error = connection.execute(
                "SELECT payload_json FROM iibb_payment_events WHERE draft_id=? AND event_type='UNKNOWN'",
                (row["id"],),
            ).fetchone()[0]
        self.assertEqual(json.loads(error)["diagnostic"]["error"], "ReadTimeout")

    def test_payment_reconciliation_cannot_confirm_a_previous_identitys_draft(self):
        row = self.uncertain_draft(vep_number="1234567890")
        self.db.set_pending_tax_identity(1001, "20999999999", "production")
        self.db.mark_tax_identity_verified(1001)
        self.seti_snapshot([self.existing_vep(status="PAID", seti_state=2)], represented_cuit="20999999999")
        self.assertEqual(self.store.reconcile_paid(1001), 0)
        self.assertEqual(self.store.get(row["id"])["status"], "UNKNOWN")

    def test_each_network_has_specific_non_invented_next_steps(self):
        from contador_ai.iibb_payment import NETWORK_GUIDANCE, NETWORK_HELP_URLS

        self.assertEqual(set(NETWORK_GUIDANCE), {"1001", "1002", "1003"})
        self.assertEqual(set(NETWORK_HELP_URLS), {"1001", "1002", "1003"})
        self.assertIn("depende del banco", NETWORK_GUIDANCE["1001"])
        self.assertIn("Santander", NETWORK_GUIDANCE["1002"])
        self.assertIn("16:00", NETWORK_GUIDANCE["1003"])

    def test_double_confirmation_generates_only_once(self):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row["id"], 1001)
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.assertFalse(self.processor.process_one())
        self.assertEqual(self.connector.generation_calls, 1)

    def test_timeout_is_unknown_and_never_retried(self):
        row = self.request()
        self.processor.process_one()
        self.connector.generation_error = IibbGenerationUnknown("resultado incierto")
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()

        self.assertEqual(self.store.get(row["id"])["status"], "UNKNOWN")
        self.assertFalse(self.processor.process_one())
        self.assertEqual(self.connector.generation_calls, 1)

    def test_changed_quote_requires_a_new_confirmation(self):
        row = self.request()
        self.processor.process_one()
        changed = dict(QUOTE, interest="100.00", total="42982.00")
        self.connector.generation_error = IibbQuoteChanged(changed)
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()

        result = self.store.get(row["id"])
        self.assertEqual(result["status"], "QUOTED")
        self.assertEqual(result["total"], "42982.00")

    def test_unknown_preserves_pdf_without_enabling_a_second_emission(self):
        row = self.request()
        self.processor.process_one()
        self.connector.generation_error = IibbGenerationUnknown('PDF no validado', pdf=b'%PDF-original')
        self.store.request_generation(row['id'], 1001)
        self.processor.process_one()
        result = self.store.get(row['id'])
        self.assertEqual(result['status'], 'UNKNOWN')
        self.assertEqual(result['official_pdf'], b'%PDF-original')
        self.store.request_generation(row['id'], 1001)
        self.assertFalse(self.processor.process_one())
        self.assertEqual(self.connector.generation_calls, 1)

    def test_storage_failure_after_emission_never_returns_to_quoted(self):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row['id'], 1001)
        with patch.object(self.store, 'generation_succeeded', side_effect=RuntimeError('storage')):
            self.processor.process_one()
        result = self.store.get(row['id'])
        self.assertEqual(result['status'], 'UNKNOWN')
        self.assertEqual(result['official_pdf'], b'%PDF-test')
        self.assertEqual(result['vep_number'], '1234567890')
        self.assertFalse(self.processor.process_one())

    def test_same_period_is_idempotent(self):
        first = self.request()
        second = self.request()
        self.assertEqual(first["id"], second["id"])

    def test_repeated_network_taps_only_edit_one_message_and_request_one_quote(self):
        client = TelegramClient("test", self.db, Mock(), frozenset({1001}), iibb_payment_bot=self.bot)
        updates = [
            {"update_id": i, "callback_query": {
                "id": str(i), "data": "iibbpay:network:1002",
                "message": {"message_id": i, "chat": {"id": 1001}},
            }} for i in (1, 2)
        ]
        with patch.object(client, "request", return_value=updates) as request:
            self.assertEqual(client.poll_once(timeout=0), 2)
        self.assertEqual([call.args[0] for call in request.call_args_list], [
            "getUpdates", "answerCallbackQuery", "editMessageText", "answerCallbackQuery",
        ])
        self.assertIn("Ya estoy consultando", request.call_args.args[1]["text"])
        self.assertTrue(self.processor.process_one())
        self.assertFalse(self.processor.process_one())
        self.assertEqual(self.connector.quote_calls, 1)
        self.assertEqual(self.connector.generation_calls, 0)

    def test_unexpected_quote_retains_diagnostics_outside_telegram(self):
        row = self.request()
        error = ExternalContractError(host="www.santafe.gob.ar", stage="siat_quote_action")
        with patch.object(self.connector, "quote_payment", side_effect=error):
            self.processor.process_one()
        self.assertIn("siat_quote_action", self.store.get(row["id"])["last_error"])
        reply = self.bot.pending_replies()[0][2]
        self.assertIn("No generé el VEP", reply.text)
        self.assertNotIn("siat_quote_action", reply.text)
        self.assertNotIn("UNEXPECTED_RESPONSE", reply.text)
        self.assertEqual(self.connector.generation_calls, 0)

    def test_preserves_siat_expiration_instead_of_payment_preparation_date(self):
        self.connector.quote_result['vep_expires_on'] = '2026-08-20'
        row = self.request()
        self.processor.process_one()
        self.assertEqual(self.store.get(row['id'])['vep_expires_on'], '2026-08-20')
        reply = self.bot.render(self.store.get(row['id']))
        self.assertIn('Vencimiento del VEP informado por Santa Fe: 20/08/2026', reply.text)
        self.store.request_generation(row['id'], 1001)
        self.processor.process_one()
        self.assertEqual(self.store.get(row['id'])['vep_expires_on'], '2026-08-20')
        self.assertEqual(self.store.expire_generated(date(2026, 8, 7)), 0)

    def test_only_vepai_marks_a_generated_vep_paid(self):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        snapshot = self.db.get_live_snapshot(1001, "SANTA_FE_IIBB", "account_status")
        payload = json.loads(snapshot["payload_json"])
        payload["vepai"]["payments"] = [{"period": "2026-07"}]
        self.db.upsert_live_snapshot(
            1001,
            "SANTA_FE_IIBB",
            "account_status",
            snapshot["fetched_at"],
            snapshot["expires_at"],
            json.dumps(payload),
        )

        self.assertEqual(self.store.reconcile_paid(1001), 1)
        self.assertEqual(self.store.get(row["id"])["status"], "PAID")

    def test_seti_paid_marks_generated_vep_paid_before_vepai_updates(self):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.db.upsert_live_snapshot(
            1001,
            "ARCA_SETI",
            "payment_status",
            "2026-08-07T12:00:00+00:00",
            "2026-08-08T12:00:00+00:00",
            json.dumps(
                {
                    "veps": [
                        {
                            "number": "1234567890",
                            "status": "PAID",
                            "tax_type": "SANTA_FE_IIBB",
                            "tax_period": "2026-07",
                        }
                    ]
                }
            ),
        )

        self.assertEqual(self.store.reconcile_paid(1001), 1)
        self.assertEqual(self.store.get(row["id"])["status"], "PAID")

    def test_paid_seti_vep_cannot_expire(self):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        self.db.upsert_live_snapshot(
            1001,
            "ARCA_SETI",
            "payment_status",
            "2026-08-07T12:00:00+00:00",
            "2026-08-08T12:00:00+00:00",
            json.dumps(
                {
                    "veps": [
                        {"number": "1234567890", "status": "PAID"}
                    ]
                }
            ),
        )

        self.assertEqual(self.store.expire_generated(date(2026, 8, 7)), 0)
        self.assertEqual(self.store.get(row["id"])["status"], "PAID")

    def test_seti_repairs_an_expired_vep_once_payment_is_visible(self):
        row = self.request()
        self.processor.process_one()
        self.store.request_generation(row["id"], 1001)
        self.processor.process_one()
        with self.db.connect() as connection:
            connection.execute(
                "UPDATE iibb_payment_drafts SET status = 'EXPIRED' WHERE id = ?",
                (row["id"],),
            )
        self.db.upsert_live_snapshot(
            1001,
            "ARCA_SETI",
            "payment_status",
            "2026-08-07T12:00:00+00:00",
            "2026-08-08T12:00:00+00:00",
            json.dumps(
                {"veps": [{"number": "1234567890", "status": "PAID"}]}
            ),
        )

        self.assertEqual(self.store.reconcile_paid(1001), 1)
        self.assertEqual(self.store.get(row["id"])["status"], "PAID")

    def test_unauthorized_chat_cannot_start(self):
        reply = self.bot.start(999)
        self.assertIn("no está habilitado", reply.text)

    def test_stale_account_cannot_start_a_payment(self):
        snapshot = self.db.get_live_snapshot(1001, "SANTA_FE_IIBB", "account_status")
        stale_at = datetime.now(timezone.utc) - timedelta(hours=13)
        self.db.upsert_live_snapshot(
            1001,
            "SANTA_FE_IIBB",
            "account_status",
            stale_at.isoformat(),
            (stale_at + timedelta(days=1)).isoformat(),
            snapshot["payload_json"],
        )

        reply = self.bot.start(1001)

        self.assertIn("Primero necesito actualizar", reply.text)

    def test_stale_account_cannot_confirm_an_already_quoted_vep(self):
        row = self.request()
        self.processor.process_one()
        snapshot = self.db.get_live_snapshot(1001, "SANTA_FE_IIBB", "account_status")
        stale_at = datetime.now(timezone.utc) - timedelta(hours=13)
        self.db.upsert_live_snapshot(
            1001,
            "SANTA_FE_IIBB",
            "account_status",
            stale_at.isoformat(),
            (stale_at + timedelta(days=1)).isoformat(),
            snapshot["payload_json"],
        )

        reply = self.bot.handle_callback(f"iibbpay:confirm:{row['id']}", 1001)

        self.assertIn("Primero necesito actualizar", reply.text)
        self.assertEqual(self.store.get(row["id"])["status"], "QUOTED")

    def test_disconnected_chat_cannot_continue_an_old_payment_callback(self):
        with self.db.connect() as connection:
            connection.execute("DELETE FROM tax_identities WHERE chat_id = 1001")

        reply = self.bot.handle_callback("iibbpay:network:1002", 1001)

        self.assertIn("cuenta está desconectada", reply.text)

    def test_worker_rejects_a_job_injected_for_an_unauthorized_chat(self):
        row = self.request()
        processor = IibbPaymentProcessor(
            self.store,
            self.connector,
            allowed_chat_ids=frozenset({999}),
        )

        self.assertTrue(processor.process_one())
        result = self.store.get(row["id"])
        self.assertEqual(result["status"], "ERROR")
        self.assertEqual(self.connector.quote_calls, 0)

    def test_connector_sends_the_official_form_fields_and_downloads_pdf(self):
        client = FakeHttpClient()
        connector = ConnectorUnderTest(client)

        result = connector.generate_vep(
            1001,
            "20123456786",
            account="131-123456-7",
            period="2026-07",
            payment_date=date(2026, 8, 6),
            network_id="1002",
            expected_quote=QUOTE,
        )

        generation, headers = next(
            (data, headers)
            for url, data, headers in client.posts
            if "liquidar_VEP" in url
        )
        self.assertEqual(
            generation,
            {
                "nro_iibb": "1311234567",
                "id_entidad": "1002",
                "periodo": "202607",
                "importe": "42882,00",
                "fe_vencimi": "20/08/2026",
                "fe_pago": "06/08/2026",
                "interes": "0.00",
            },
        )
        self.assertEqual(headers, REGSIM_AJAX_HEADERS)
        ajax_headers = [
            headers
            for url, _data, headers in client.posts
            if "header=AJAX" in url
        ]
        self.assertTrue(ajax_headers)
        self.assertTrue(all(headers == REGSIM_AJAX_HEADERS for headers in ajax_headers))
        self.assertEqual(result["vep_number"], "1234567890")
        self.assertEqual(result["pdf"], b"%PDF-official")

    def test_connector_rejects_a_different_account_from_the_official_form(self):
        client = FakeHttpClient()
        connector = ConnectorUnderTest(client)

        with self.assertRaisesRegex(SantaFeIibbError, "cuenta distinta"):
            connector.generate_vep(
                1001,
                "20123456786",
                account="131-999999-9",
                period="2026-07",
                payment_date=date(2026, 8, 6),
                network_id="1002",
                expected_quote=QUOTE,
            )

        self.assertFalse(any("liquidar_VEP" in url for url, _data, _headers in client.posts))

    def test_generation_http_error_is_unknown_and_cannot_be_retried(self):
        client = FakeHttpClient(generation_status=500)
        connector = ConnectorUnderTest(client)

        with self.assertRaisesRegex(IibbGenerationUnknown, "HTTP 500"):
            connector.generate_vep(
                1001,
                "20123456786",
                account="131-123456-7",
                period="2026-07",
                payment_date=date(2026, 8, 6),
                network_id="1002",
                expected_quote=QUOTE,
            )

        generation_calls = [url for url, _data, _headers in client.posts if "liquidar_VEP" in url]
        self.assertEqual(len(generation_calls), 1)
