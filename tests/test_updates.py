import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import release_trust as trust
import updates

class Response(io.BytesIO):
    def geturl(self):
        return "https://release-assets.githubusercontent.com/example"

class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.key=Ed25519PrivateKey.generate()
        self.public=self.key.public_key().public_bytes_raw().hex()
        self.binary=b"pretend validated version"
        self.digest=hashlib.sha256(self.binary).hexdigest()
        self.payload={"schema":1,"product":"geeameal/SpacePilot","version":"0.3.1",
                      "minimum_supported_version":"0.3.1","asset":trust.ASSET_NAME,
                      "size":len(self.binary),"sha256":self.digest}
        base="https://github.com/geeameal/SpacePilot/releases/download/v0.3.1/"
        self.metadata={"tag_name":"v0.3.1","draft":False,"prerelease":False,
                       "assets":[{"name":trust.ASSET_NAME,"size":len(self.binary),"digest":"sha256:"+self.digest,
                                  "browser_download_url":base+trust.ASSET_NAME},
                                 {"name":trust.MANIFEST_NAME,"browser_download_url":base+trust.MANIFEST_NAME},
                                 {"name":updates.HASH_NAME,"browser_download_url":base+updates.HASH_NAME}]}

    def manifest(self,payload=None,key=None):
        p=self.payload if payload is None else payload
        k=self.key if key is None else key
        return json.dumps({"payload":p,"signature":base64.b64encode(k.sign(trust.canonical(p))).decode()}).encode()

    def check(self, raw, metadata=None):
        with patch.object(trust,"PUBLISHER_PUBLIC_KEY",self.public), patch.object(updates,"small_download",side_effect=[json.dumps(metadata or self.metadata).encode(),raw]):
            return updates.check_update("0.3.0")

    def test_signed_required_and_optional(self):
        required=self.check(self.manifest())
        self.assertTrue(required.required)
        self.assertEqual(required.digest,self.digest)
        optional=self.check(self.manifest(dict(self.payload,minimum_supported_version="0.3.0")))
        self.assertFalse(optional.required)

    def test_unsigned_and_wrong_product_rejected(self):
        forged=self.manifest(key=Ed25519PrivateKey.generate())
        for raw in [forged,b"{}",self.manifest(dict(self.payload,product="geeameal/LongScan"))]:
            with self.subTest(raw=raw[:20]), self.assertRaises(ValueError):
                self.check(raw)

    def test_tampered_policy_and_metadata_rejected(self):
        raw=json.loads(self.manifest())
        raw["payload"]["minimum_supported_version"]="0.3.0"
        with self.assertRaises(ValueError):
            self.check(json.dumps(raw).encode())
        for field,val in [("size",999),("sha256","0"*64),("version","0.3.2"),("minimum_supported_version","0.4.0")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.check(self.manifest(dict(self.payload,**{field:val})))

    def test_release_urls_and_downgrade(self):
        self.assertIsNone(updates.parse_metadata(self.metadata,"0.3.1"))
        bad=json.loads(json.dumps(self.metadata))
        bad["assets"][0]["browser_download_url"]="https://example.org/SpacePilot.exe"
        with self.assertRaises(ValueError):
            updates.parse_metadata(bad,"0.3.0")
        with self.assertRaises(ValueError):
            updates.safe_url("http://github.com/geeameal/SpacePilot")

    def test_download_checks_exact_signed_hash_and_size(self):
        release=self.check(self.manifest())
        with tempfile.TemporaryDirectory() as td, patch.object(trust,"PUBLISHER_PUBLIC_KEY",self.public), patch.object(updates,"small_download",return_value=(self.digest+"  SpacePilot.exe").encode()):
            with patch.object(updates,"_open",return_value=Response(self.binary)):
                target=Path(td)/"good.exe"
                updates.download(release,target)
                self.assertEqual(target.read_bytes(),self.binary)
            with patch.object(updates,"_open",return_value=Response(b"x"*len(self.binary))):
                with self.assertRaises(ValueError):
                    updates.download(release,Path(td)/"bad.exe")

    def test_managed_executable_reverified_on_restart(self):
        with tempfile.TemporaryDirectory() as td, patch.object(trust,"PUBLISHER_PUBLIC_KEY",self.public):
            folder=Path(td).resolve()/("0.3.1-"+self.digest[:16])
            folder.mkdir()
            (folder/trust.ASSET_NAME).write_bytes(self.binary)
            (folder/trust.MANIFEST_NAME).write_bytes(self.manifest())
            exe,p=updates.verify_saved(folder,"0.3.0")
            self.assertEqual(p["version"],"0.3.1")
            exe.write_bytes(b"x"*len(self.binary))
            with self.assertRaises(ValueError):
                updates.verify_saved(folder,"0.3.0")

    def test_unconfigured_key_blocks_verification(self):
        with self.assertRaises(ValueError):
            trust.verify_manifest(self.manifest(),public_key="")

if __name__=="__main__":
    unittest.main()
