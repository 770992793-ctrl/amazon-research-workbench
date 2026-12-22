"""Signed, fixed-source Windows onedir updates. No user-controlled URLs or shell."""
import base64
import ctypes
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from urllib.parse import urlsplit
from .ed25519_verify import verify
from .version import APP_VERSION, GITHUB_REPO

RELEASE_PUBLIC_KEY_HEX = "ca98836f2769c0d2377d39b2808dbf5a29cf444d75f04af2bc9c2a6c1e4fad5d"
HOSTS = {"api.github.com","github.com","objects.githubusercontent.com","release-assets.githubusercontent.com"}
REPO_URL = "https://github.com/"+GITHUB_REPO
LATEST = "https://api.github.com/repos/"+GITHUB_REPO+"/releases/latest"
NAME = "AmazonResearchWorkbench"
EXE = NAME+".exe"
MANIFEST = "update-manifest.json"
MAX_TOTAL, MAX_FILE, MAX_FILES = 256<<20, 128<<20, 2000
INSTALL_LOCK, CHECK_LOCK = threading.Lock(), threading.Lock()
_cache = None


def require(ok):
    if not ok:
        raise ValueError("更新包或运行环境校验失败")


def parse_semver(value):
    require(isinstance(value,str) and re.fullmatch(r"(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}",value,re.ASCII))
    return tuple(map(int,value.split(".")))


def checked_url(url):
    require(isinstance(url,str) and url.isascii() and "\\" not in url and
            all(32<ord(c)<127 for c in url))
    parsed=urlsplit(url)
    require(parsed.scheme=="https" and parsed.netloc in HOSTS and not parsed.fragment)
    return url


class Redirect(urllib.request.HTTPRedirectHandler):
    max_redirections=5

    def __init__(self):
        super().__init__()
        self.hops=0

    def redirect_request(self,req,fp,code,msg,headers,newurl):
        self.hops+=1
        require(self.hops<=5)
        checked_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def download(url,limit):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),Redirect())
    request=urllib.request.Request(checked_url(url),headers={"User-Agent":NAME+"/"+APP_VERSION})
    with opener.open(request,timeout=6) as stream:
        checked_url(stream.geturl())
        require(stream.status==200)
        data=stream.read(limit+1)
        require(0<len(data)<=limit)
        return data


def canonical(manifest):
    return json.dumps({k:v for k,v in manifest.items() if k!="signature"},
                      ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def verified_manifest(manifest,version,current):
    require(set(manifest)=={"version","min_supported_version","asset_name","sha256","size",
                            "published_at","signature"})
    signature=base64.b64decode(manifest["signature"],validate=True)
    require(verify(bytes.fromhex(RELEASE_PUBLIC_KEY_HEX),canonical(manifest),signature))
    require(manifest["version"]==version and parse_semver(version)>parse_semver(current)
            >=parse_semver(manifest["min_supported_version"]))
    require(manifest["asset_name"]==asset_name(version) and type(manifest["size"]) is int
            and 0<manifest["size"]<=MAX_TOTAL and re.fullmatch("[a-f0-9]{64}",manifest["sha256"])
            and isinstance(manifest["published_at"],str) and manifest["published_at"])
    return manifest


def asset_name(version):
    return "Amazon-Research-Workbench-v%s-Windows-x64.zip"%version


def release():
    data=json.loads(download(LATEST,2<<20))
    require(data["draft"] is False and data["prerelease"] is False)
    tag=data["tag_name"]
    version=tag.removeprefix("v")
    newer=parse_semver(version)>parse_semver(APP_VERSION)
    prefix=REPO_URL+"/releases/download/"+tag+"/"
    names={a["name"] for a in data.get("assets",[]) if a.get("browser_download_url")==prefix+a["name"]}
    return dict(status="available" if newer else "current",has_update=newer,latest_version=version,
                release_url=REPO_URL+"/releases/tag/"+tag,notes=str(data.get("body") or "")[:32000],
                signed_assets={MANIFEST,asset_name(version)}<=names,sha256_available="SHA256SUMS.txt" in names,
                prefix=prefix)


def supported():
    return os.name=="nt" and bool(getattr(sys,"frozen",False))


def check(enabled,force=False):
    global _cache
    result=dict(current_version=APP_VERSION,is_frozen=supported(),has_update=False,status="unsupported")
    if not enabled or not supported():
        return result
    with CHECK_LOCK:
        if not force and _cache and time.monotonic()-_cache[0]<21600:
            return dict(_cache[1],cached=True)
        try:
            result.update(release())
            result.pop("prefix")
        except urllib.error.HTTPError as exc:
            exc.close()
            result.update(status="rate_limited" if exc.code in (403,429) else "offline")
        except Exception:
            result.update(status="offline")
        result["checked_at"]=int(time.time())
        _cache=time.monotonic(),result
        return dict(result)


def plain(path,directory=True):
    info=path.lstat()
    require(not getattr(info,"st_file_attributes",0)&0x400 and
            (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink==1))
    require(path.resolve(strict=True)==path)
    return path


def safe_path(path):
    require(path.is_absolute() and ".." not in path.parts)
    for parent in list(reversed(path.parents))+[path]:
        plain(parent)
    return path


def local():
    # Use the OS known folder, never an inherited LOCALAPPDATA override.
    buf=ctypes.create_unicode_buffer(32768)
    require(ctypes.windll.shell32.SHGetFolderPathW(None,28,None,0,buf)==0)
    return safe_path(Path(buf.value))


def roots():
    root=local()
    target=root/"Programs"/NAME
    updates=root/NAME/"updates"
    for p in (updates.parent,updates):
        p.mkdir(exist_ok=True)
        plain(p)
    return safe_path(target),safe_path(updates)


def allowed_target(target):
    safe_path(target)
    plain(target/EXE,False)
    require(not any((target/name).exists() for name in ("private-data",".user_data","workbench.sqlite3")))
    require(Path(sys.executable)==target/EXE)
    with tempfile.TemporaryFile(dir=target.parent),tempfile.TemporaryFile(dir=target):
        pass


DEVICE=re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|(?:COM|LPT)[0-9¹²³])",re.I)


