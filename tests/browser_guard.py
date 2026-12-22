"""E2E process boundary. Only the test driver and an isolated Python app may start."""
import os
from pathlib import Path
import runpy
import shutil
import sys
import subprocess

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def install(driver=None):
    allowed=[]
    if driver is not None:
        node=driver/("node.exe" if os.name=="nt" else "node")
        allowed=[
            [str(node),str(driver/"package"/"cli.js"),"run-driver"],
            [sys.executable,"-B","browser_guard.py","doctor.py"],
            [sys.executable,"-B","browser_guard.py","app.py","--no-browser","--port","0"],
        ]

    def audit(event, args):
        if event in ("socket.connect", "socket.bind", "socket.sendto"):
            if args[-1][0] in LOOPBACK:
                return
        elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
            if args[0] in LOOPBACK:
                return
        elif event == "subprocess.Popen":
            executable, argv = args[:2]
            # Windows reports a CreateProcess command line instead of an argv list.
            for cmd in allowed:
                if executable is not None and os.fsdecode(executable)!=cmd[0]:
                    continue
                if argv==cmd or (isinstance(argv,str) and argv==subprocess.list2cmdline(cmd)):
                    return
        elif event not in ("os.system", "os.startfile", "os.exec", "os.fork", "os.posix_spawn", "urllib.Request"):
            return
        print("Forbidden browser test I/O:", event, file=sys.stderr, flush=True)
        os._exit(3)

    sys.addaudithook(audit)


if __name__ == "__main__":
    install()
    shutil.which = lambda *args, **kwargs: None
    sys.argv = sys.argv[1:]
    assert sys.argv[0] in ("app.py", "doctor.py")
    runpy.run_path(sys.argv[0], run_name="__main__")
