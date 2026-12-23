"""Run locally as publisher. Private key never goes into the source repository."""
import argparse
import os
from pathlib import Path
import subprocess
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("private_file",help="New private key file OUTSIDE the repository.")
    parser.add_argument("--copy-secret",action="store_true",help="On Windows, copy the private key to the clipboard for GitHub secret entry.")
    args=parser.parse_args()
    target=Path(args.private_file).expanduser().resolve()
    if target.is_relative_to(Path(__file__).resolve().parent.parent):
        raise ValueError("Private key must be saved outside the source repository.")
    key=Ed25519PrivateKey.generate()
    private=key.private_bytes_raw().hex()
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",encoding="ascii") as out:
        out.write(private)
    print("PUBLIC KEY:",key.public_key().public_bytes_raw().hex())
    print("Private key saved locally. Keep a protected offline backup; never send or commit it.")
    if args.copy_secret:
        if os.name!="nt":
            raise RuntimeError("Clipboard support is Windows-only.")
        subprocess.run([str(Path(os.environ["SystemRoot"])/"System32"/"clip.exe")],input=private,text=True,check=True)
        print("Private key copied to clipboard. Paste into GitHub Actions secret SPACEPILOT_SIGNING_PRIVATE_KEY, then clear clipboard.")

if __name__=="__main__":
    main()