def members(archive):
    entries=archive.infolist()
    require(0<len(entries)<=MAX_FILES and sum(x.file_size for x in entries)<=MAX_TOTAL)
    seen=set()
    for item in entries:
        name=item.orig_filename
        require(item.filename==name and "\\" not in name and item.file_size<=MAX_FILE
                and not item.flag_bits&1 and not item.external_attr&0x400
                and stat.S_IFMT(item.external_attr>>16) in (0,stat.S_IFREG,stat.S_IFDIR))
        parts=name.removesuffix("/").split("/")
        for part in parts:
            require(part and part==part.rstrip(" .") and not re.search(r'[\x00-\x1f:*?"<>|]',part)
                    and not DEVICE.fullmatch(part.split(".")[0].rstrip())
                    and part.casefold() not in ("private-data",".user_data"))
        if parts[0]==NAME:
            parts=parts[1:]
        if not parts and item.is_dir():
            continue
        require(parts and len(parts)<=64)
        key="/".join(parts).casefold()
        require(key not in seen)
        seen.add(key)
        if not item.is_dir():
            yield item,Path(*parts)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unpack(blob,directory=None):
    """Hash the signed zip contents independently. Never trust a staging index."""
    expected={}
    total=0
    if directory:
        safe_path(directory)
        require(not any(directory.iterdir()))
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        for item,relative in members(archive):
            with archive.open(item) as source:
                data=source.read(MAX_FILE+1)
            total+=len(data)
            require(len(data)==item.file_size and total<=MAX_TOTAL)
            expected[relative]=digest(data)
            if directory:
                parent=directory
                for part in relative.parts[:-1]:
                    parent=parent/part
                    parent.mkdir(exist_ok=True)
                    plain(parent)
                target=parent/relative.name
                require(directory in target.resolve().parents)
                with target.open("xb") as output:
                    output.write(data)
                plain(target,False)
    require(Path(EXE) in expected)
    if directory:
        verify_tree(directory,expected)
    return expected


def verify_tree(directory,expected):
    safe_path(directory)
    seen=set()
    allowed={p for path in expected for p in path.parents}
    def visit(folder):
        for path in folder.iterdir():
            rel=path.relative_to(directory)
            if path.is_dir():
                require(rel in allowed)
                visit(plain(path))
            else:
                require(rel in expected and rel not in seen)
                with plain(path,False).open("rb") as source:
                    require(digest(source.read(MAX_FILE+1))==expected[rel])
                seen.add(rel)
    visit(directory)
    require(seen==set(expected))


