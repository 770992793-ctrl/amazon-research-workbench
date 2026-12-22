"""Exercise all offline Python regressions and report which REST method/path pairs returned HTTP 200."""
import unittest,re,sys,ast
from urllib.parse import urlparse
from pathlib import Path
import collections
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/"tests")]
import offline


def main():
    offline.activate()
    import test_service as s
    supported=set()
    source=(root/"app.py").read_text(encoding="utf-8")
    for cls in ast.parse(source).body:
        if isinstance(cls,ast.ClassDef) and cls.name=="Handler":
            for fun in cls.body:
                if not isinstance(fun,ast.FunctionDef):continue
                fn={"do_GET":"GET","_dispatch":"POST","do_PUT":"PUT","do_DELETE":"DELETE"}.get(fun.name)
                if not fn:continue
                for x in ast.walk(fun):
                    if isinstance(x,ast.Constant) and isinstance(x.value,str) and x.value.startswith("/api/"):
                        supported.add((fn,x.value))
    supported.add(("POST","/api/jobs/{id}/cancel"))
    new={("GET","/api/metrics/summary"),("POST","/api/metrics/event"),
         ("GET","/api/ai/cli/models"),("GET","/api/categories/tree"),
         ("POST","/api/categories/tree/sync"),("GET","/api/app/update/check"),
         ("POST","/api/app/update/install")}
    assert new<=supported and len(supported-new)==67, sorted(supported)
    seen=collections.defaultdict(collections.Counter)
    old=s.LocalInstance.http
    def hook(self,method,path,*args,**kwargs):
        resp,raw=old(self,method,path,*args,**kwargs)
        key=method,re.sub(r'/api/jobs/[^/]+/cancel','/api/jobs/{id}/cancel',urlparse(path).path)
        if key in supported:seen[key][resp.status]+=1
        return resp,raw
    s.LocalInstance.http=hook
    r=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.discover(str(root/"tests")))
    assert r.wasSuccessful()
    covered={k for k,v in seen.items() if v[200]}
    print(f"In-memory HTTP 200 coverage: {len(covered)}/{len(supported)} known REST combinations. Missing: {supported-covered}")
    assert covered==supported
    for (method,route), counts in sorted(seen.items()):
        print(method, route, dict(counts))


if __name__ == "__main__":
    main()
