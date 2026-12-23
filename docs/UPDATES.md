# Official updates

SpacePilot uses publisher-signed, user-approved executable updates. The v0.3.0 source includes the mechanism, but it needs a pinned public key and matching GitHub Actions secret before signed builds can be published. An unsigned development build with no pinned key must be upgraded manually once to the trusted bridge release.

## User experience
- SpacePilot checks the official GitHub stable releases at launch and daily during use. You can also check manually in **Monitoring & updates**.
- The latest release must contain SpacePilot.exe, SpacePilot.exe.sha256 and SpacePilot-update.json. The Ed25519-signed manifest binds the product identity, version, required floor, executable name, size and SHA-256 digest. A manifest from another product will not be accepted.
- Optional updates can be declined. A verified required update pauses new archive/large-file/cleanup scans and permanent cleanup, but existing file access, review/export and monitoring controls remain available. No automatic deletion, remote machine lock, or silent installation is introduced.
- A user-confirmed installation downloads and verifies the actual EXE, prepares a separate folder under the current user's LocalAppData/SpacePilot/versions directory, tests its packaged version, then launches it and records it as active. The previous working binary remains available. Managed copies are verified again before redirection. The app never requests elevation.
- If the check fails, no lock is applied. If installation fails, the old app stays usable and the session's update gate is lifted. Internet access is needed only for updates; no file lists, history, or user data are uploaded.
- Existing official launchers follow the signed newer managed version. For recovery, launch the original EXE with `--ignore-managed`. Previous versions are not deleted automatically. Builds are not Windows Authenticode-signed, so a publisher warning may still appear.
- Older unconfigured versions and independently modified MIT-licensed copies cannot be forced to update. This is a cooperative signed update policy, not payment or license enforcement.

## Publisher: activate a separate SpacePilot key

Do this on your own computer, not in chat or GitHub.

1. Clone/download this repository. Open PowerShell in the source folder and install the signing dependency:
   ```powershell
   py -3 -m pip install -r requirements.txt
   ```
2. Generate a new private key **outside the repository**. The optional clipboard flag copies the secret directly for GitHub entry:
   ```powershell
   py -3 scripts/create_signing_key.py "$env:USERPROFILE\SpacePilot-signing-private.txt" --copy-secret
   ```
   The script displays only the public key. Store a protected offline backup of the private file.
3. Open [GitHub Actions secrets](https://github.com/geeameal/SpacePilot/settings/secrets/actions), choose **New repository secret**, name it `SPACEPILOT_SIGNING_PRIVATE_KEY`, paste the copied private key in Secret, and save. Clear your clipboard afterwards.
4. Provide **only the public key** for pinning in release_trust.py. Never paste your private key into chat or commit it.
5. Increment VERSION to publish the trust-bridge release and set the release-policy.json floor appropriately. The protected publisher workflow publishes a signed release only after tests and the packaged desktop smoke test pass. If the signing key is missing, it only produces a development artifact; a mismatched key fails publication.

## Publishing later
Increment VERSION in core.py for each new release. The Windows workflow builds and tests before publishing a verified binary, SHA-256 checksum and signed policy.

- Optional release: leave the minimum_supported_version unchanged.
- Required release: increase the minimum to the new release or a supported older version. The floor cannot exceed the release version.
- Protect main, the signing workflow and the Actions secret. Anyone who can modify the signing workflow or access the private key may sign arbitrary binaries.
- Test release updates on real Windows devices. For future commercial features, use clearly communicated optional paid features or plans. MIT rights on previously downloaded code remain intact.

Once signed official releases exist, the permanent executable link is https://github.com/geeameal/SpacePilot/releases/latest/download/SpacePilot.exe.