def package(stage,version,current):
    safe_path(stage)
    info=plain(stage.with_suffix(".json"),False)
    require(info.stat().st_size<=65536)
    manifest=verified_manifest(json.loads(info.read_bytes()),version,current)
    with plain(stage.with_suffix(".zip"),False).open("rb") as source:
        data=source.read(manifest["size"]+1)
    require(len(data)==manifest["size"] and hmac.compare_digest(digest(data),manifest["sha256"]))
    return data


def prepare(release_data,updates):
    safe_path(updates)
    require(release_data["has_update"] and release_data["signed_assets"])
    version=release_data["latest_version"]
    prefix=release_data["prefix"]
    raw=download(prefix+MANIFEST,65536)
    manifest=verified_manifest(json.loads(raw),version,APP_VERSION)
    blob=download(prefix+manifest["asset_name"],manifest["size"])
    require(len(blob)==manifest["size"] and digest(blob)==manifest["sha256"])
    stage=Path(tempfile.mkdtemp(prefix="stage-",dir=updates))
    try:
        for suffix,content in ((".json",raw),(".zip",blob)):
            with stage.with_suffix(suffix).open("xb") as target:
                target.write(content)
        unpack(blob,stage)
        verify_tree(stage,unpack(package(stage,version,APP_VERSION)))
        return stage
    except Exception:
        discard(stage)
        raise


def discard(stage):
    shutil.rmtree(stage,ignore_errors=True)
    for suffix in (".json",".zip",".ready"):
        stage.with_suffix(suffix).unlink(missing_ok=True)


def launch(path,*args):
    # Keep cwd, PyInstaller's DLL search and loaded DLLs outside the swap destination.
    env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1")
    return subprocess.Popen([str(path),*args],cwd=str(path.parent.parent),env=env,shell=False)


def retry(action,seconds=12):
    delay=0.08
    deadline=time.monotonic()+seconds
    while True:
        try:
            return action()
        except OSError:
            if time.monotonic()>=deadline:
                raise
            time.sleep(delay)
            delay=min(1,delay*2)


def install(enabled,data,exit_app):
    if not enabled or not supported() or not exit_app:
        return dict(status="unsupported")
    if data.get("confirm") is not True:
        return dict(status="confirmation_required")
    if not INSTALL_LOCK.acquire(False):
        return dict(status="busy")
    stage=helper=None
    handed=False
    try:
        try:
            target,updates=roots()
            allowed_target(target)
        except (ValueError,OSError):
            return dict(status="manual_required")
        info=release()
        if not info["has_update"] or not info["signed_assets"]:
            return dict(status="manual_required")
        version=info["latest_version"]
        require(data.get("version",version)==version)
        stage=prepare(info,updates)
        nonce=secrets.token_hex(24)
        require(roots()==(target,updates))
        allowed_target(target)
        verify_tree(stage,unpack(package(stage,version,APP_VERSION)))
        helper=launch(stage/EXE,"--apply-update","--target-dir",str(target),
                      "--parent-pid",str(os.getpid()),"--stage-dir",str(stage),
                      "--expected-version",version,"--from-version",APP_VERSION,"--launch-id",nonce)
        ready=stage.with_suffix(".ready")
        deadline=time.monotonic()+30
        while time.monotonic()<deadline and helper.poll() is None:
            safe_path(stage)
            if ready.is_file() and plain(ready,False).read_bytes()==nonce.encode():
                exit_app()
                handed=True
                return dict(status="installing")
            time.sleep(.1)
        return dict(status="failed")
    except Exception:
        return dict(status="failed")
    finally:
        if not handed:
            try:
                if helper is not None and helper.poll() is None:
                    helper.kill()
                    helper.wait(timeout=5)
                if stage:
                    discard(stage)
            finally:
                INSTALL_LOCK.release()


