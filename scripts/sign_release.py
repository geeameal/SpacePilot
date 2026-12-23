"""Sign the tested executable using a protected publisher secret, never print the key."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from core import VERSION
from release_trust import PUBLISHER_PUBLIC_KEY, MANIFEST_NAME, ASSET_NAME, canonical, verify_manifest

def main():
    root=Path(sys.argv[1])
    binary=root/ASSET_NAME
    key_hex=os.environ.get("SPACEPILOT_SIGNING_PRIVATE_KEY","").strip()
    if not key_hex or not PUBLISHER_PUBLIC_KEY:
        raise RuntimeError("Configure the publisher's private Actions secret and matching pinned public key first.")
    private=Ed25519PrivateKey.from_private_bytes(bytes.fromhex(key_hex))
    if private.public_key().public_bytes_raw().hex()!=PUBLISHER_PUBLIC_KEY:
        raise RuntimeError("Publisher secret and pinned public key do not match.")
    with binary.open("rb") as source:
        digest=hashlib.file_digest(source,"sha256").hexdigest()
    minimum=json.loads(Path("release-policy.json").read_text(encoding="utf-8"))["minimum_supported_version"]
    payload={"schema":1,"product":"geeameal/SpacePilot","version":VERSION,
             "minimum_supported_version":minimum,"asset":ASSET_NAME,"size":binary.stat().st_size,"sha256":digest}
    raw=json.dumps({"payload":payload,"signature":base64.b64encode(private.sign(canonical(payload))).decode("ascii")},indent=2).encode()
    verify_manifest(raw,version=VERSION,size=binary.stat().st_size,digest=digest)
    (root/MANIFEST_NAME).write_bytes(raw)
    (root/(ASSET_NAME+".sha256")).write_text(f"{digest}  {ASSET_NAME}\n",encoding="ascii")
    print("Publisher-signed manifest verified.")

if __name__=="__main__":
    main()
