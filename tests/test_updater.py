"""Offline updater interoperability, negative cases and Windows UI doubles."""
import base64
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, Mock, patch
import urllib.error
import zipfile

import offline
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import app
import desktop
import build_desktop
from workbench import updater as u
from workbench.ed25519_verify import verify

read_release=u.download
probe_http=desktop._wait_health
spawn_child=u.launch
process_class=u.Processes


def setUpModule():
    offline.activate()


def archive(entries):
    fp=io.BytesIO()
    with zipfile.ZipFile(fp,"w",zipfile.ZIP_DEFLATED) as z:
        for key,value in entries:
            z.writestr(key,value)
    return fp.getvalue()


class Sandbox(unittest.TestCase):
    def stub(self,obj,name,**opts):
        p=patch.object(obj,name,**opts)
        self.addCleanup(p.stop)
        return p.start()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.stub(u,"local",return_value=self.base)
        self.stub(u,"supported",return_value=True)
        self.stub(u,"INSTALL_LOCK",new=threading.Lock())
        self.stub(u,"_cache",new=None)
        self.spawn=self.stub(u,"launch",side_effect=AssertionError("unexpected launch"))
        self.fetch=self.stub(u,"download",side_effect=AssertionError("unexpected download"))
        self.processes=self.stub(u,"Processes")
        self.target=self.base/"Programs"/u.NAME
        self.target.mkdir(parents=True)
        (self.target/u.EXE).write_bytes(b"old")
        self.stub(sys,"executable",new=str(self.target/u.EXE))
        self.updates=u.roots()[1]


