"""Independently verify the frozen snapshot from a read-only v3.0 distribution."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import offline


def verify(source):
    offline.activate()
    root=offline.ROOT
    manifest=json.loads((root/"tests/baseline.json").read_text(encoding="utf-8-sig"))
    assert len(manifest)==40
    with tempfile.TemporaryDirectory(prefix="v30-replay-") as temp:
        stage=Path(temp)
        # Never import from or execute inside the source directory.
        for entry in manifest:
            relative=Path(entry["path"].replace("\\","/"))
            if (relative.is_absolute() or relative.drive or ".." in relative.parts
                    or {"private-data",".user_data"} & set(relative.parts)):
                raise ValueError("Invalid public manifest path")
            file=(source/relative).resolve()
            file.relative_to(source)
            content=file.read_bytes()
            assert hashlib.sha256(content).hexdigest().upper()==entry["sha"],relative
            target=stage/relative
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(content)
        sys.path.insert(0,str(stage))
        import app
        import golden
        assert Path(app.__file__).resolve()==stage/"app.py" and app.storage.SCHEMA_VERSION==3
        golden.ROOT=stage
        recorded=golden.collect()
        frozen=json.loads(golden.SNAPSHOT.read_text(encoding="utf-8"))
        assert len(frozen)==59 and frozen.keys()==recorded.keys()
        for key in frozen:
            assert json.dumps(recorded[key],sort_keys=True)==json.dumps(frozen[key],sort_keys=True),key
        print("v3.0 replay: 40 hashes verified, 59 routes,",sum(map(len,recorded.values())),
              "responses identical to frozen snapshot")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--baseline",type=Path,required=True)
    verify(parser.parse_args().baseline.resolve())
