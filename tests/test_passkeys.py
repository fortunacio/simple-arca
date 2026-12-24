import ipaddress
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from urllib.parse import urlsplit
import unittest
from unittest.mock import patch

from contador_ai.enrollment import ArcaEnrollmentServer, _portal_gateway
from contador_ai.miniapp.api import MiniApp, UserError
from contador_ai.passkey_enrollment import private_origin, request_private
from tests import test_miniapp
from tests.passkey_fixture import Authenticator


ORIGIN = test_miniapp.ORIGIN
PRIVATE_PORT = {
    "ARCA_ENROLLMENT_TRUST_DOCKER_GATEWAY": "true",
    "TAILSCALE_BIND_IP": "100.75.19.73",
    "ARCA_ENROLLMENT_HOST_PORT": "8091",
}
GATEWAY = ipaddress.IPv4Address("10.0.9.1")
ROUTE = f"eth0 00000000 {int(GATEWAY).to_bytes(4, sys.byteorder).hex()} 0003 0 0 0 00000000\n"


class PasskeyTest(unittest.TestCase):
    def setUp(self):
        fixture = test_miniapp.MiniAppTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.app = fixture.app
        self.db = fixture.db
        self.call = fixture.call
        self.worker = fixture.worker
        self.device = Authenticator(ORIGIN)

    def enroll(self):
        self.device.enroll(self.app, self.call("enroll")["private_url"])

    def test_sensitive_actions_fail_closed_and_consultation_stays_open(self):
        self.assertEqual(self.call("state")["security"]["keys"], [])
        self.assertTrue(self.call("invoices")["items"])
        draft = self.call("template", id=self.call("templates")["items"][0]["id"])
        review = self.call("review", **draft)
        with self.assertRaises(UserError):
            self.call("issue", id=draft["id"], revision=review["revision"], confirm=True)
        with self.assertRaises(UserError):
            self.call("disconnect", confirm=True)
        self.assertEqual(self.app.client.invoice_bot.gateway.wsfe.requests, [])
        self.assertTrue(self.call("state")["connected"])

    def test_enrollment_needs_a_distinct_one_use_tailnet_grant(self):
        token = self.call("enroll")["private_url"].split("/")[-1]
        with self.assertRaises(PermissionError):
            self.app.browser(dict(token=token, action="options"))
        url = request_private(self.db, token, approve=True)
        with self.assertRaises(PermissionError):
            request_private(self.db, token, approve=True)
        secret = urlsplit(url).fragment
        self.assertNotIn(secret, str(self.call("state")))
        opts = self.app.browser(dict(token=secret, action="options"))
        self.assertTrue(opts["registration"])
        self.assertEqual(opts["publicKey"]["authenticatorSelection"]["userVerification"], "required")
        form = self.device.registration(opts)
        request = dict(action="finish", token=secret, credential=form)
        with self.assertRaises(PermissionError):
            self.app.browser(dict(request, credential=dict(form, proof={})))
        self.assertFalse(self.call("state")["security"]["keys"])
        self.app.browser(request)
        with self.assertRaises(PermissionError):
            self.app.browser(request)
        self.db.initialize()
        state = MiniApp(self.app.client).handle(test_miniapp.USER, {"action": "state"})
        self.assertEqual(len(state["security"]["keys"]), 1)
        self.assertEqual(state["security"]["keys"][0]["name"], opts["publicKey"]["user"]["name"])
        self.assertNotIn("credential", str(state["security"]))

    def test_vep_authorization_cannot_cover_a_changed_quote(self):
        job = self.call("quote", period="2026-07", network="1001")
        self.worker.process_one()
        quote = self.call("poll", id=job["id"])
        args = dict(id=job["id"], period=job["period"], version=quote["version"], confirm=True)
        with self.assertRaises(UserError):
            self.call("generate", **args)
        self.enroll()
        token = self.call("generate", **args)["approval"]
        self.device.sign(self.app, token)
        # Incluso si la versión sigue igual, el importe firmado ya no coincide.
        with self.db.connect() as con:
            con.execute("UPDATE iibb_payment_drafts SET total='50000.00' WHERE id=?", (job["id"],))
        with self.assertRaises(UserError):
            self.call("generate", approval=token, **args)
        self.assertEqual(self.call("poll", id=job["id"])["status"], "QUOTED")

    def test_invoice_edit_requires_new_approval(self):
        self.enroll()
        draft = self.call("template", id=self.call("templates")["items"][0]["id"])
        first = self.call("review", **draft)
        args = dict(id=draft["id"], confirm=True)
        token = self.call("issue", revision=first["revision"], **args)["approval"]
        self.device.sign(self.app, token)
        updated = self.call("review", **dict(draft, total="4567.00"))
        with self.assertRaises(UserError):
            self.call("issue", revision=updated["revision"], approval=token, **args)
        self.assertEqual(self.app.client.invoice_bot.gateway.wsfe.requests, [])

    def test_private_listener_requires_tailnet_peer_and_same_origin(self):
        origin = self.app.client.service.arca_enrollment_base_url
        for value in ("http://localhost", "https://public.example", origin + "/admin", "http://100.63.0.1"):
            self.assertFalse(private_origin(value))
        server = ArcaEnrollmentServer(("127.0.0.1", 0), self.db, None, enrollment_url=origin)
        server.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        path = urlsplit(self.call("enroll")["private_url"]).path

        def submit(**override):
            headers = {"Host": urlsplit(origin).netloc, "Origin": origin, **override}
            conn = HTTPConnection(*server.server_address, timeout=3)
            try:
                conn.request("POST", path, "", headers)
                r = conn.getresponse()
                return r.status, r.read()
            finally:
                conn.close()

        self.assertEqual(submit()[0], 403)
        self.assertEqual(submit(**{"X-Forwarded-For": "100.74.3.1"})[0], 403)
        with patch("contador_ai.enrollment.TAILNET", ipaddress.ip_network("127.0.0.1/32")):
            self.assertEqual(submit(Origin=ORIGIN)[0], 403)
            self.assertEqual(submit(Host="public.example")[0], 403)
            self.assertEqual(submit(**{"X-Real-IP": "100.70.0.2"})[0], 403)
            code, body = submit()
            self.assertEqual(code, 200)
            self.assertIn((ORIGIN + "/passkey#").encode(), body)
            self.assertEqual(submit()[0], 410)

    def test_docker_gateway_requires_explicit_private_mapping_and_unique_route(self):
        origin = self.app.client.service.arca_enrollment_base_url
        with (patch.dict(os.environ, PRIVATE_PORT, clear=True),
              patch("contador_ai.enrollment.Path.is_file", return_value=True) as docker,
              patch("contador_ai.enrollment.Path.read_text", return_value="header\n" + ROUTE) as routes):
            with patch.dict(os.environ, {}, clear=True):
                self.assertIsNone(_portal_gateway(origin))
            self.assertEqual(_portal_gateway(origin), GATEWAY)
            self.assertEqual(_portal_gateway("http://100.75.19.73:8091"), GATEWAY)
            for invalid in ("", "http://100.75.19.74:8091", "http://public.example:8091",
                            "https://test.example.ts.net:8091", "http://test.example.ts.net:80"):
                self.assertIsNone(_portal_gateway(invalid))
            for key, value in (("ARCA_ENROLLMENT_TRUST_DOCKER_GATEWAY", "false"),
                               ("TAILSCALE_BIND_IP", "127.0.0.1"), ("TAILSCALE_BIND_IP", "0.0.0.0"),
                               ("TAILSCALE_BIND_IP", "10.0.9.1"), ("ARCA_ENROLLMENT_HOST_PORT", "")):
                with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                    self.assertIsNone(_portal_gateway(origin))
            docker.return_value = False
            self.assertIsNone(_portal_gateway(origin))
            docker.return_value = True
            for table in ("", "malformed", ROUTE * 2, ROUTE.replace("0003", "0001"),
                          "eth0 00000000 08080808 0003 0 0 0 00000000"):
                routes.return_value = "header\n" + table
                self.assertIsNone(_portal_gateway(origin))
            routes.side_effect = PermissionError
            self.assertIsNone(_portal_gateway(origin))

    def test_private_listener_accepts_only_exact_gateway_and_preserves_approval_checks(self):
        origin = self.app.client.service.arca_enrollment_base_url
        with (patch.dict(os.environ, PRIVATE_PORT),
              patch("contador_ai.enrollment.Path.is_file", return_value=True),
              patch("contador_ai.enrollment.Path.read_text", return_value="header\n" + ROUTE)):
            server = ArcaEnrollmentServer(("127.0.0.1", 0), self.db, None, enrollment_url=origin)
        server.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        path = urlsplit(self.call("enroll")["private_url"]).path

        def request(method, peer=str(GATEWAY), **override):
            # Simular la dirección TCP vista por el worker, sin usar headers de proxy.
            def accept():
                sock, (_, port) = server.socket.accept()
                return sock, (peer, port)

            headers = {"Host": urlsplit(origin).netloc}
            if method == "POST":
                headers["Origin"] = origin
            with patch.object(server, "get_request", accept):
                conn = HTTPConnection(*server.server_address, timeout=3)
                try:
                    conn.request(method, path, headers={**headers, **override})
                    response = conn.getresponse()
                    return response.status, response.read()
                finally:
                    conn.close()

        for method in ("GET", "POST"):
            for peer in ("10.0.9.2", "172.17.0.1", "192.168.1.1", "203.0.113.1"):
                self.assertEqual(request(method, peer)[0], 403)
            for header in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP", "Via"):
                self.assertEqual(request(method, **{header: "100.72.0.1"})[0], 403)
            self.assertEqual(request(method, Host="public.example")[0], 403)
        self.assertEqual(request("POST", Origin=ORIGIN)[0], 403)
        self.assertEqual(request("POST", Origin="null")[0], 403)
        status, body = request("GET")
        self.assertEqual(status, 200)
        self.assertIn(b"Autorizar en este navegador", body)
        status, body = request("POST")
        self.assertEqual(status, 200)
        self.assertEqual(request("POST")[0], 410)
        token = body.decode().split(f'href="{ORIGIN}/passkey#', 1)[1].split('"', 1)[0]
        options = self.app.browser(dict(token=token, action="options"))
        self.app.browser(dict(action="finish", token=token, credential=self.device.registration(options)))
        self.assertEqual(len(self.call("state")["security"]["keys"]), 1)

    def test_uv_origin_rp_challenge_signature_and_credential_required(self):
        self.enroll()
        token = self.call("disconnect", confirm=True)["approval"]
        opts = self.app.browser(dict(token=token, action="options"))
        self.assertEqual(opts["publicKey"]["userVerification"], "required")
        for changes in (dict(flags=1), dict(flags=4), dict(flags=0x15), dict(origin="https://other.example"),
                        dict(rp="other.example"), dict(cross=True)):
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                self.device.sign(self.app, token, **changes)
        with self.assertRaises(PermissionError):
            Authenticator(ORIGIN).sign(self.app, token)
        for change in ("signature", "challenge", "user"):
            cred = self.device.credential("wrong" if change == "challenge" else opts["publicKey"]["challenge"])
            if change == "signature":
                cred["response"]["signature"] = "dGVzdA"
            if change == "user":
                cred["response"]["userHandle"] = "dGVzdA"
            with self.assertRaises(PermissionError):
                self.app.browser(dict(token=token, action="finish", credential=cred))
        with self.assertRaises(UserError):
            self.call("disconnect", confirm=True, approval=token)
        self.assertTrue(self.call("state")["connected"])

    def test_approval_is_bound_single_use_and_scoped_to_chat(self):
        self.enroll()
        token = self.call("disconnect", confirm=True)["approval"]
        self.device.sign(self.app, token)
        other = self.app.handle({"id": 1002}, dict(action="approval_status", approval=token))
        self.assertEqual(other["status"], "EXPIRED")
        self.assertEqual(self.call("approval_status", approval=token)["status"], "APPROVED")
        with self.assertRaises(PermissionError):
            self.device.sign(self.app, token)
        with self.assertRaises(UserError):
            self.call("add_key", approval=token)
        self.call("disconnect", confirm=True, approval=token)
        self.assertEqual(self.call("approval_status", approval=token)["status"], "EXPIRED")
        self.assertFalse(self.call("state")["connected"])

    def test_concurrent_consumption(self):
        self.enroll()
        store = self.app.passkeys
        args = {"action": "issue"}
        token = store.authorize(1001, args, ["v1"], "fixture")["approval"]
        self.device.sign(self.app, token)
        with self.assertRaises(UserError):
            store.authorize(1001, dict(args, approval=token), ["v2"], "fixture")

        def consume(_):
            try:
                store.authorize(1001, dict(args, approval=token), ["v1"], "fixture")
                return True
            except UserError:
                return False

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(consume, range(2))), 1)

    def test_cancel_expire_and_counter(self):
        self.enroll()
        first = self.call("disconnect", confirm=True)["approval"]
        self.call("approval_cancel", approval=first)
        with self.assertRaises(PermissionError):
            self.device.sign(self.app, first)
        token = self.call("disconnect", confirm=True)["approval"]
        self.device.sign(self.app, token, counter=2)
        with self.db.connect() as con:
            con.execute("UPDATE passkey_flows SET expires=0")
        with self.assertRaises(UserError):
            self.call("disconnect", confirm=True, approval=token)
        token = self.call("disconnect", confirm=True)["approval"]
        with self.assertRaises(PermissionError):
            self.device.sign(self.app, token, counter=1)

    def test_recovery_preserves_previous_keys_until_success(self):
        self.enroll()
        old_id = self.call("state")["security"]["keys"][0]["id"]
        with self.assertRaises(UserError):
            self.call("recover")
        link = self.call("recover", confirm=True)["private_url"]
        self.assertEqual(self.call("state")["security"]["keys"][0]["id"], old_id)
        replacement = Authenticator(ORIGIN)
        ticket = urlsplit(request_private(self.db, link.split("/")[-1], approve=True)).fragment
        options = self.app.browser(dict(action="options", token=ticket))
        registration = replacement.registration(options)
        with self.assertRaises(PermissionError):
            self.app.browser(dict(action="finish", token=ticket, credential=dict(registration, proof={})))
        self.assertEqual(self.call("state")["security"]["keys"][0]["id"], old_id)
        self.app.browser(dict(action="finish", token=ticket, credential=registration))
        keys = self.call("state")["security"]["keys"]
        self.assertEqual(len(keys), 1)
        self.assertNotEqual(keys[0]["id"], old_id)
        token = self.call("disconnect", confirm=True)["approval"]
        with self.assertRaises(PermissionError):
            self.device.sign(self.app, token)
        replacement.sign(self.app, token)

    def test_add_and_revoke(self):
        self.enroll()
        token = self.call("add_key")["approval"]
        self.device.sign(self.app, token)
        link = self.call("add_key", approval=token)["private_url"]
        second = Authenticator(ORIGIN)
        second.enroll(self.app, link)
        one, two = self.call("state")["security"]["keys"]
        token = self.call("revoke", id=one["id"])["approval"]
        second.sign(self.app, token)
        with self.assertRaises(UserError):
            self.call("revoke", id=two["id"], approval=token)
        self.call("revoke", id=one["id"], approval=token)
        with self.assertRaises(UserError):
            self.call("revoke", id=two["id"])
        token = self.call("disconnect", confirm=True)["approval"]
        with self.assertRaises(PermissionError):
            self.device.sign(self.app, token)