class Updates(Sandbox):
    def setUp(self):
        super().setUp()
        self.private=Ed25519PrivateKey.generate()
        self.stub(u,"RELEASE_PUBLIC_KEY_HEX",new=self.private.public_key().public_bytes_raw().hex())
        self.version="3.3.1"
        self.nonce="e1"*24
        self.blob=archive([(u.NAME+"/"+u.EXE,b"new"),(u.NAME+"/assets/icon",b"image")])
        self.manifest=self.sign()
        self.prefix=u.REPO_URL+"/releases/download/v"+self.version+"/"
        self.release=dict(draft=False,prerelease=False,tag_name="v"+self.version,
                          assets=[dict(name=n,browser_download_url=self.prefix+n)
                                  for n in (u.MANIFEST,u.asset_name(self.version))])
        self.files={u.LATEST:json.dumps(self.release).encode(),
                    self.prefix+u.MANIFEST:json.dumps(self.manifest).encode(),
                    self.prefix+u.asset_name(self.version):self.blob}
        self.fetch.side_effect=lambda url,limit:self.files[url]
        self.proc=Mock(pid=456)
        self.proc.poll.return_value=None
        self.spawn.side_effect=None
        self.spawn.return_value=self.proc

    def sign(self,**changes):
        data=dict(version=self.version,asset_name=u.asset_name(self.version),sha256=u.digest(self.blob),
                  size=len(self.blob),min_supported_version="3.2.0",published_at="2026-12-22T00:00:00Z")
        data.update(changes)
        data["signature"]=base64.b64encode(self.private.sign(u.canonical(data))).decode()
        return data

    def test_rfc8032_vector(self):
        pub=bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        sig=bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
                          "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
        self.assertTrue(verify(pub,b"",sig))
        self.assertFalse(verify(pub,b"different",sig))
        self.assertFalse(verify(pub,b"",sig[:-1]))

    def test_signed_manifest_version_size(self):
        self.assertEqual(u.verified_manifest(self.manifest,self.version,u.APP_VERSION),self.manifest)
        for v in ("3.2","3.02.1","3.2.1-rc","3.2.1+foo","v3.2.1","3.2.1\n","-3.2.1"):
            with self.assertRaises(ValueError):
                u.parse_semver(v)
        for m in [dict(self.manifest,signature=""),dict(self.manifest,size=1),
                  self.sign(min_supported_version="4.0.0"),self.sign(size=0),
                  self.sign(size=True),self.sign(asset_name="bad"),self.sign(extra=True)]:
            with self.assertRaises(ValueError):
                u.verified_manifest(m,self.version,u.APP_VERSION)
        for current in (self.version,"4.0.0"):
            with self.assertRaises(ValueError):
                u.verified_manifest(self.manifest,self.version,current)

    def test_build_signed_unsigned_in_memory(self):
        file=self.base/u.asset_name(self.version)
        file.write_bytes(self.blob)
        build_desktop.release_files(file,self.version)
        self.assertIn(u.digest(self.blob),(self.base/"SHA256SUMS.txt").read_text())
        self.assertFalse((self.base/u.MANIFEST).exists())
        # Virtual path only. No private material touches the filesystem.
        with self.assertRaises(ValueError):
            build_desktop.release_files(file,self.version,file)
        pem=self.private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption())
        with patch.object(build_desktop,"__file__",str(self.base/"virtual"/"build.py")), \
                patch.object(Path,"read_bytes",side_effect=[self.blob,pem]):
            build_desktop.release_files(file,self.version,file)
        u.verified_manifest(json.loads((self.base/u.MANIFEST).read_bytes()),self.version,u.APP_VERSION)

    def test_redirect_all_statuses_and_limit(self):
        request=u.urllib.request.Request(u.LATEST)
        for code in (301,302,303,307,308):
            for url in ("https://other.invalid/","http://github.com/","https://github.com@other.invalid",
                        "https://github.com:443/","https://github.com\\x","file:///tmp"):
                with self.assertRaises(ValueError):
                    u.Redirect().redirect_request(request,None,code,"",{},url)
        handler=u.Redirect()
        for _ in range(5):
            handler.redirect_request(request,None,302,"",{},"https://objects.githubusercontent.com/f")
        with self.assertRaises(ValueError):
            handler.redirect_request(request,None,302,"",{},u.LATEST)

    def test_fetch_final_host_timeout_and_length(self):
        response=MagicMock()
        response.__enter__.return_value=response
        response.status=200
        response.geturl.return_value=u.LATEST
        response.read.return_value=b"abc"
        with patch.object(u.urllib.request,"build_opener") as build:
            build.return_value.open.return_value=response
            self.assertEqual(read_release(u.LATEST,3),b"abc")
            self.assertEqual(build.return_value.open.call_args.kwargs["timeout"],6)
            with self.assertRaises(ValueError):
                read_release(u.LATEST,2)
            response.geturl.return_value="http://github.com/file"
            with self.assertRaises(ValueError):
                read_release(u.LATEST,3)

    def test_launch_is_native_and_new_runtime(self):
        with patch.object(u.subprocess,"Popen") as start:
            spawn_child(self.target/u.EXE,"--apply-update")
            argv=start.call_args.args[0]
            opts=start.call_args.kwargs
            self.assertEqual(argv,[str(self.target/u.EXE),"--apply-update"])
            self.assertEqual(opts["cwd"],str(self.target.parent))
            self.assertEqual(opts["env"]["PYINSTALLER_RESET_ENVIRONMENT"],"1")
            self.assertFalse(opts["shell"])

    def test_formal_release_cache_rate_limit_offline(self):
        self.assertEqual(u.check(False)["status"],"unsupported")
        self.fetch.assert_not_called()
        self.assertTrue(u.check(True)["signed_assets"])
        self.assertTrue(u.check(True)["cached"])
        self.assertEqual(self.fetch.call_count,1)
        for bad in (dict(draft=True),dict(prerelease=True),dict(tag_name="v4.0.0-dev")):
            self.files[u.LATEST]=json.dumps(dict(self.release,**bad)).encode()
            self.assertEqual(u.check(True,True)["status"],"offline")
        self.files[u.LATEST]=json.dumps(dict(self.release,tag_name="v3.0.0")).encode()
        self.assertFalse(u.check(True,True)["has_update"])
        for code in (403,429,500):
            self.fetch.side_effect=urllib.error.HTTPError(u.LATEST,code,"",{},None)
            self.assertEqual(u.check(True,True)["status"],"rate_limited" if code!=500 else "offline")

    def test_archive_paths_devices_links_and_limits(self):
        link=zipfile.ZipInfo("shortcut")
        link.external_attr=0o120777<<16
        for entry in ("../file","/abs","z:/x",r"a\b","a//c","a:stream","a/PRn.txt","cOn",
                      "aux/sub","a/Nul.txt","COM1.x","lpt9","file.","file ","private-data/a",
                      link,u.EXE.upper()):
            with self.subTest(str(entry)),self.assertRaises(ValueError):
                raw=archive([(u.EXE,b"ok"),(entry,b"bad")])
                if entry==r"a\b":
                    raw=raw.replace(b"a/b",br"a\b")  # Win32 ZIP writer normalizes separators
                u.unpack(raw)
        for key in ("MAX_FILE","MAX_TOTAL","MAX_FILES"):
            with patch.object(u,key,1),self.assertRaises(ValueError):
                u.unpack(self.blob)
        with self.assertRaises(ValueError):
            u.unpack(archive([("wrong",b"none")]))

    def test_invalid_artifacts_clean_abort(self):
        for changed in (dict(self.manifest,signature="invalid"),self.sign(size=1),
                        self.sign(sha256="0"*64)):
            self.files[self.prefix+u.MANIFEST]=json.dumps(changed).encode()
            with self.assertRaises(ValueError):
                u.prepare(u.release(),self.updates)
            self.assertFalse(list(self.updates.iterdir()))
        bad=archive([(u.EXE,b"ok"),("../outside",b"bad")])
        self.files[self.prefix+u.asset_name(self.version)]=bad
        self.files[self.prefix+u.MANIFEST]=json.dumps(self.sign(size=len(bad),sha256=u.digest(bad))).encode()
        with self.assertRaises(ValueError):
            u.prepare(u.release(),self.updates)
        self.assertFalse(list(self.updates.iterdir()))

    def test_install_preconditions_and_handshake(self):
        stop=Mock()
        for enabled,data,status in [(False,{},"unsupported"),(True,{},"confirmation_required")]:
            self.assertEqual(u.install(enabled,data,stop)["status"],status)
        args=dict(confirm=True)
        with patch.object(u,"supported",return_value=False):
            self.assertEqual(u.install(True,args,stop)["status"],"unsupported")
        with u.INSTALL_LOCK:
            self.assertEqual(u.install(True,args,stop)["status"],"busy")
        with patch.object(u,"allowed_target",side_effect=PermissionError):
            self.assertEqual(u.install(True,args,stop)["status"],"manual_required")
        with patch.object(sys,"executable",str(self.base/u.EXE)):
            self.assertEqual(u.install(True,args,stop)["status"],"manual_required")
        self.fetch.assert_not_called()
        self.proc.poll.return_value=1
        self.assertEqual(u.install(True,args,stop)["status"],"failed")
        stop.assert_not_called()
        self.assertFalse(list(self.updates.iterdir()))
        def handshake(exe,*argv):
            self.assertEqual(argv[0],"--apply-update")
            self.assertEqual(exe.parent.parent,self.updates)
            exe.parent.with_suffix(".ready").write_bytes(argv[-1].encode())
            self.proc.poll.return_value=None
            return self.proc
        self.spawn.side_effect=handshake
        self.assertEqual(u.install(True,args,stop)["status"],"installing")
        stop.assert_called_once()
        self.assertTrue(u.INSTALL_LOCK.locked())

    def test_main_rechecks_after_prepare(self):
        def corrupt(*args):
            stage=prepare(*args)
            (stage/u.EXE).write_bytes(b"changed")
            return stage
        prepare=u.prepare
        self.stub(u,"prepare",side_effect=corrupt)
        self.assertEqual(u.install(True,dict(confirm=True),Mock())["status"],"failed")
        self.spawn.assert_not_called()
        self.assertFalse(list(self.updates.iterdir()))

    def helper(self):
        stage=u.prepare(u.release(),self.updates)
        self.stub(u,"APP_VERSION",new=self.version)
        self.stub(sys,"executable",new=str(stage/u.EXE))
        self.stub(os,"getppid",return_value=789)
        self.owner=self.processes.return_value
        self.owner.bind.return_value=self.target/u.EXE
        self.args=NS(expected_version=self.version,parent_pid=789,launch_id=self.nonce,from_version="3.3.0",
                     stage_dir=str(stage),target_dir=str(self.target))
        return stage

    def test_helper_identity_and_path(self):
        stage=self.helper()
        for k,value in (("parent_pid",1),("target_dir",str(self.base)),("stage_dir",str(self.target)),
                        ("stage_dir",str(stage/".."/stage.name)),("expected_version","3.0.0")):
            with patch.object(self.args,k,value),self.assertRaises(ValueError):
                u.apply_update(self.args)
        self.owner.bind.return_value=self.base/u.EXE
        with self.assertRaises(ValueError):
            u.apply_update(self.args)
        self.spawn.assert_not_called()
        self.owner.wait.assert_not_called()

    def test_helper_rechecks_signed_files(self):
        stage=self.helper()
        for name in (stage.with_suffix(".json"),stage.with_suffix(".zip"),stage/u.EXE,stage/"assets"/"icon"):
            orig=name.read_bytes()
            name.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                u.apply_update(self.args)
            name.write_bytes(orig)
        (stage/"unexpected").touch()
        with self.assertRaises(ValueError):
            u.apply_update(self.args)
        self.spawn.assert_not_called()
        self.owner.wait.assert_not_called()

    def test_helper_rejects_substituted_target_after_parent_exit(self):
        self.helper()
        def change():
            self.target.rename(self.target.with_name("preserved"))
            self.target.mkdir()
            (self.target/u.EXE).write_bytes(b"other program")
        self.owner.wait.side_effect=change
        with self.assertRaises(ValueError):
            u.apply_update(self.args)
        self.spawn.assert_not_called()

    def test_helper_wait_lock_timeout(self):
        self.helper()
        self.owner.wait.side_effect=TimeoutError
        self.owner.parent_exited.return_value=True
        self.assertEqual(u.apply_update(self.args),2)
        self.spawn.assert_called_once_with(self.target/u.EXE)

    def test_helper_detects_change_while_waiting(self):
        stage=self.helper()
        self.owner.wait.side_effect=lambda:stage.with_suffix(".zip").write_bytes(b"changed")
        self.assertEqual(u.apply_update(self.args),2)
        self.owner.children.assert_called_once_with(self.args.parent_pid)
        self.owner.close.assert_called_once()
        self.spawn.assert_called_once_with(self.target/u.EXE)
        self.assertEqual((self.target/u.EXE).read_bytes(),b"old")

    def test_installed_launch_current_heartbeat_and_cleanup(self):
        stage=self.helper()
        def start(exe,*argv):
            self.assertEqual((exe.read_bytes(),argv[0]),(b"new","--post-update-heartbeat"))
            with patch.object(sys,"executable",str(exe)),patch.object(os,"getpid",return_value=self.proc.pid):
                u.heartbeat(Path(argv[1]),argv[3],argv[5])
            return self.proc
        self.spawn.side_effect=start
        self.assertEqual(u.apply_update(self.args),0)
        self.owner.wait.assert_called_once()
        self.owner.track_new.assert_called_once_with(self.proc)
        self.owner.stop_new.assert_not_called()
        self.assertEqual(len(list(self.target.parent.glob("*.bak-*"))),1)
        self.assertTrue(stage.exists())  # self-lock on Windows
        with patch.object(sys,"executable",str(self.target/u.EXE)):
            u.collect_spent()
        self.assertFalse(list(self.updates.iterdir()))

    def test_invalid_and_stale_heartbeats(self):
        hb=self.updates/("health-"+self.nonce+".json")
        with self.assertRaises(ValueError):
            u.heartbeat(self.base/"bad",u.APP_VERSION,self.nonce)
        for change in (dict(ready=False),dict(ready=1),dict(version="3.1.0"),dict(launch_id="old"),dict(pid=0)):
            data=dict(ready=True,version=self.version,launch_id=self.nonce,pid=self.proc.pid)
            data.update(change)
            hb.write_bytes(json.dumps(data).encode())
            with patch.object(u.time,"monotonic",side_effect=[0,29.99,30]),patch.object(u.time,"sleep"):
                self.assertFalse(u.healthy(self.proc,hb,self.version,self.nonce))

    def test_timeout_rollback_and_lock_retry(self):
        self.helper()
        rename=Path.rename
        calls=[]
        def locked(path,target):
            calls.append(path)
            if len(calls)<3 or len(calls)==5:
                raise PermissionError("simulated WebView lock")
            return rename(path,target)
        clock=[0.]
        with patch.object(Path,"rename",locked),patch.object(u.time,"monotonic",side_effect=lambda:clock[0]), \
                patch.object(u.time,"sleep",side_effect=lambda n:clock.__setitem__(0,clock[0]+n)):
            self.assertEqual(u.apply_update(self.args),2)
        self.assertGreaterEqual(clock[0],30)
        self.assertGreaterEqual(len(calls),7)
        self.owner.track_new.assert_called_once_with(self.proc)
        self.owner.stop_new.assert_called_once()
        self.proc.kill.assert_called_once()
        self.proc.wait.assert_called_once()
        self.assertEqual(self.spawn.call_count,2)
        self.spawn.assert_called_with(self.target/u.EXE)
        self.assertEqual((self.target/u.EXE).read_bytes(),b"old")
        self.assertIn("restored",next(self.updates.glob("rollback-*")).read_text())
        self.assertFalse(list(self.target.parent.glob("*.failed-*")))

    def test_job_uses_new_process_handle_only(self):
        owner=process_class.__new__(process_class)
        owner.handles=[]
        owner.job=None
        owner.api=Mock()
        owner.w=NS(HANDLE=lambda n:NS(value=n))
        owner.api.CreateJobObjectW.return_value=55
        owner.api.AssignProcessToJobObject.return_value=1
        owner.track_new(NS(pid=9,_handle=70))
        owner.api.AssignProcessToJobObject.assert_called_once_with(NS(value=55),NS(value=70))
        owner.stop_new()
        owner.api.TerminateJobObject.assert_called_once_with(NS(value=55),2)
        owner.close()
        owner.api.CloseHandle.assert_called_once_with(NS(value=55))

    def test_job_assignment_failure_restores_old(self):
        self.helper()
        self.owner.track_new.side_effect=ValueError
        self.assertEqual(u.apply_update(self.args),2)
        self.proc.kill.assert_called_once()
        self.assertEqual((self.target/u.EXE).read_bytes(),b"old")

    def test_rollback_never_moves_replaced_directory(self):
        self.helper()
        def changed(*args):
            self.target.rename(self.target.with_name("moved"))
            self.target.mkdir()
            (self.target/"unrelated").write_bytes(b"keep")
            return False
        with patch.object(u,"healthy",changed),self.assertRaises(ValueError):
            u.apply_update(self.args)
        self.assertEqual((self.target/"unrelated").read_bytes(),b"keep")
        self.assertEqual((next(self.target.parent.glob("*.bak-*"))/u.EXE).read_bytes(),b"old")
        self.assertIn("restore_failed",next(self.updates.glob("rollback-*")).read_text())

    def test_failure_during_move_restores_old(self):
        self.helper()
        rename=Path.rename
        def locked(path,target):
            if path.name.startswith(".awb-new-"):
                raise PermissionError
            return rename(path,target)
        clock=[0.]
        with patch.object(Path,"rename",locked),patch.object(u.time,"monotonic",side_effect=lambda:clock[0]), \
                patch.object(u.time,"sleep",side_effect=lambda n:clock.__setitem__(0,clock[0]+n)):
            self.assertEqual(u.apply_update(self.args),2)
        self.assertGreaterEqual(clock[0],12)
        self.spawn.assert_called_once_with(self.target/u.EXE)
        self.assertEqual((self.target/u.EXE).read_bytes(),b"old")


