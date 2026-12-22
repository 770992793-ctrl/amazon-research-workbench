# -*- coding: utf-8 -*-
"""Windows desktop shell for Amazon Research Workbench (Edge WebView2 via pywebview).

Embeds the zero-dependency local loopback server inside a native desktop window:
- Ephemeral 127.0.0.1 port (no port collision)
- User data stored in %LOCALAPPDATA%/AmazonResearchWorkbench/private-data when frozen
- Single-instance data lock with native Windows dialog alerts
- External links open in the system browser
"""
import argparse
import ctypes
import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import List, Optional


def _alert(title, message, error=True):
    if os.name == "nt":
        flags = 0x10 if error else 0x40
        try:
            ctypes.windll.user32.MessageBoxW(0, str(message), str(title), flags)
            return
        except Exception:
            pass
    stream = sys.stderr if error else sys.stdout
    print("[%s] %s" % (title, message), file=stream)


def _wait_health(port, timeout=12.0):
    url = "http://127.0.0.1:%d/api/health" % port
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def _icon_path():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    ico = base / "assets" / "app.ico"
    return str(ico) if ico.is_file() else None


class _DesktopApi:
    """Minimal safe JS bridge exposed to WebView2."""

    def __init__(self, data_dir):
        self._data_dir = str(data_dir)

    def open_external(self, url):
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            webbrowser.open(url)
            return True
        return False

    def open_data_dir(self):
        if os.name == "nt" and os.path.isdir(self._data_dir):
            os.startfile(self._data_dir)
            return True
        return False


def main(argv=None):
    # type: (Optional[List[str]]) -> int
    parser = argparse.ArgumentParser(description="亚马逊选品工作台 v3.1.0 桌面版")
    parser.add_argument("--data-dir", default="", help="自定义本地数据目录")
    parser.add_argument("--port", type=int, default=0, help="监听端口（0 为自动分配空闲端口）")
    parser.add_argument("--smoke-test", action="store_true", help="验证打包资源、本地服务健康检查与优雅关闭后退出")
    parser.add_argument("--smoke-gui", action="store_true", help="启动真实 WebView2 窗口加载首页后自动退出验证")
    parser.add_argument("--smoke-log", default="", help="将烟测回执写入指定文件")
    args = parser.parse_args(argv)

    if args.data_dir:
        os.environ["WORKBENCH_DATA_DIR"] = args.data_dir

    # Delay importing app until WORKBENCH_DATA_DIR is set so paths() resolves accurately.
    import app as workbench_app

    if not args.smoke_test:
        try:
            import webview  # type: ignore
        except ImportError:
            _alert(
                "缺少桌面组件",
                "未检测到 pywebview，无法启动桌面窗口。可直接双击 start.bat 在浏览器模式运行，或安装 pywebview 后重试。",
            )
            return 1

    try:
        server, port = workbench_app.create_server(host="127.0.0.1", port=args.port)
    except Exception as exc:
        _alert("启动失败", "工作台后端未能启动：%s\n\n若工作台已在运行，请勿重复打开同一数据目录。" % exc)
        return 1

    server.serving = True
    serve_thread = threading.Thread(target=server.serve_forever, name="workbench-http", daemon=True)
    serve_thread.start()

    if not _wait_health(port):
        try:
            workbench_app.shutdown_server(server)
        except Exception:
            pass
        _alert("启动超时", "本地服务未能在预期时间内响应健康检查，请查看本地日志排查。")
        return 1

    if args.smoke_test:
        import webview  # type: ignore  # verify frozen webview bundle loads cleanly
        url = "http://127.0.0.1:%d/" % port
        with urllib.request.urlopen(url, timeout=5) as home_resp:
            body_head = home_resp.read(4096)
            home_ok = home_resp.status == 200 and b"csrf-token" in body_head
            cookie_hdr = (home_resp.headers.get("Set-Cookie") or "").split(";", 1)[0]
        cli_req = urllib.request.Request(
            "http://127.0.0.1:%d/api/ai/cli/status" % port,
            headers={"Cookie": cookie_hdr} if cookie_hdr else {},
        )
        with urllib.request.urlopen(cli_req, timeout=5) as cli_resp:
            cli_ok = cli_resp.status == 200
        status_req = urllib.request.Request(
            "http://127.0.0.1:%d/api/status?extended=1" % port,
            headers={"Cookie": cookie_hdr} if cookie_hdr else {},
        )
        with urllib.request.urlopen(status_req, timeout=5) as status_resp:
            status_ok = status_resp.status == 200
        workbench_app.shutdown_server(server)
        if not (home_ok and cli_ok and status_ok and hasattr(webview, "create_window")):
            return 2
        if args.smoke_log:
            Path(args.smoke_log).write_text(
                "DESKTOP_SMOKE_OK port=%d data=%s webview=%s\n" % (port, workbench_app.BASE, getattr(webview, "__file__", "ok")),
                encoding="utf-8",
            )
        return 0

    url = "http://127.0.0.1:%d/" % port
    api = _DesktopApi(workbench_app.BASE)

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        win = webview.create_window(
            title="亚马逊选品工作台 v3.1.0",
            url=url,
            width=1360,
            height=860,
            min_size=(960, 640),
            resizable=True,
            text_select=True,
            js_api=api,
        )
        if args.smoke_gui:
            def _on_loaded():
                try:
                    title_js = win.evaluate_js("document.title")
                    has_mode = win.evaluate_js("Boolean(document.getElementById('mode-pill'))")
                    if args.smoke_log:
                        Path(args.smoke_log).write_text(
                            "GUI_SMOKE_OK port=%d title=%s mode_pill=%s\n" % (port, title_js, has_mode),
                            encoding="utf-8",
                        )
                finally:
                    threading.Timer(0.6, win.destroy).start()
            win.events.loaded += _on_loaded
        start_kwargs = {"gui": "edgechromium"} if os.name == "nt" else {}
        icon = _icon_path()
        if icon and os.name != "nt":
            start_kwargs["icon"] = icon
        webview.start(**start_kwargs)
    finally:
        stopper = threading.Thread(target=workbench_app.shutdown_server, args=(server,), daemon=True)
        stopper.start()
        stopper.join(timeout=6.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
