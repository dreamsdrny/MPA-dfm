"""Embedded signed authorization verifies prefix, payload, dates and strict mode."""
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import sys
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.infrastructure.authorization import deployment_status
from src.infrastructure.embedded_release import append_embedded_release, read_embedded_release
from src.infrastructure.licensing import APP_ID, issue_license, sign_payload, public_bytes
from src.infrastructure.runtime_license import require_current_license
from tools.build_release import prepare_config


def fixture(tmp_path, days=2):
    key = Ed25519PrivateKey.generate()
    resource = tmp_path / "resources"
    prepare_config(resource, key, embedded=True)
    exe = tmp_path / "product.exe"
    prefix = b"synthetic executable bytes"
    exe.write_bytes(prefix)
    digest = hashlib.sha256(prefix).hexdigest()
    start = date.today() - timedelta(days=3)
    end = date.today() + timedelta(days=days)
    payload = dict(kind="embedded_release", app_id=APP_ID, executable_sha256=digest,
        executable_bytes=len(prefix), release={"build_id": "test", "expires": str(end)},
        license=issue_license(key, APP_ID, start, end, target_sha256=digest))
    append_embedded_release(exe, sign_payload(payload, key))
    return key, resource, exe, payload


def test_valid_single_file_needs_no_sidecars(tmp_path):
    key, resources, exe, _ = fixture(tmp_path)
    import base64
    with patch.object(sys, "executable", str(exe)), patch.object(sys, "frozen", True, create=True), \
            patch.object(sys, "_evan_issuer_public", base64.b64encode(public_bytes(key)).decode(), create=True):
        result = deployment_status(tmp_path, resources)
        assert result["authorization_mode"] == "embedded"
        assert result["embedded_release"]["build_id"] == "test"
        assert not (tmp_path / "license.json").exists() and not (tmp_path / "release.json").exists()
        with pytest.raises(ValueError, match="外部"):
            deployment_status(tmp_path, resources, license_path="other.json")


@pytest.mark.parametrize("mutation", ["prefix", "payload", "footer", "extra", "missing"])
def test_modified_executable_or_signed_envelope_fails(tmp_path, mutation):
    key, resources, exe, _ = fixture(tmp_path)
    data = bytearray(exe.read_bytes())
    if mutation == "prefix":
        data[0] ^= 1
    elif mutation == "payload":
        index = data.index(b"209") if b"209" in data else data.index(b"test")
        data[index] ^= 1
    elif mutation == "footer":
        data[-1] ^= 1
    elif mutation == "extra":
        data += b"junk"
    else:
        data = data[:26]
    exe.write_bytes(data)
    with patch.object(sys, "executable", str(exe)):
        with pytest.raises(ValueError):
            deployment_status(tmp_path, resources)


def test_expired_embedded_license_is_refused(tmp_path):
    _key, resources, exe, _payload = fixture(tmp_path, days=-1)
    with patch.object(sys, "executable", str(exe)):
        with pytest.raises(ValueError, match="expired"):
            deployment_status(tmp_path, resources)


def test_runtime_session_expires_after_last_valid_day():
    payload = dict(starts="2026-11-30", expires="2027-01-28")
    assert require_current_license(payload, date(2027, 1, 28))
    with pytest.raises(ValueError, match="expired"):
        require_current_license(payload, date(2027, 1, 29))


def test_swapped_signed_license_is_bound_to_executable(tmp_path):
    key, resources, exe, payload = fixture(tmp_path)
    _env, _digest, size = read_embedded_release(exe)
    prefix = exe.read_bytes()[:size]
    payload = deepcopy(payload)
    payload["license"] = issue_license(key, APP_ID, date.today(), date.today(), target_sha256="0" * 64)
    exe.write_bytes(prefix)
    append_embedded_release(exe, sign_payload(payload, key))
    with patch.object(sys, "executable", str(exe)):
        with pytest.raises(ValueError, match="mismatch"):
            deployment_status(tmp_path, resources)
