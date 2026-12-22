"""Optional end-to-end verification. Requires Playwright and Chromium, not app dependencies.

Run: python -B tests/cloud_browser.py [--screenshots <fresh-dir>]
Starts the shipping CLI on loopback in a fresh installation and a second,
credential-free instance backed by FakeProvider. Never opens private-data.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import threading
import browser_guard
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from test_service import FakeProvider,A,B,app,offline
import playwright
from playwright.sync_api import sync_playwright,expect

PAGES = ("search","candidates","asin","trend","keywords","voc","research","sourcing",
         "compliance","import","skills","history","settings")
DEMO = "B0DEMO0001"
routes = set()
count = 0
screens = None


def passed(title):
    global count
    count += 1
    print(f"PASS {count:02}: {title}",flush=True)


@contextmanager
def deployed():
    # Copy an explicit allow-list, not an existing installation's credentials, logs, exports, etc.
    with tempfile.TemporaryDirectory(prefix="Amazon 云端验证 # ") as d:
        root=Path(d)/"工作台 临时部署"
        root.mkdir()
        for item in ("app.py","doctor.py","start.bat"):
            shutil.copyfile(ROOT/item,root/item)
        for sub in ("workbench","static"):
            (root/sub).mkdir()
            for entry in (ROOT/sub).iterdir():
                if entry.is_file() and entry.suffix in {".py",".js",".css",".html"}:
                    shutil.copyfile(entry,root/sub/entry.name)
        shutil.copyfile(ROOT/"workbench"/"amazon_categories.json",root/"workbench"/"amazon_categories.json")
        shutil.copyfile(ROOT/"workbench"/"sorftime_core_schemas.json",root/"workbench"/"sorftime_core_schemas.json")
        shutil.copyfile(ROOT/"tests"/"browser_guard.py",root/"browser_guard.py")
        port_args=["--no-browser","--port","0"]
        cmd=[sys.executable,"-B","browser_guard.py","app.py",*port_args]
        env={**os.environ,"PYTHONUTF8":"1","WORKBENCH_DATA_DIR":str(root/"private-data")}
        subprocess.run([sys.executable,"-B","browser_guard.py","doctor.py"],cwd=root,check=True,env=env,timeout=20)
        process=subprocess.Popen(cmd,cwd=root,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                        encoding="utf-8",env=env)
        try:
            line=process.stdout.readline()
            match=re.search(r"http://127\.0\.0\.1:\d+",line)
            if not match:
                raise RuntimeError(line+process.stdout.read(256))
            url=match[0]
            assert app.running_at(int(url.rsplit(":",1)[1]))
            # Binding a second port cannot run a duplicate migration on the same database.
            result=subprocess.run(cmd,cwd=root,env=env,capture_output=True,timeout=12)
            assert result.returncode==1 and "已在使用" in result.stdout.decode()
            passed("ship CLI / real loopback server / single-writer lock")
            yield url,root
        finally:
            if process.poll() is None:
                try:
                    if os.name=="nt":
                        process.terminate()
                    else:
                        process.send_signal(signal.SIGINT)
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)
            process.stdout.close()


@contextmanager
def session(browser,url,w=1440,h=920):
    context=browser.new_context(viewport={"width":w,"height":h},locale="zh-CN",accept_downloads=True,service_workers="block")
    failed,errors,external=[],[],[]
    try:
        def route_handler(r):
            if r.request.url.startswith(url+"/"):
                return r.continue_()
            external.append(urlsplit(r.request.url).hostname)
            return r.abort()
        context.route("**/*",route_handler)
        page=context.new_page()
        page.set_default_timeout(4700)
        page.on("pageerror",lambda exc:errors.append(str(exc)))
        def response(r):
            path = urlsplit(r.url).path
            if path.startswith("/api/"):
                routes.add((r.request.method,path))
                if r.status>=400:
                    failed.append((r.status,path))
        page.on("response",response)
        try:
            page.goto(url+"/",wait_until="domcontentloaded")
            expect(page.locator("#search-results .row-check")).to_have_count(12)
            yield page
            assert not errors,errors
            assert not failed,failed
            assert not external,external
        except Exception:
            print("Browser diagnostics:",errors,failed,external,flush=True)
            print("Page:",page.url.split("#")[-1][-60:],"Toast:",page.locator("#toast").text_content(timeout=500),
                  "body-end:",page.locator("body").inner_text(timeout=500)[-500:],flush=True)
            capture(page,"failure")
            raise
    finally:
        context.close()


def capture(p,name):
    if screens:
        p.screenshot(path=str(screens/(name+".png")),animations="disabled")


def nav(p,name):
    if not p.locator(f'.nav[data-page="{name}"]').is_visible() or p.viewport_size["width"]<800:
        p.locator("#nav-toggle").click()
    p.locator(f'.nav[data-page="{name}"]').click()
    expect(p.locator("#page-"+name)).to_be_visible()


def wait_text(p,selector,text):
    expect(p.locator(selector)).to_contain_text(text)


def fill(p,d):
    for name,value in d.items():
        p.locator("#"+name).fill(str(value))


def first(p,s):
    p.locator(s).first.click()


def wait_api(p,action,path,method="POST"):
    with p.expect_response(lambda r:urlsplit(r.url).path=="/api/"+path and r.request.method==method) as reply:
        action()
    assert reply.value.ok,(reply.value.status,path)
    return reply.value.json()


def submit(p,button,path):
    return wait_api(p,lambda:p.click(button),path)


def download(p,selector):
    with p.expect_download() as down:
        p.click(selector)
    d=down.value
    assert not d.failure()
    return Path(d.path()).read_bytes()


def success(p,button,path):
    p.click(button)
    return submit(p,"#modal-ok",path)


def desktop(p,root):
    wait_text(p,"#mode-pill","演示")
    capture(p,"01-overview")
    nav(p,"search")
    p.click('[data-view="plot"]')
    expect(p.locator(".bubble")).to_have_count(12)
    p.click("#hide-example")
    p.click("#show-example")
    expect(p.locator(".row-check")).to_have_count(12)
    p.click('[data-sort="price"]')
    first(p,".row-check")
    p.click("#compare-selection")
    wait_text(p,"#compare-box","采购上限")
    p.click("#compare-calc")
    for k,v in {"target":30,"referral":15,"logistics":1,"ads":2,"returns":0,"price0":20,"fba0":3}.items():
        p.fill(f'#cap-form [name="{k}"]',str(v))
    wait_text(p,".cap-value","5.00")
    assert "USD" in download(p,"#cap-form button[type=submit]").decode("utf-8-sig")
    p.click("#dialog-close")
    p.click("#compare-clear")
    p.click("#btn-compare-toggle")
    p.click("#clear-selection")
    passed("table / scatter / sample collapse / comparison / decimal cost cap / CSV")
    p.click("#barrier-usual")
    wait_text(p,"#barrier-stats","排除 6")
    assert p.locator(".row-check").count()<12
    p.click("#barrier-report")
    expect(p.locator("#work-dialog")).to_be_visible()
    first(p,"[data-barrier-keep]")
    wait_text(p,"#barrier-records","本批保留")
    assert "本批保留" in download(p,"#barrier-export").decode("utf-8-sig")
    p.click("#dialog-close")
    p.click("#barrier-clear")
    expect(p.locator(".row-check")).to_have_count(12)
    p.click("#local-range")
    fill(p,{"low-price":30})
    p.click("#local-form button[type=submit]")
    expect(p.locator(".row-check")).to_have_count(2)
    p.click("#clear-rules")
    p.click("#help")
    wait_text(p,"#dialog-body","热销分")
    p.keyboard.press("Escape")
    p.keyboard.press("/")
    expect(p.locator("#f-kw")).to_be_focused()
    p.keyboard.press("Escape")
    p.keyboard.press("j")
    p.keyboard.press("c")
    wait_text(p,"#compare-count","1")
    p.keyboard.press("c")
    wait_text(p,"#compare-count","0")
    passed("barrier override export / range filter / help / keyboard focus and comparison")
    fill(p,{"in-results":"palette"})
    expect(p.locator(".row-check")).to_have_count(1)
    p.click("[data-more]")
    p.click("[data-quick-profit]")
    for k,v in {"price":20,"commission_pct":15,"purchase":5,"freight":1,"fba":3,"ads":2,"returns":1,"cvr_pct":10}.items():
        p.fill(f'#quick-profit [name="{k}"]',str(v))
    submit(p,"#quick-profit button[type=submit]","profit")
    wait_text(p,"#quick-output","$5.00")
    p.click("#dialog-close")
    assert DEMO in download(p,"#export-results").decode("utf-8-sig")
    submit(p,"[data-add]","candidates")
    wait_text(p,"#cand-count","1")
    passed("exclusion evidence / local search / quick profit / export / candidate add")
    fill(p,{"in-results":""})
    expect(p.locator(".row-check")).to_have_count(12)
    p.select_option("#f-site","UK")
    wait_text(p,"#price-label","GBP")
    p.click("#reset-filters")
    d=submit(p,"#btn-search","search")
    assert d["products"]
    expect(p.locator("#search-results .row-check").first).to_be_visible()
    if p.locator(f'[data-analyze="{DEMO}"]').count()==0:
        d=submit(p,"#btn-search","search")
    first(p,'[data-analyze]')
    expect(p.locator("#asin-tabs")).to_be_visible()
    asin=p.input_value("#a-asin")
    wait_text(p,"#asin-header",asin)
    capture(p,"02-analysis")
    report=download(p,"#btn-report-export").decode("utf-8")
    assert asin in report and "<script" not in report and "风险与缺口" in report
    for tab in ("report","evidence","ask"):
        p.click(f'[data-tab="{tab}"]')
        expect(p.locator("#tab-"+tab)).to_be_visible()
    fill(p,{"ask-q":"近 30 天销量如何"})
    submit(p,"#btn-ask","research")
    wait_text(p,"#ask-result","简报")
    p.click('[data-tab="profit"]')
    fill(p,{"p-price":20,"p-commission":15,"p-purchase":5,"p-packaging":0,"p-freight":1,
            "p-fba":3,"p-ads":2,"p-returns":1,"p-cvr":10})
    submit(p,"#btn-profit","profit")
    wait_text(p,"#profit-result","$5.00")
    p.click('[data-mode="reverse"]')
    fill(p,{"p-target-margin":30})
    submit(p,"#btn-profit","profit")
    wait_text(p,"#profit-result","$4.00")
    p.click('[data-tab="checklist"]')
    submit(p,"#btn-checklist-gen","checklist")
    expect(p.locator("[data-check]").first).to_be_visible()
    wait_api(p,lambda:p.locator('[data-cf="status"]').first.select_option("已完成"),"checklist","PUT")
    p.click('[data-tab="reviews"]')
    p.click("#open-voc")
    assert p.input_value("#voc-asins")==asin
    passed("market currency / demo query / six ASIN tabs / answer / profit in both directions / checklist")
    fill(p,{"voc-content":"2 stars\nbroke on the first day\n\n5 stars\nvery good"})
    voc=submit(p,"#btn-voc-analyze","voc/analyze")
    assert voc["low_star_count"]==1
    assert submit(p,"#btn-voc-analyze","voc/analyze")["existing"]==2
    stored=wait_api(p,lambda:p.click("#btn-voc-load"),"voc","GET")
    assert stored["total_reviews"]==2
    fill(p,{"voc-asins":""})
    p.set_input_files("#voc-file",str(ROOT/"examples"/"reviews.csv"))
    by_file=submit(p,"#btn-voc-analyze","voc/analyze")
    assert (by_file["low_star_count"],by_file["inserted"])==(2,3)
    nav(p,"research")
    fill(p,{"r-asin":asin,"r-q":"销量"})
    submit(p,"#btn-research","research")
    wait_text(p,"#research-result","简报")
    nav(p,"trend")
    fill(p,{"t-cat-q":"Storage"})
    submit(p,"#btn-trend-cat-search","category-search")
    first(p,"#trend-cat-options [data-cat]")
    submit(p,"#btn-trend","category-trend")
    wait_text(p,"#trend-result","样本")
    passed("VOC / repeat protection / stored review / research / category lookup and trend")
    nav(p,"sourcing")
    fill(p,{"src-asin":asin,"src-supplier":"云端测试供应商","src-price":"12.5","src-moq":"100"})
    submit(p,"#btn-src-add","sourcing")
    first(p,"[data-src-edit]")
    fill(p,{"src-note":"已核对"})
    wait_api(p,lambda:p.click("#btn-src-add"),"sourcing","PUT")
    wait_text(p,"#sourcing-list","已核对")
    assert "已核对" in download(p,'a[href="/api/sourcing/export.csv"]').decode("utf-8-sig")
    first(p,"[data-src-del]")
    wait_api(p,lambda:p.click("#modal-ok"),"sourcing","DELETE")
    nav(p,"candidates")
    first(p,"[data-watch]")
    wait_text(p,"#candidate-list","监控中")
    submit(p,"#btn-cand-monitor","candidates/monitor")
    first(p,"[data-snapshots]")
    wait_text(p,"#snapshot-box",DEMO)
    assert DEMO in download(p,"#btn-cand-export").decode("utf-8-sig")
    fill(p,{"imp-asins":A+" "+A+" BAD"})
    submit(p,"#btn-cand-import","candidates/import")
    wait_text(p,"#candidate-list",A)
    p.click(f'[data-gate="{A}"]')
    expect(p.locator("#comp-asin")).to_have_value(A)
    passed("sourcing CRUD and export / candidate monitoring / snapshot / batch import")
    p.select_option("#comp-category","toy")
    p.check('[data-attr="has_magnet"]')
    fill(p,{"comp-copy":"Collectible duck","comp-query":"duck"})
    gate=submit(p,"#btn-compliance-check","compliance/check")
    assert not gate["gate"]["can_approve"]
    rows=p.locator(".verify-row")
    expect(rows).to_have_count(4+len(gate["certifications"]))
    for i in range(rows.count()):
        rows.nth(i).locator("select").select_option("no_conflict" if i<4 else "done")
        rows.nth(i).locator("input").fill("synthetic evidence "+str(i))
    final=submit(p,"#save-gate","compliance/check")
    assert final["gate"]["can_approve"],final["gate"]
    wait_text(p,"#compliance-result","资料已核验")
    capture(p,"03-manual-verification")
    nav(p,"candidates")
    row=p.locator("[data-cand]").filter(has_text=A)
    wait_api(p,lambda:row.locator('[data-field="status"]').select_option("已立项"),"candidates","PUT")
    passed("compliance preview / explicit evidence save / candidate stage transition")
    nav(p,"import")
    p.set_input_files("#imp2-file",str(ROOT/"examples"/"workbook.xlsx"))
    preview=submit(p,"#btn-import-preview","import/preview")
    assert preview["valid_rows"]==0
    expect(p.locator("#btn-import-commit")).to_be_disabled()
    p.select_option("#imp-sheet","商品")
    preview=submit(p,"#btn-import-preview","import/preview")
    assert preview["valid_rows"]>=2
    capture(p,"04-import")
    batch=success(p,"#btn-import-commit","import/commit")
    first(p,"[data-batch]")
    wait_text(p,"#search-mode-tag",str(batch["batch_id"]))
    exported=download(p,"#export-results").decode("utf-8-sig")
    assert "B0DEMO0013" in exported and '"1"' in exported
    nav(p,"import")
    p.select_option("#imp2-source","aba")
    fill(p,{"imp2-content":"Search Term,#1 ASIN,Search Volume,CPC,CVR,Product Count\nbox,"+A+",1000,1,10%,20"})
    submit(p,"#btn-import-preview","import/preview")
    success(p,"#btn-import-commit","import/commit")
    first(p,"[data-keywords-batch]")
    wait_text(p,"#keywords-result","box")
    wait_text(p,"#keywords-result","$10.00")
    passed("XLSX cover sheet and selection / preview / batch / percentage export / ABA / CPA")
    nav(p,"skills")
    expect(p.locator("[data-skill]")).to_have_count(18)
    first(p,"[data-pin]")
    p.click("#sk-new")
    p.select_option("#sk-kind","规则")
    fill(p,{"sk-name":"自定义检查","sk-content":"云端验证用例"})
    submit(p,"#btn-sk-add","skills")
    wait_text(p,"#skills-list","自定义检查")
    first(p,'[data-skill-type="利润规则"]')
    first(p,"[data-skill-apply]")
    for key,v in {"price":20,"fee":15,"cost":10,"ads":2,"cvr":10,"goal":25}.items():
        p.fill(f'#sk-calc [name="{key}"]',str(v))
    wait_text(p,"#sk-output","$5.00")
    wait_text(p,"#sk-output","$0.20")
    p.click("#dialog-close")
    first(p,'[data-skill-type="盲选预设"]')
    first(p,'[data-skill-apply]')
    expect(p.locator("#page-search")).to_be_visible()
    nav(p,"history")
    p.select_option("#hist-kind","search")
    wait_text(p,"#history-page-list","盲选")
    first(p,"[data-hist-restore]")
    expect(p.locator("#page-search")).to_be_visible()
    passed("built-in and custom skills / favorite / preset / history filter and replay")
    nav(p,"settings")
    data=download(p,'#page-settings a[href="/api/backup"]')
    save_as=root/"temporary.json"
    save_as.write_bytes(data)
    assert A.encode() in data
    assert len(download(p,'a[href="/api/settings-export"]'))>100
    p.click("#restore-panel summary")
    p.set_input_files("#backup-file",str(save_as))
    submit(p,"#backup-preview","backup/import")
    wait_text(p,"#backup-summary","候选")
    p.click("#backup-commit")
    with p.expect_navigation(wait_until="domcontentloaded"):
        p.click("#modal-ok")
    wait_text(p,"#settings-msg","已恢复")
    nav(p,"candidates")
    wait_text(p,"#candidate-list",A)
    expect(p.locator("[data-cand]").filter(has_text=A).locator('[data-field="status"]')).to_have_value("已立项")
    passed("settings / skills export / backup download / validated two-phase restore / reload")
    nav(p,"search")
    fill(p,{"f-kw":"travel"})
    p.click("#save-preset")
    fill(p,{"preset-name":"云端筛选预设"})
    submit(p,"#preset-form button[type=submit]","skills")
    wait_text(p,"#preset-select","云端筛选预设")
    nav(p,"import")
    p.click("#btn-import-batches")
    wait_text(p,"#import-result","aba")
    nav(p,"settings")
    fill(p,{"s-token":"demo-credential-not-used","s-label":"演示账号"})
    submit(p,"#btn-add-token","settings")
    wait_text(p,"#token-list","演示账号")
    assert "demo-credential-not-used" not in p.locator("#token-list").inner_text()
    first(p,"[data-del-token]")
    submit(p,"#modal-ok","settings")
    wait_text(p,"#mode-pill","演示模式")
    passed("preset save / import history / isolated fake credential add, masking and removal")


def mobile(p):
    for width in (390,320):
        p.set_viewport_size({"width":width,"height":844})
        for name in PAGES:
            nav(p,name)
            if name=="search":
                expect(p.locator(".row-check").first).to_be_visible()
            if name=="skills":
                expect(p.locator("[data-skill]").first).to_be_visible()
            if width==390 and name=="search":
                capture(p,"05-mobile")
            result=p.evaluate("()=>[document.documentElement.scrollWidth,innerWidth]")
            assert result[0]<=result[1]+1,(name,result)
        passed(f"mobile {width}px / all 13 pages / document width")


def paid(p,fake):
    wait_text(p,"#mode-pill","真实模式")
    p.click("#btn-search")
    wait_text(p,"#modal-title","确认付费")
    assert not fake.calls
    p.keyboard.press("Escape")
    expect(p.locator("#modal-ok")).to_have_count(0)
    assert not fake.calls
    p.click("#btn-search")
    wait_text(p,".bill","预计用量")
    capture(p,"06-cost")
    data=submit(p,"#modal-ok","search")
    assert fake.calls and data["job_status"]=="done",data
    wait_text(p,"#search-results",A)
    calls=len(fake.calls)
    assert submit(p,"#btn-search","search")["cached"]
    assert len(fake.calls)==calls
    p.click(f'[data-analyze="{A}"]')
    wait_text(p,".bill","预计用量")
    r=submit(p,"#modal-ok","asin")
    assert r["actual_cost"]==11,r["actual_cost"]
    wait_text(p,"#asin-header",A)
    p.click("#btn-jobs")
    wait_text(p,"#job-list","11")
    p.click("#btn-jobs-close")
    nav(p,"settings")
    submit(p,"#btn-quota","quota")
    wait_text(p,"#quota-result","250")
    p.click("#btn-tools")
    wait_text(p,"#tools-list","3 项")
    passed("simulated paid provider / cancel / confirmation / cached replay / analysis bill / jobs")


@contextmanager
def paid_server(fake):
    with tempfile.TemporaryDirectory(prefix="fake-provider-") as folder:
        base=Path(folder)
        with patch.multiple(app,BASE=base,DB_PATH=base/"test.sqlite3",USER_DATA=base/".user_data",
                            CONFIG_PATH=base/"config.local.json",get_pool=lambda:fake,
                            load_tokens=fake.entries,get_sorftime=lambda:None), \
             patch.object(app.ai_cli,"locate",return_value=None), \
             patch.object(app.MCPClient,"_post",side_effect=AssertionError("MCP forbidden")), \
             patch.object(app.sorftime.Client,"call_tool",side_effect=AssertionError("MCP forbidden")):
            server,port=app.create_server()
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{port}"
            finally:
                app.shutdown_server(server)
                thread.join(timeout=5)
                assert not thread.is_alive()


def main():
    global screens
    parser=argparse.ArgumentParser()
    parser.add_argument("--screenshots",type=Path)
    parser.add_argument("--only",choices=["desktop","mobile","paid"])
    args=parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(exist_ok=True,parents=True)
        screens=args.screenshots
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True,
                                args=["--disable-background-networking","--disable-sync","--disable-extensions",
                                      "--no-proxy-server","--disable-component-update",
                                      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        print("Chromium",browser.version,flush=True)
        try:
            if args.only!="paid":
                with deployed() as (url,root):
                    if args.only!="mobile":
                        with session(browser,url) as p:
                            desktop(p,root)
                    if args.only!="desktop":
                        with session(browser,url,390,844) as p:
                            mobile(p)
            if args.only in (None,"paid"):
                fake=FakeProvider()
                with paid_server(fake) as url, session(browser,url) as p:
                    paid(p,fake)
        finally:
            browser.close()
    if args.only is None:
        assert count==15,count
    print("Verified groups:",count," | Browser API routes:",len(routes))
    print(", ".join(m+" "+p for m,p in sorted(routes)))


if __name__=="__main__":
    assert not offline.active, "Run browser E2E in a separate process"
    browser_guard.install(driver=Path(playwright.__file__).resolve().parent/"driver")
    with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="e2e-") as temp:
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "SYSTEMROOT","SYSTEMDRIVE","WINDIR","COMSPEC","PATH","PATHEXT","USERPROFILE","HOME",
            "APPDATA","LOCALAPPDATA","PROGRAMDATA","PROGRAMFILES","PROGRAMFILES(X86)","LANG",
            "PLAYWRIGHT_BROWSERS_PATH"}}
        env.update(TEMP=temp,TMP=temp,TMPDIR=temp,PYTHONNOUSERSITE="1",PYTHONIOENCODING="utf-8")
        with patch.dict(os.environ,env,clear=True),patch.object(tempfile,"tempdir",temp):
            main()
