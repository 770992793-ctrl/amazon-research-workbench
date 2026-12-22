# -*- coding: utf-8 -*-
"""Build Windows desktop bundle outside the source tree using PyInstaller + pywebview.

Keeping dist/build/spec outside the repository keeps git and release_check.py spotless.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


def main(argv=None):
    root = Path(__file__).resolve().parent
    default_out = root.parent / "release-desktop"
    parser = argparse.ArgumentParser(description="Build Amazon Research Workbench Windows desktop app")
    parser.add_argument("--out-dir", default=str(default_out), help="Output directory outside repo")
    parser.add_argument("--name", default="AmazonResearchWorkbench", help="Executable base name")
    parser.add_argument("--version", default="3.1.0", help="Release version label for zip package")
    args = parser.parse_args(argv)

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

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print("DESKTOP_BUNDLE:", bundle_dir)
    print("DESKTOP_ZIP:", zip_path, "(%.2f MB)" % size_mb)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
