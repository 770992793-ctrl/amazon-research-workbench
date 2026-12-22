"""Offline self-check. Never modifies an installed database or opens token records."""
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


def main():
    print("Python",sys.version.split()[0]," | SQLite",sqlite3.sqlite_version)
    if sys.version_info < (3,9):
        print("请使用 Python 3.9 或更高版本。")
        return 1
    root = Path(__file__).resolve().parent
    if (root/"tests/offline.py").exists():
        sys.path.insert(0,str(root/"tests"))
        import offline
        offline.activate()
    modules = "version ed25519_verify updater categories sorftime ai_cli backup catalog compliance domain http_guard import_hub ledger market security skill_library storage validation voc"
    names = ["app.py","start.bat","workbench/amazon_categories.json","workbench/sorftime_core_schemas.json"] + ["workbench/"+m+".py" for m in modules.split()]
    names += ["static/"+n for n in "index.html views.js app.js widgets.js barriers.js discovery.js style.css".split()]
    bad = [n for n in names if not (root/n).is_file() or not (root/n).stat().st_size]
    if bad:
        print("文件缺失或为空：",", ".join(bad))
        return 1
    try:
        import app
        with tempfile.TemporaryDirectory(prefix="workbench-doctor-") as temp:
            base = Path(temp)
            with patch.multiple(app,BASE=base,DB_PATH=base/"test.sqlite3",
                                USER_DATA=base/".user_data",CONFIG_PATH=base/"test.json"):
                app.init_db()
                with closing(app.db()) as conn:
                    count = conn.execute("SELECT count(*) FROM skills").fetchone()[0]
                    if count < 1 or conn.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                        raise RuntimeError("数据库初始化校验失败")
                print("程序文件和临时数据库正常。内置技能：",count)
        # immutable=1 prevents SQLite from creating -shm files; do not ignore a live WAL.
        if app.DB_PATH.is_file():
            if any(Path(str(app.DB_PATH)+s).exists() for s in ("-wal","-journal")):
                print("数据库可能正在使用；跳过现有库检查。请退出程序后再检查。")
            else:
                uri = app.DB_PATH.resolve().as_uri()+"?mode=ro&immutable=1"
                with closing(sqlite3.connect(uri,uri=True)) as conn:
                    if conn.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                        raise RuntimeError("现有数据库校验失败")
                    if conn.execute("PRAGMA user_version").fetchone()[0]>app.storage.SCHEMA_VERSION:
                        raise RuntimeError("现有数据库比程序版本新，请不要降级")
                print("现有数据库只读检查正常。")
        print("检查通过。未读取 Token，未联网，未改动业务数据库。")
        return 0
    except Exception as exc:
        print("检查未通过：",type(exc).__name__,str(exc))
        return 1


if __name__=="__main__":
    raise SystemExit(main())
