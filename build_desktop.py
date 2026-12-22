# -*- coding: utf-8 -*-
"""Build Windows desktop bundle outside the source tree using PyInstaller + pywebview.

Keeping dist/build/spec outside the repository keeps git and release_check.py spotless.
"""
import argparse
import base64
import json
from datetime import datetime, timezone
from workbench import updater
from workbench.version import APP_VERSION
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


def release_files(archive,version,sign_key=None):
    updater.parse_semver(version)
    blob=archive.read_bytes()
    digest=updater.digest(blob)
    out=archive.parent
    (out/"SHA256SUMS.txt").write_text(f"{digest}  {archive.name}\n",encoding="ascii")
    dest=out/updater.MANIFEST
    dest.unlink(missing_ok=True)
    if sign_key is None:
        return
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    path=Path(sign_key).resolve(strict=True)
    if Path(__file__).resolve().parent in path.parents:
        raise ValueError("签名材料必须存放在仓库外")
    updater.unpack(blob)
    private=load_pem_private_key(path.read_bytes(),password=None)
    if not isinstance(private,Ed25519PrivateKey):
        raise ValueError("需要 Ed25519")
    data=dict(version=version,min_supported_version="3.1.0",asset_name=archive.name,
              sha256=digest,size=len(blob),published_at=datetime.now(timezone.utc).isoformat())
    data["signature"]=base64.b64encode(private.sign(updater.canonical(data))).decode()
    updater.verified_manifest(data,version,data["min_supported_version"])
    dest.write_text(json.dumps(data,indent=2),encoding="utf-8")


def main(argv=None):
    root = Path(__file__).resolve().parent
    default_out = root.parent / "release-desktop"
    parser = argparse.ArgumentParser(description="Build Amazon Research Workbench Windows desktop app")
    parser.add_argument("--out-dir", default=str(default_out), help="Output directory outside repo")
    parser.add_argument("--name", default="AmazonResearchWorkbench", help="Executable base name")
    parser.add_argument("--version", default=APP_VERSION, help="Release version label for zip package")
    parser.add_argument("--sign-key",type=Path)
    args = parser.parse_args(argv)
    if args.version!=APP_VERSION or (args.sign_key and args.name!=updater.NAME):
        raise SystemExit("版本或签名包名称与客户端不一致")

    out_dir = Path(args.out_dir).resolve()
    if root in out_dir.parents or out_dir == root:
        raise SystemExit("ERROR: --out-dir must be outside the repository directory.")

    dist_dir = out_dir / "dist"
    work_dir = out_dir / "build"
    spec_dir = out_dir / "spec"
    out_dir.mkdir(parents=True, exist_ok=True)

    sep = ";" if os.name == "nt" else ":"
    icon = root / "assets" / "app.ico"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        args.name,
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(spec_dir),
        "--add-data",
        "%s%sstatic" % (root / "static", sep),
        "--add-data",
        "%s%sexamples" % (root / "examples", sep),
        "--add-data",
        "%s%sworkbench" % (root / "workbench" / "sorftime_core_schemas.json", sep),
        "--add-data",
        "%s%sworkbench" % (root / "workbench" / "amazon_categories.json", sep),
        "--add-data",
        "%s%sassets" % (root / "assets", sep),
        "--collect-submodules",
        "workbench",
        "--hidden-import",
        "webview.platforms.edgechromium",
        "--hidden-import",
        "webview.platforms.winforms",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "numpy",
        "--exclude-module",
        "pandas",
        "--exclude-module",
        "PIL",
    ]
    if icon.is_file():
        cmd += ["--icon", str(icon)]
    cmd.append(str(root / "desktop.py"))

    print("Running PyInstaller:", " ".join(cmd[:12]), "...")
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    subprocess.run(cmd, check=True, cwd=str(root), env=env)

    bundle_dir = dist_dir / args.name
    if not bundle_dir.is_dir():
        raise SystemExit("ERROR: bundle directory not found: %s" % bundle_dir)

    # Copy README.txt alongside executable for end users
    for doc_name in ("README.txt", "README.md", "LICENSE"):
        src = root / doc_name
        if src.is_file():
            shutil.copy2(src, bundle_dir / doc_name)

    zip_path = out_dir / ("Amazon-Research-Workbench-v%s-Windows-x64.zip" % args.version)
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(args.name) / file_path.relative_to(bundle_dir)
                zf.write(file_path, str(arcname))

    release_files(zip_path,args.version,args.sign_key)
    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print("DESKTOP_BUNDLE:", bundle_dir)
    print("DESKTOP_ZIP:", zip_path, "(%.2f MB)" % size_mb)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