class Processes:
    """Hold process handles to defeat PID reuse. Observe only the owner's WebView tree."""
    def __init__(self):
        from ctypes import wintypes as w
        self.api=k=ctypes.WinDLL("kernel32",use_last_error=True)
        k.OpenProcess.restype=k.CreateToolhelp32Snapshot.restype=k.CreateJobObjectW.restype=w.HANDLE
        self.job=None
        self.handles=[]
        self.w=w

    def bind(self,pid):
        handle=self.api.OpenProcess(0x101000,False,pid)
        if not handle:
            return None
        handle=self.w.HANDLE(handle)
        self.handles.append(handle)
        buf=ctypes.create_unicode_buffer(32768)
        size=self.w.DWORD(len(buf))
        if self.api.QueryFullProcessImageNameW(handle,0,buf,ctypes.byref(size)):
            return Path(buf.value)
        return None

    def children(self,pid):
        w=self.w
        class Entry(ctypes.Structure):
            _fields_=[("size",w.DWORD),("use",w.DWORD),("pid",w.DWORD),("heap",ctypes.c_size_t),
                      ("mod",w.DWORD),("threads",w.DWORD),("parent",w.DWORD),("priority",w.LONG),
                      ("flags",w.DWORD),("exe",w.WCHAR*260)]
        snap=w.HANDLE(self.api.CreateToolhelp32Snapshot(2,0))
        require(snap.value!=w.HANDLE(-1).value)
        try:
            row=Entry()
            row.size=ctypes.sizeof(row)
            more=self.api.Process32FirstW(snap,ctypes.byref(row))
            tree={}
            while more:
                if row.exe.lower()=="msedgewebview2.exe":
                    tree.setdefault(row.parent,[]).append(row.pid)
                more=self.api.Process32NextW(snap,ctypes.byref(row))
            pending=[pid]
            seen={pid}
            while pending:
                for child in tree.get(pending.pop(),[]):
                    if child not in seen:
                        seen.add(child)
                        self.bind(child)
                        pending.append(child)
        finally:
            self.api.CloseHandle(snap)

    def parent_exited(self):
        return bool(self.handles) and self.api.WaitForSingleObject(self.handles[0],0)==0

    def wait(self):
        until=time.monotonic()+30
        for handle in self.handles:
            require(self.api.WaitForSingleObject(handle,max(0,int(1000*(until-time.monotonic()))))==0)

    def track_new(self,proc):
        # A private, unnamed job contains only the exact process we created and
        # its children. No process-name or PID based termination on rollback.
        job=self.w.HANDLE(self.api.CreateJobObjectW(None,None))
        require(job.value)
        self.handles.append(job)
        require(self.api.AssignProcessToJobObject(job,self.w.HANDLE(int(proc._handle))))
        self.job=job

    def stop_new(self):
        if self.job:
            self.api.TerminateJobObject(self.job,2)

    def close(self):
        for handle in self.handles:
            self.api.CloseHandle(handle)


def heartbeat(path,version,nonce):
    require(supported() and version==APP_VERSION and re.fullmatch("[0-9a-f]{48}",nonce))
    target,updates=roots()
    require(Path(sys.executable)==target/EXE and path==updates/("health-"+nonce+".json"))
    with path.open("x",encoding="utf-8") as out:
        json.dump(dict(ready=True,version=APP_VERSION,launch_id=nonce,pid=os.getpid()),out)


def healthy(proc,path,version,nonce):
    deadline=time.monotonic()+30
    while time.monotonic()<deadline and proc.poll() is None:
        try:
            safe_path(path.parent)
            if plain(path,False).stat().st_size<=1024:
                value=json.loads(path.read_bytes())
                if (isinstance(value,dict) and value.get("ready") is True and
                    value.get("version")==version and value.get("launch_id")==nonce
                    and value.get("pid")==proc.pid and proc.poll() is None):
                    return True
        except (OSError,ValueError):
            pass
        time.sleep(.15)
    return False


def installation_id(target):
    """Pin the old folder and binary across process exit and every retry."""
    directory=safe_path(target).stat()
    binary=plain(target/EXE,False).stat()
    return (directory.st_dev,directory.st_ino,binary.st_dev,binary.st_ino,
            binary.st_size,binary.st_mtime_ns)


def restart_old(target,original):
    require(installation_id(target)==original)
    launch(target/EXE)


def matching_folder(path,identity):
    require(os.path.samestat(safe_path(path).stat(),identity))
    return path


def remove_owned(path,identity):
    try:
        shutil.rmtree(matching_folder(path,identity))
    except (OSError,ValueError):
        pass


