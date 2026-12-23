"""Safe, user-confirmed side-by-side updates for official SpacePilot releases."""
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from core import checked_directory, safe_stat
from release_trust import ASSET_NAME, MANIFEST_NAME, MAX_EXE, version_key, verify_manifest

REPO = "geeameal/SpacePilot"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases"
HASH_NAME = ASSET_NAME + ".sha256"
ALLOWED_HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com",
                 "objects.githubusercontent.com", "github-releases.githubusercontent.com"}


@dataclass(frozen=True)
class Release:
    version: str
    minimum: str
    digest: str
    size: int
    manifest: bytes
    required: bool


def safe_url(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or p.hostname not in ALLOWED_HOSTS or p.username or p.password or p.port not in (None,443):
        raise ValueError("Unexpected update server address.")
    return url


class GitHubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, safe_url(newurl))


def _open(url):
    req = urllib.request.Request(safe_url(url), headers={"User-Agent":"SpacePilot-Windows-Updater",
                                    "Accept":"application/vnd.github+json" if url.startswith("https://api.github.com/") else "*/*"})
    return urllib.request.build_opener(GitHubRedirect()).open(req, timeout=20)


def small_download(url, maximum):
    with _open(url) as response:
        safe_url(response.geturl())
        data = response.read(maximum + 1)
    if len(data)>maximum:
        raise ValueError("Update metadata exceeded size limit.")
    return data


def asset_url(version, name):
    version_key(version)
    if name not in (ASSET_NAME, MANIFEST_NAME, HASH_NAME):
        raise ValueError("Unexpected update asset name.")
    return f"{RELEASES}/download/v{version}/{name}"


def parse_metadata(data, current):
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = data.get("tag_name")
    if not isinstance(tag,str) or not tag.startswith("v"):
        return None
    version = tag[1:]
    if version_key(version) <= version_key(current):
        return None
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise ValueError("Invalid release assets.")
    def asset(name):
        found = [a for a in assets if isinstance(a,dict) and a.get("name")==name]
        if len(found)!=1 or found[0].get("browser_download_url")!=asset_url(version,name):
            raise ValueError("A required official update asset is missing.")
        return found[0]
    binary = asset(ASSET_NAME)
    asset(MANIFEST_NAME)
    asset(HASH_NAME)
    size = binary.get("size")
    if type(size) is not int or not 0<size<=MAX_EXE:
        raise ValueError("Invalid update size.")
    digest = binary.get("digest")
    if digest is not None:
        if not isinstance(digest,str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}",digest):
            raise ValueError("Invalid GitHub digest.")
        digest=digest[7:].lower()
    return version,size,digest


def check_update(current):
    try:
        data=json.loads(small_download(API,1024*1024))
    except urllib.error.HTTPError as exc:
        if exc.code==404:
            return None  # No stable release yet.
        raise
    meta=parse_metadata(data,current)
    if meta is None:
        return None
    version,size,digest=meta
    raw=small_download(asset_url(version,MANIFEST_NAME),16384)
    p=verify_manifest(raw,version=version,size=size,digest=digest)
    return Release(version,p["minimum_supported_version"],p["sha256"],size,raw,
                   version_key(current)<version_key(p["minimum_supported_version"]))


def download(release, target, progress=None):
    verify_manifest(release.manifest,version=release.version,size=release.size,digest=release.digest)
    hash_text=small_download(asset_url(release.version,HASH_NAME),4096).decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}[ \t]+\*?SpacePilot\.exe",hash_text) or hash_text.split()[0].lower()!=release.digest:
        raise ValueError("Published checksum differs from the signed manifest.")
    total=0
    hasher=hashlib.sha256()
    with _open(asset_url(release.version,ASSET_NAME)) as response, Path(target).open("xb") as out:
        safe_url(response.geturl())
        while True:
            block=response.read(512*1024)
            if not block:
                break
            total+=len(block)
            if total>release.size:
                raise ValueError("Download exceeded its signed size.")
            out.write(block)
            hasher.update(block)
            if progress:
                progress(total,release.size)
        out.flush()
        os.fsync(out.fileno())
    if total!=release.size or hasher.hexdigest()!=release.digest:
        raise ValueError("Downloaded executable failed its publisher-signed integrity check.")


def _safe_regular(path):
    import stat
    checked_directory(path.parent)
    info=safe_stat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
        raise ValueError("Managed update file is not a normal private file.")
    return info