class Event:
    def __init__(self):
        self.handlers=[]

    def __iadd__(self,handler):
        self.handlers.append(handler)
        return self

    def __call__(self,*args):
        for handler in self.handlers:
            handler(*args)


class Desktop(Sandbox):
    def setUp(self):
        super().setUp()
        self.trace=[]
        self.win=Mock(events=NS(shown=Event(),closing=Event(),loaded=Event()))
        self.win.native.BeginInvoke.side_effect=lambda f:f()
        self.win.destroy.side_effect=lambda:self.trace.append("destroy")
        self.win.evaluate_js.side_effect=lambda js:desktop.TITLE if js=="document.title" else True
        self.web=NS(settings={},create_window=Mock(return_value=self.win),start=Mock())
        self.server=NS(serve_forever=lambda:None)
        self.stub(app,"create_server",return_value=(self.server,12345))
        self.stop=self.stub(app,"shutdown_server",side_effect=lambda _:self.trace.append("stop"))
        self.stub(desktop,"_alert")
        self.health=self.stub(desktop,"_wait_health",return_value=True)
        self.stub(u,"collect_spent")
        self.hb=self.stub(u,"heartbeat")
        self.stub(threading,"Timer",side_effect=lambda t,f:NS(start=f))
        self.stub(threading,"Thread",side_effect=lambda target,args=(),**kw:NS(start=lambda:target(*args),join=Mock()))
        p=patch.dict(sys.modules,webview=self.web)
        p.start()
        self.addCleanup(p.stop)
        trace=self.trace
        class Icon:
            def __init__(self):
                self.MouseClick=Event()
                self.DoubleClick=Event()

            def __setattr__(self,name,value):
                if name=="Visible":
                    trace.append("show" if value else "hide")
                object.__setattr__(self,name,value)

            def Dispose(self):
                trace.append("dispose")
        self.menu=Mock()
        self.forms=NS(NotifyIcon=Icon,MouseButtons=NS(Left=1),ContextMenuStrip=lambda:self.menu)
        self.drawing=NS(Icon=Mock())
        def start(tray):
            tray.action=lambda f:f
            tray.setup(self.forms,self.drawing)
            self.tray=tray
        self.start_tray=start
        def run(**kw):
            self.win.events.shown()
            self.win.events.loaded()
            self.win.events.closing()
        self.web.start.side_effect=run

    def gui(self,argv):
        with patch.object(desktop.Tray,"start",self.start_tray):
            value=desktop.main(argv)
        self.assertEqual(self.web.create_window.call_args.kwargs["title"],"亚马逊选品工作台")
        return value

    def test_startup_backup_before_schema_and_unlock(self):
        events=[]
        with patch.multiple(app,BASE=self.base,startup_backup=lambda:events.append("backup"),
                           init_db=lambda:events.append("schema"),load_config_tokens=lambda:None):
            app._open_data(self.server)
            try:
                self.assertEqual(events,["backup","schema"])
            finally:
                self.server.data_lock.close()
            app._open_data(self.server)
            self.server.data_lock.close()

    def test_service_identity_probe(self):
        response=MagicMock()
        response.__enter__.return_value=response
        response.status=200
        response.read.side_effect=[b'{"service":"wrong"}',b'{"service":"amazon-research-workbench-share"}']
        with patch.object(desktop.urllib.request,"urlopen",return_value=response) as url:
            self.assertTrue(probe_http(12345))
            self.assertEqual(url.call_count,2)

    def test_sta_dispatcher_hides_and_disposes(self):
        tray=desktop.Tray(self.win)
        thread=Mock()
        apartment=NS(STA="sta")
        threading_net=NS(Thread=Mock(return_value=thread),ThreadStart=lambda fn:fn,ApartmentState=apartment)
        app_loop=Mock()
        control=Mock(IsDisposed=False)
        self.forms.Control=lambda:control
        self.forms.Application=app_loop
        windows=NS(Forms=self.forms)
        system=NS(Action=lambda f:f,Threading=threading_net,Windows=windows,Drawing=self.drawing)
        control.BeginInvoke.side_effect=lambda action:action()
        app_loop.Run.side_effect=tray.dispose
        with patch.dict(sys.modules,{"System":system,"System.Threading":threading_net,
                                     "System.Windows":windows,"System.Windows.Forms":self.forms,
                                     "System.Drawing":self.drawing}),patch.object(desktop.os,"name","nt"), \
                patch.object(desktop,"_icon_path",return_value="app.ico"):
            tray.start()
            tray.loop()
        thread.SetApartmentState.assert_called_once_with(apartment.STA)
        app_loop.Run.assert_called_once()
        app_loop.ExitThread.assert_called_once()
        thread.Join.assert_called_once()
        control.Dispose.assert_called_once()
        self.assertEqual(self.trace,["show","hide","dispose"])

    def test_title_click_restore_activate_menu_exit(self):
        tray=desktop.Tray(self.win)
        self.start_tray(tray)
        self.assertEqual(tray.icon.Text,"亚马逊选品工作台")
        self.assertTrue(self.drawing.Icon.call_args.args[0].endswith("app.ico"))
        tray.icon.MouseClick(None,NS(Button=2))
        self.win.restore.assert_not_called()
        tray.icon.MouseClick(None,NS(Button=1))
        tray.icon.DoubleClick()
        first,last=self.menu.Items.Add.call_args_list
        self.assertEqual((first.args[0],last.args[0]),("打开主窗口","退出工作台"))
        first.args[2]()
        for f in (self.win.restore,self.win.show,self.win.native.Activate):
            self.assertEqual(f.call_count,3)
        last.args[2]()
        last.args[2]()
        tray.exit()
        self.assertEqual(self.trace,["show","hide","dispose","destroy"])

    def test_normal_close(self):
        self.assertEqual(self.gui([]),0)
        self.assertEqual(self.trace,["show","hide","dispose","stop"])

    def test_update_exit(self):
        self.web.start.side_effect=lambda **kw:(self.win.events.shown(),self.server.exit_app())
        self.assertEqual(self.gui([]),0)
        self.assertEqual(self.trace,["show","hide","dispose","destroy","stop"])

    def test_smoke_gui_and_log(self):
        log=self.base/"smoke.txt"
        self.assertEqual(self.gui(["--smoke-gui","--smoke-log",str(log)]),0)
        self.assertTrue(self.server.smoke)
        self.assertIn("GUI_SMOKE_OK",log.read_text(encoding="utf-8"))
        self.assertEqual(self.trace,["show","hide","dispose","destroy","stop"])

    def test_smoke_gui_missing_dom(self):
        self.win.evaluate_js.side_effect=lambda js:False
        self.assertEqual(self.gui(["--smoke-gui"]),2)
        self.assertEqual(self.trace,["show","hide","dispose","destroy","stop"])

    def test_smoke_headless(self):
        log=self.base/"ok.txt"
        response=MagicMock()
        response.__enter__.return_value=NS(status=200,headers={},read=lambda n:b"csrf-token")
        with patch.object(desktop.urllib.request,"urlopen",return_value=response) as get:
            self.assertEqual(desktop.main(["--smoke-test","--smoke-log",str(log)]),0)
            self.assertEqual(get.call_count,3)
        self.assertIn("DESKTOP_SMOKE_OK",log.read_text())
        self.assertEqual(self.trace,["stop"])
        self.web.create_window.assert_not_called()

    def test_smoke_network_failure(self):
        with patch.object(desktop.urllib.request,"urlopen",side_effect=TimeoutError):
            self.assertEqual(desktop.main(["--smoke-test"]),2)
        self.stop.assert_called_once()
        self.web.create_window.assert_not_called()

    def test_tray_start_failure_fallback(self):
        with patch.dict(sys.modules,{"System":None}):
            self.assertEqual(desktop.main([]),0)
        self.assertEqual(self.trace,["stop"])
        self.web.start.assert_called_once()

    def test_health_failure(self):
        self.health.return_value=False
        self.assertEqual(desktop.main([]),1)
        self.stop.assert_called_once()
        self.hb.assert_not_called()

    def test_apply_dispatch_without_gui(self):
        with patch.object(u,"apply_update",return_value=0):
            self.assertEqual(desktop.main(["--apply-update"]),0)
        with patch.object(u,"apply_update",side_effect=ValueError):
            self.assertEqual(desktop.main(["--apply-update"]),2)
        app.create_server.assert_not_called()

    def test_heartbeat_after_loaded(self):
        args=["--post-update-heartbeat","fake","--launch-id","nonce","--expected-version",u.APP_VERSION]
        self.assertEqual(desktop.main(args+["--smoke-test"]),2)
        self.assertEqual(self.gui(args),0)
        self.hb.assert_called_once_with(Path("fake"),u.APP_VERSION,"nonce")
        self.assertEqual(self.health.call_count,2)


if __name__=="__main__":
    unittest.main(verbosity=2)
