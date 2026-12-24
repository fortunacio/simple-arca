"""WebAuthn en navegador externo con verificación obligatoria del usuario."""
from __future__ import annotations

import hashlib
import logging
from urllib.parse import urlsplit

from fido2.server import Fido2Server, reject_cross_origin
from fido2.utils import websafe_encode
from fido2.webauthn import (
    AttestationConveyancePreference, AttestedCredentialData, AuthenticationResponse,
    PublicKeyCredentialRpEntity, PublicKeyCredentialUserEntity, RegistrationResponse,
    ResidentKeyRequirement, UserVerificationRequirement,
)


# El logger de la librería incluye IDs de credenciales en INFO.
logging.getLogger("fido2.server").setLevel(logging.WARNING)
UV = UserVerificationRequirement.REQUIRED


def key_name(handle):
    return "Simple ARCA · " + websafe_encode(handle)[:6]


def _server(origin):
    return Fido2Server(
        PublicKeyCredentialRpEntity(id=urlsplit(origin).hostname, name="Simple ARCA"),
        verify_origin=lambda candidate: candidate == origin,
        verify_top_origin=reject_cross_origin,
        attestation=AttestationConveyancePreference.NONE,
        timeout=60000,
    )


def _begin(server, flow, keys):
    credentials = [AttestedCredentialData(k["credential"]) for k in keys]
    if flow["stage"] == "REGISTER":
        handle = flow["user_handle"]
        name = key_name(handle)
        return server.register_begin(
            PublicKeyCredentialUserEntity(id=handle, name=name, display_name=name),
            credentials=credentials, user_verification=UV, challenge=flow["challenge"],
            resident_key_requirement=ResidentKeyRequirement.REQUIRED,
        )
    return server.authenticate_begin(credentials, user_verification=UV, challenge=flow["challenge"])


def _proof(flow):
    # La prueba de posesión inicial es distinta del desafío de creación.
    return hashlib.sha256(b"Simple ARCA registration proof\0" + flow["challenge"]).digest()


def options(flow, keys):
    registration = flow["stage"] == "REGISTER"
    opts, _ = _begin(_server(flow["origin"]), flow, keys)
    return {"registration": registration, "publicKey": dict(opts)["publicKey"],
            "proofChallenge": websafe_encode(_proof(flow)) if registration else None}


def _check_flags(auth):
    if auth.is_backed_up() and not auth.is_backup_eligible():
        raise PermissionError


def verify(flow, keys, credential):
    server = _server(flow["origin"])
    # Reconstruir el estado de inicio sólo con datos propios, nunca del navegador.
    _, state = _begin(server, flow, keys)
    try:
        if flow["stage"] == "REGISTER":
            registration = RegistrationResponse.from_dict(credential)
            auth = server.register_complete(state, registration)
            _check_flags(auth)
            key = auth.credential_data
            if (not key or not key.credential_id or len(key.credential_id) > 1023
                    or registration.raw_id != key.credential_id
                    or any(row["credential_id"] == key.credential_id for row in keys)):
                raise PermissionError
            handle, counter = flow["user_handle"], auth.counter
            _, state = server.authenticate_begin([key], user_verification=UV, challenge=_proof(flow))
            assertion = AuthenticationResponse.from_dict(credential["proof"])
        else:
            assertion = AuthenticationResponse.from_dict(credential)
            row = next((k for k in keys if k["credential_id"] == assertion.raw_id), None)
            if not row:
                raise PermissionError
            key = AttestedCredentialData(row["credential"])
            handle, counter = row["user_handle"], row["counter"]

        server.authenticate_complete(state, [key], assertion)
        data = assertion.response.authenticator_data
        _check_flags(data)
        if (assertion.response.user_handle not in (None, handle)
                or data.is_attested() or (counter and data.counter <= counter)):
            raise PermissionError
        return {"id": key.credential_id, "key": bytes(key), "counter": data.counter}
    except (ValueError, TypeError, IndexError, KeyError, AttributeError, RecursionError, OverflowError):
        raise PermissionError from None
