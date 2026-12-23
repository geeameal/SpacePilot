"""Publisher-signed update manifest. Only a public key is embedded."""
from __future__ import annotations
import base64
import json
import re
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PUBLISHER_PUBLIC_KEY = ""  # Set the dedicated SpacePilot public key before publishing.
MANIFEST_NAME = "SpacePilot-update.json"
ASSET_NAME = "SpacePilot.exe"
SHA = re.compile(r"[0-9a-f]{64}")
VERSION_RE = re.compile(r"(?:0|[1-9][0-9]{0,7})\.(?:0|[1-9][0-9]{0,7})\.(?:0|[1-9][0-9]{0,7})")
MAX_EXE = 150 * 1024 * 1024


def version_key(value):
    if not isinstance(value, str) or not VERSION_RE.fullmatch(value):
        raise ValueError("Invalid stable SpacePilot version.")
    return tuple(map(int, value.split(".")))


def canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def verify_manifest(raw, *, version=None, size=None, digest=None, public_key=None):
    key = PUBLISHER_PUBLIC_KEY if public_key is None else public_key
    if not isinstance(key, str) or not SHA.fullmatch(key):
        raise ValueError("The SpacePilot publisher public key has not been configured.")
    try:
        doc = json.loads(raw)
        if type(doc) is not dict or set(doc) != {"payload", "signature"}:
            raise ValueError("Unexpected manifest structure")
        p = doc["payload"]
        if type(p) is not dict or set(p) != {"schema","product","version","minimum_supported_version","asset","size","sha256"}:
            raise ValueError("Unexpected payload")
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            base64.b64decode(doc["signature"], validate=True), canonical(p))
        if (type(p["schema"]) is not int or p["schema"] != 1 or
            p["product"] != "geeameal/SpacePilot" or p["asset"] != ASSET_NAME or
            version_key(p["minimum_supported_version"]) > version_key(p["version"]) or
            type(p["size"]) is not int or not 0 < p["size"] <= MAX_EXE or
            not isinstance(p["sha256"], str) or not SHA.fullmatch(p["sha256"])):
            raise ValueError("Invalid signed release policy")
        if version is not None and version != p["version"]:
            raise ValueError("Version mismatch")
        if size is not None and size != p["size"]:
            raise ValueError("Size mismatch")
        if digest is not None and digest != p["sha256"]:
            raise ValueError("Digest mismatch")
        return p
    except (InvalidSignature, ValueError, TypeError, KeyError, UnicodeError) as exc:
        raise ValueError("Publisher signature or update policy could not be verified.") from exc
