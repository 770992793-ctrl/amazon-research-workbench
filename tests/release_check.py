"""Offline release gate. Run on a clean export. Do not print suspect values."""
import ast
import re
import sys
import offline

FORBIDDEN_DIRS = {"private-data",".user_data","__pycache__","build","dist",".venv"}
FORBIDDEN_NAMES = {"tokens.json","sorftime_tokens.json",".workbench.lock","config.local.json"}
SENSITIVE = re.compile(
    rb"(?i)(?:[?&]key=|\bkey=(?![\w]+\.[a-z_]+)|[\x22\x27]key[\x22\x27]\s*:\s*[\x22\x27]"
    rb"|\bbearer\s+|\bmcp_|\bsk-|\bgh[pousr]_|\bgithub_pat_|\bAIza)"
    rb"[a-z0-9_./+=-]{16,}(?![a-z0-9_./+=(-])"
    rb"|\bkey\s*=\s*[\x22\x27][a-z0-9_.+=-]{24,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


LOCAL_PATH=re.compile(r"(?i)(?:[a-z]:[/\\]+(?:users|桌面|desktop|python\d+)(?:[/\\]+|$)|/(?:home|Users)/[^/\s]+/)")


def audit(root):
    failures=[]
    count=0
    def walk(directory):
        nonlocal count
        for path in directory.iterdir():
            name=path.name.lower()
            rel=path.relative_to(root)
            if name==".git":
                continue
            if (path.is_symlink() or getattr(path,"is_junction",lambda:False)()
                or name in FORBIDDEN_DIRS | FORBIDDEN_NAMES or name.startswith(".env")
                or re.search(r"\.(?:db|sqlite\d*|log|pyc|pem|key|spec|tmp|bak)(?:$|[.-])",name)):
                failures.append(str(rel))
            elif path.is_dir():
                walk(path)
            else:
                count+=1
                contents=path.read_bytes()
                if path.suffix==".py":
                    ast.parse(contents.decode("utf-8-sig"),filename=str(rel),feature_version=(3,9))
                for line,raw in enumerate(contents.splitlines(),1):
                    if SENSITIVE.search(raw) or LOCAL_PATH.search(raw.decode("utf-8",errors="ignore")):
                        failures.append(f"{rel} (line {line})")
    walk(root)
    return count,failures


if __name__=="__main__":
    offline.activate()
    total,bad=audit(offline.ROOT)
    print(f"Release scan: {total} files, {len(bad)} violations")
    for location in bad:
        print(location)
    sys.exit(bool(bad))