def verify_saved(folder, current=None):
    """Revalidate on every redirect; never trust mutable update state alone."""
    folder=Path(folder)
    manifest=folder/MANIFEST_NAME
    binary=folder/ASSET_NAME
    if _safe_regular(manifest).st_size>16384:
        raise ValueError("Managed manifest too large.")
    raw=manifest.read_bytes()
    info=_safe_regular(binary)
    if info.st_size>MAX_EXE:
        raise ValueError("Managed binary too large.")
    with binary.open("rb") as stream:
        digest=hashlib.file_digest(stream,"sha256").hexdigest()
    p=verify_manifest(raw,size=info.st_size,digest=digest)
    if current is not None and version_key(p["version"])<=version_key(current):
        raise ValueError("Managed update is not newer.")
    if folder.name != p["version"]+"-"+p["sha256"][:16]:
        raise ValueError("Managed version folder identity mismatch.")
    return binary,p


def portable_available():
    if os.name!="nt" or not getattr(sys,"frozen",False):
        return False
    try:
        return not bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError,OSError):
        return False


def _clean_env():
    env=os.environ.copy()
    bundled=getattr(sys,"_MEIPASS",None)
    if bundled:
        root=os.path.normcase(os.path.abspath(bundled))
        env["PATH"]=os.pathsep.join(p for p in env.get("PATH","").split(os.pathsep)
                                    if p and not (os.path.normcase(os.path.abspath(p.strip('"')))==root or
                                       os.path.normcase(os.path.abspath(p.strip('"'))).startswith(root+os.sep)))
    env["PYINSTALLER_RESET_ENVIRONMENT"]="1"
    return env


@contextmanager
def _external_context():
    # Avoid inheriting the live PyInstaller DLL search folder.
    if os.name!="nt" or not getattr(sys,"frozen",False):
        yield
        return
    kernel=ctypes.windll.kernel32
    buf=ctypes.create_unicode_buffer(32768)
    size=kernel.GetDllDirectoryW(len(buf),buf)
    kernel.SetDllDirectoryW(None)
    try:
        yield
    finally:
        kernel.SetDllDirectoryW(buf.value if size else None)


def _smoke(binary, version):
    with _external_context():
        result=subprocess.run([str(binary),"--self-test","--expected-version",version],cwd=str(binary.parent),
                              env=_clean_env(),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,timeout=90,shell=False)
    if result.returncode!=0:
        raise RuntimeError("Downloaded SpacePilot failed its startup self-test.")


def _launch(binary):
    with _external_context():
        child=subprocess.Popen([str(binary),"--ignore-managed"],cwd=str(binary.parent),env=_clean_env(),
                               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,shell=False)
    time.sleep(3)
    if child.poll() is not None:
        raise RuntimeError("New version closed during startup. The previous version remains available.")
    return child


def _versions(root):
    root=Path(root)
    checked_directory(root)
    path=root/"versions"
    path.mkdir(exist_ok=True)
    checked_directory(path)
    return path


def _activate(root, name):
    root=Path(root)
    checked_directory(root)
    fd,tmp=tempfile.mkstemp(prefix=".update-state-",dir=root)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as fout:
            json.dump({"active_folder":name},fout)
            fout.flush()
            os.fsync(fout.fileno())
        os.replace(tmp,root/"active-update.json")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def install_and_launch(release,current,root,progress=None):
    if not portable_available():
        raise RuntimeError("In-app installation requires the non-elevated official Windows executable.")
    if version_key(release.version)<=version_key(current):
        raise ValueError("Not a newer version.")
    verify_manifest(release.manifest,version=release.version,size=release.size,digest=release.digest)
    versions=_versions(root)
    folder=versions/(release.version+"-"+release.digest[:16])
    if folder.exists():
        binary,_=verify_saved(folder,current)
    else:
        if shutil.disk_usage(versions).free < release.size + 100*1024*1024:
            raise RuntimeError("Not enough free space to safely install the update.")
        with tempfile.TemporaryDirectory(prefix="stage-",dir=versions) as temp:
            stage=Path(temp)/folder.name
            stage.mkdir()
            download(release,stage/ASSET_NAME,progress)
            (stage/MANIFEST_NAME).write_bytes(release.manifest)
            verify_saved(stage,current)
            # Rename without replacing any existing version.
            stage.rename(folder)
        binary,_=verify_saved(folder,current)
    if progress:
        progress(0,0)
    _smoke(binary,release.version)
    _launch(binary)
    _activate(root,folder.name)
    return binary


def redirect_to_managed(current,root):
    if not portable_available():
        return False
    try:
        root=Path(root)
        state=root/"active-update.json"
        if _safe_regular(state).st_size>4096:
            return False
        name=json.loads(state.read_text(encoding="utf-8")).get("active_folder","")
        if not isinstance(name,str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]{16}",name):
            return False
        binary,_=verify_saved(_versions(root)/name,current)
        _launch(binary)
        return True
    except (OSError,ValueError,TypeError,RuntimeError,AttributeError):
        return False