def swap(target,payload,expected,updates,version,original,owner,identity):
    nonce=secrets.token_hex(24)
    hb=updates/("health-"+nonce+".json")
    backup=target.with_name(NAME+f".bak-{time.time_ns()}")
    failed=target.with_name(NAME+".failed-"+nonce)
    moved=placed=False
    proc=None
    try:
        verify_tree(matching_folder(payload,identity),expected)
        safe_path(target)
        plain(target/EXE,False)
        require(not hb.exists())
        def move_old():
            require(installation_id(target)==original)
            target.rename(backup)
        retry(move_old)
        moved=True
        def move_new():
            require(installation_id(backup)==original)
            verify_tree(matching_folder(payload,identity),expected)
            payload.rename(target)
        retry(move_new)
        placed=True
        verify_tree(matching_folder(target,identity),expected)
        proc=launch(target/EXE,"--post-update-heartbeat",str(hb),"--expected-version",version,
                    "--launch-id",nonce)
        owner.track_new(proc)
        if not healthy(proc,hb,version,nonce):
            raise TimeoutError
        return True
    except Exception as exc:
        outcome="restore_failed"
        try:
            if proc:
                owner.stop_new()
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=8)
            if placed:
                retry(lambda:matching_folder(target,identity).rename(failed),30)
            if moved:
                require(installation_id(backup)==original)
                def restore():
                    require(installation_id(backup)==original)
                    backup.rename(target)
                retry(restore,30)
            restart_old(target,original)
            outcome="restored"
            if placed:
                remove_owned(failed,identity)
            return False
        finally:
            with (safe_path(updates)/("rollback-"+nonce+".txt")).open("x",encoding="utf-8") as log:
                log.write(f"{version} {type(exc).__name__} {outcome}\n")
    finally:
        try:
            safe_path(updates)
            hb.unlink(missing_ok=True)
        except (OSError,ValueError):
            pass


def apply_update(args):
    require(supported() and args.expected_version==APP_VERSION and args.parent_pid==os.getppid()
            and args.parent_pid>0 and re.fullmatch("[a-f0-9]{48}",args.launch_id))
    target,updates=roots()
    stage=Path(args.stage_dir)
    require(Path(args.target_dir)==target and stage.parent==updates and
            re.fullmatch("stage-[a-z0-9_]{8,32}",stage.name) and Path(sys.executable)==stage/EXE)
    original=installation_id(target)
    safe_path(stage)
    owner=Processes()
    payload=identity=None
    try:
        require(owner.bind(args.parent_pid)==target/EXE)
        owner.children(args.parent_pid)
        version=args.expected_version
        blob=package(stage,version,args.from_version)
        expected=unpack(blob)
        verify_tree(stage,expected)
        # Never rename the directory of this running helper. Use a same-volume
        # sibling extracted anew from the signed archive while the parent lives.
        payload=Path(tempfile.mkdtemp(prefix=".awb-new-",dir=target.parent))
        identity=safe_path(payload).stat()
        unpack(blob,payload)
        del blob
        with stage.with_suffix(".ready").open("xb") as marker:
            marker.write(args.launch_id.encode())
        try:
            owner.wait()
        except Exception:
            if owner.parent_exited():
                restart_old(target,original)
            return 2
        try:
            current=unpack(package(stage,version,args.from_version))
            require(current==expected)
            verify_tree(stage,current)
            require(roots()==(target,updates))
        except Exception:
            restart_old(target,original)
            return 2
        return 0 if swap(target,payload,current,updates,version,original,owner,identity) else 2
    finally:
        owner.close()
        # A running Windows helper cannot remove its own executable. Mark only
        # this verified stage for disposal by the next installed instance.
        if payload and stage.with_suffix(".ready").exists():
            try:
                safe_path(stage)
                stage.with_suffix(".ready").rename(stage.with_suffix(".spent"))
            except (ValueError,OSError):
                pass
        if identity:
            remove_owned(payload,identity)


def collect_spent():
    if not supported():
        return
    try:
        target,updates=roots()
        require(Path(sys.executable)==target/EXE)
        for marker in updates.glob("stage-*.spent"):
            if not re.fullmatch("stage-[a-z0-9_]{8,32}",marker.stem):
                continue
            stage=marker.with_suffix("")
            plain(marker,False)
            if stage.exists():
                safe_path(stage)
                shutil.rmtree(stage)
            discard(stage)
            marker.unlink()
    except (OSError,ValueError):
        pass


def preferences(base):
    try:
        data=json.loads((base/"update_preferences.json").read_bytes())
        return dict(automatic=data["automatic"] is True,ignored=data["ignored"])
    except (OSError,KeyError,TypeError,ValueError):
        return dict(automatic=True,ignored="")
