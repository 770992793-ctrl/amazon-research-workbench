"""Bounded offline load test. Synthetic records live only in a temporary database."""
import argparse
import json
import sys
from pathlib import Path
from time import perf_counter
from urllib.parse import quote

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import offline

if __name__ == "__main__":
    offline.activate()

from test_service import LocalInstance


def run(size):
    offline.activate()
    timings={}
    body={"site":"US","provider":"sellersprite","content":
         "ASIN,标题,品牌,售价,月销量,自然流量占比,含磁铁\n"+"".join(
           f"B{i:09d},测试商品 {i},BRAND{i%123},20.50,{i%3100},{i%100}%,否\n"
           for i in range(size))}
    with LocalInstance() as live:
        def stage(key,path,data=None):
            start=perf_counter()
            r=live.request(path,data)
            timings[key]=round(1000*(perf_counter()-start),2)
            return r
        preview=stage("preview_ms","/api/import/preview",body)
        assert preview["valid_rows"]==size
        body["fingerprint"]=preview["fingerprint"]
        batch=stage("commit_ms","/api/import/commit",body)
        endpoint="/api/import/products?id="+str(batch["batch_id"])
        page=stage("first_5000_ms",endpoint)
        assert len(page["products"])==min(size,5000)
        count=len(page["products"])
        next_offset=page.get("next_offset")
        keys={p["asin"] for p in page["products"]}
        while next_offset is not None:
            extra=stage("last_segment_ms",endpoint+"&offset="+str(next_offset))
            count+=len(extra["products"])
            keys.update(p["asin"] for p in extra["products"])
            next_offset=extra.get("next_offset")
        assert size==count==len(keys)
        result=stage("candidate_add_ms","/api/candidates/batch",{"products":page["products"]})
        assert result["added"]==min(size,5000)
        assert stage("candidate_page_ms","/api/candidates?limit=25&q="+quote("测试商品"))["matched"]==result["added"]
        print(json.dumps({"rows":size,"unique_asins":len(keys),**timings},ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--rows",type=int,default=10000)
    options=parser.parse_args()
    if not 1<=options.rows<=100000:parser.error("Use 1..100000 rows.")
    run(options.rows)
