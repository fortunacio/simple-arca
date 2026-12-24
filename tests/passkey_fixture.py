"""Autenticador ES256 de prueba. Sólo se usa con un RP y una base temporales."""
import base64
from hashlib import sha256
import json
import secrets
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2.cose import ES256
from fido2.webauthn import AttestationObject, AttestedCredentialData, AuthenticatorData

from contador_ai.passkey_enrollment import request_private


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class Authenticator:
    def __init__(self, origin):
        self.origin = origin
        self.rp = urlsplit(origin).hostname
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.ident = secrets.token_bytes(32)
        self.handle = None

    def credential(self, challenge, *, flags=5, registration=False, origin=None,
                   rp=None, counter=0, cross=False):
        raw = json.dumps({"type": "webauthn.create" if registration else "webauthn.get",
                          "challenge": challenge, "origin": origin or self.origin,
                          "crossOrigin": cross}).encode()
        auth = sha256((rp or self.rp).encode()).digest() + bytes([flags]) + counter.to_bytes(4, "big")
        response = dict(clientDataJSON=b64(raw))
        if registration:
            key = ES256.from_cryptography_key(self.key.public_key())
            auth += AttestedCredentialData.create(bytes(16), self.ident, key)
            response["attestationObject"] = b64(AttestationObject.create("none", AuthenticatorData(auth), {}))
        else:
            response["signature"] = b64(self.key.sign(auth + sha256(raw).digest(), ec.ECDSA(hashes.SHA256())))
            response["userHandle"] = self.handle
            response["authenticatorData"] = b64(auth)
        return dict(type="public-key", id=b64(self.ident), rawId=b64(self.ident), response=response)

    def registration(self, options):
        self.handle = options["publicKey"]["user"]["id"]
        result = self.credential(options["publicKey"]["challenge"], flags=0x45, registration=True)
        result["proof"] = self.credential(options["proofChallenge"])
        return result

    def enroll(self, app, private_url):
        handoff = request_private(app.db, private_url.split("/")[-1], approve=True)
        token = handoff.split("#")[-1]
        opts = app.browser(dict(token=token, action="options"))
        return app.browser(dict(action="finish", token=token, credential=self.registration(opts)))

    def sign(self, app, token, **kwargs):
        opts = app.browser(dict(action="options", token=token))
        credential = self.credential(opts["publicKey"]["challenge"], **kwargs)
        return app.browser(dict(action="finish", token=token, credential=credential))
