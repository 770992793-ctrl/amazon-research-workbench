"""Browser acceptance on one loopback origin. Synthetic providers, processes and releases."""
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
from urllib.parse import urlsplit

import browser_guard
from test_ui_v31 import ROOT, app, A, MockSorftime, sync_playwright, expect, playwright
from fixtures_local import SF_SEARCH, SF_REVIEW, SF_DETAIL, SF_TREE, B

SHOTS=ROOT/"docs"/"screenshots-v32"
REPORT="""## 需求与竞争
结论：**先核验毛利**，暂缓备货。
1. 看 `收纳架` 月销量
2. 核对退货成本
> 买家提及安装不便
| 指标 | 本月 |
| --- | --- |
| 月销量 | 860 |
- 风险
  - 售后"""
ATTACK='\u202e\u2066\u200b<img src="https://invalid.invalid/a" onerror="window.unsafe=1">[链接](https://invalid.invalid/) ![图](x)<script>window.unsafe=2</script>'


class Synthetic(MockSorftime):
    def call_tool(self,name,arguments,estimated_cost=0):
        values={
            "category_tree":SF_TREE,
            "product_search":{"data":[dict(SF_SEARCH,title="模块收纳架 · 窄版",main_image=""),
                                      dict(SF_SEARCH,asin=B,parent_asin=B,price=36,monthly_sales_volume=1200,
                                           title="模块收纳架 · 加宽版",main_image="")]},
            "product_detail":dict(SF_DETAIL,title="模块收纳架 · 窄版",brand="示例家居",list_price=24.5,
                                  monthly_sales_volume=860,monthly_sales_amount=17200,yearly_sales_volume=9200,
                                  fba_fee=4.2,seller_count=2,variation_count=2,has_brand_store=True,online_date="20240501",
                                  category=["办公用品","office-products"],sub_category=[["桌面收纳","fixture",5,"20260630"]]),
            "product_variations":[dict(asin=A,variant_attribute="窄版 · 白色",sales_volume=860,period="2026-06"),
                                  dict(asin=B,variant_attribute="加宽版 · 黑色",sales_volume=-1,period="2026-06")],
            "product_trend":{"sales":["202601",340,"202602",422,"202603",391,"202604",670,"202605",595,"202606",860]},
            "product_content":dict(title="可调节收纳架",property='{"材质":"铝合金"}',product_info='[["层数",3]]',
                                   bullet_points=["可调节层高","适用于窄柜","免工具安装","便于清洗","附防滑垫"]),
            "product_traffic_terms":[dict(keyword="desk tray",monthly_search_volume=0,ad_rank=-1),
                dict(keyword="organizer",keyword_type="核心词",monthly_search_volume=19980,organic_ratio=.65,ad_ratio=.35,
                     suggested_bid=1.2,click_share=.12,conversion_share=.08,organic_rank=[8,5],ad_rank=3)],
            "product_sp_ad_structure":{"campaigns":[{"campaign_name":"收纳架精准投放","groups":[{"keywords":["desk tray"]}]}]},
            "product_reviews":[SF_REVIEW],
            "product_customers_say":dict(summary="买家认可尺寸和做工，安装需要更清楚的指引。",update_date="2026-06-30",
                dimensions=[dict(dimension="尺寸",positive_count=103,negative_count=17,summary="窄款很适合小桌面。",group="internal"),
                            dict(dimension="安装",positive_count=12,negative_count=30,summary="说明书不够清楚。")])}
        self.calls.append(name)
        return values[name],dict(trusted_delta=estimated_cost)


def suite():
    SHOTS.mkdir(parents=True,exist_ok=True)
    sf=Synthetic()
    approved=set()
    requests=[]
    def models(self,engine,refresh=False):
        requests.append((engine,refresh))
        model="hy4flash-free" if engine=="codebuddy" else "sample-v2"
        return dict(engine=engine,installed=True,canary="required",default_model=None,
                    models=[dict(id=model,label=model,free=engine=="codebuddy")],warning="",
                    passed=[m for en,m in approved if en==engine])
    def canary(self,engine,model=None):
        approved.add((engine,model))
        return dict(engine=engine,canary="passed",enabled=True)
    def answer(self,engine,prompt,model=None):
        requests.append((engine,model))
        return dict(engine=engine,mode="cli",degraded=False,actual_cost=0,text=REPORT+"\n"+ATTACK)
    update=dict(status="available",has_update=True,latest_version="3.2.1",signed_assets=True,notes=ATTACK,
                release_url=app.updater.REPO_URL+"/releases/tag/v3.2.1")
    with tempfile.TemporaryDirectory(prefix="v32-ui-",dir=ROOT/"tests") as tmp:
        base=Path(tmp)
        with patch.multiple(app,BASE=base,DB_PATH=base/"db.sqlite3",USER_DATA=base/".user_data",
                            CONFIG_PATH=base/"config.local.json",get_sorftime=lambda:sf,get_pool=lambda:None,
                            load_tokens=lambda:[]), patch.object(app.ai_cli,"locate",return_value=__file__), \
                patch.multiple(app.ai_cli.Engines,models=models,canary=canary,run=answer,_invoke=lambda *a,**k:"stub"), \
                patch.object(app.updater,"check",return_value=update) as check, \
                patch.object(app.updater,"install",return_value={"status":"manual_required"}) as install:
            server,port=app.create_server()
            server.desktop=server.serving=True
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            origin="http://127.0.0.1:%d"%port
            try:
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(headless=True,args=[
                        "--disable-background-networking","--disable-sync","--disable-extensions",
                        "--no-proxy-server","--disable-component-update",
                        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                    ctx=browser.new_context(viewport={"width":1440,"height":920},locale="zh-CN")
                    errors=[]
                    def route(r):
                        if r.request.url.startswith(origin+"/"):
                            return r.continue_()
                        errors.append("external request")
                        return r.abort()
                    ctx.route("**/*",route)
                    p=ctx.new_page()
                    p.set_default_timeout(5000)
                    p.on("pageerror",lambda e:errors.append(str(e)))
                    p.on("response",lambda r:errors.append((urlsplit(r.url).path,r.status)) if r.status>=400 else None)
                    try:
                        p.goto(origin+"/",wait_until="domcontentloaded")
                        exercise(p,requests,approved,sf,check,install)
                        assert not errors, errors
                    except Exception:
                        print("Browser errors",errors,"last message",p.locator("#toast").text_content()[:160])
                        raise
                    finally:
                        ctx.close()
                        browser.close()
            finally:
                app.shutdown_server(server)
                thread.join(timeout=5)
                assert not thread.is_alive()


def exercise(p,requests,approved,sf,check,install):
    def goto(page):
        if p.viewport_size["width"]<=390:
            p.click("#nav-toggle")
        p.click('.nav[data-page="'+page+'"]')
        expect(p.locator("#page-"+page)).to_be_visible()

    def shot(name,selector):
        p.locator("#toast.show").wait_for(state="detached")
        p.locator(selector).first.evaluate("x=>x.scrollIntoView({block:'start',behavior:'instant'})")
        p.screenshot(path=SHOTS/(name+".png"),animations="disabled")

    def fits():
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),p.viewport_size

    expect(p.locator("#search-results .row-check")).to_have_count(12)
    expect(p.locator("#release-banner")).to_be_visible(timeout=8000)
    assert check.call_args.args[1] is False
    p.click("#release-banner")
    expect(p.locator("#release-notes img,#release-notes script,#release-notes a")).to_have_count(0)
    expect(p.locator("#release-notes")).to_contain_text("<img")
    p.click("#install-release")
    expect(p.locator("#install-status")).to_contain_text("请手动下载")
    assert install.call_args.args[1]==dict(confirm=True,version="3.2.1")
    p.click("#ignore-release")
    expect(p.locator("#release-banner")).to_be_hidden()
    goto("settings")
    p.uncheck("#automatic-update")
    p.click("#check-update")
    expect(p.locator("#release-banner")).to_be_visible()
    assert check.call_args.args[1] is True
    p.click("#release-banner")
    p.click("#ignore-release")
    expect(p.locator("#release-dialog")).to_be_hidden()
    print("PASS 01 automatic, manual and ignored releases, safe notes, install confirmation")
    goto("search")
    p.select_option("#f-source","sorftime")
    p.click("#more-filters")
    p.fill("#f-cat-q","电子")
    expect(p.locator("#f-tree [data-pick]").first).to_contain_text("Electronics")
    assert not sf.calls
    p.click("#f-tree [data-sync]")
    expect(p.locator(".bill")).to_contain_text("20")
    assert not sf.calls
    p.click("#modal-ok")
    p.click("#f-tree [data-child]")
    expect(p.locator("#f-tree")).to_contain_text("Fixture child")
    p.click("#f-tree [data-back]")
    p.locator("#f-tree [data-pick]").filter(has_text="Electronics").first.click()
    expect(p.locator("#chosen-cat")).to_contain_text("Electronics")
    goto("trend")
    p.fill("#t-cat-q","fixture")
    p.click("#t-tree [data-pick]")
    expect(p.locator("#t-cat-q")).to_have_value("Fixture child")
    print("PASS 02 bilingual local tree, paid sync, linked child and trend selection")
    goto("search")
    p.fill("#f-kw","organizer")
    p.select_option("#f-traffic","organic")
    expect(p.locator("#traffic-warning")).to_be_visible()
    p.click("#btn-search")
    p.click("#modal-ok")
    p.click("#empty-filtered")
    total=len(sf.calls)
    p.select_option("#reason-choice","traffic_missing")
    expect(p.locator("[data-release]")).to_have_count(2)
    shot("filter-desktop","#work-dialog")
    p.click('[data-release="0"]')
    expect(p.locator("#release-info")).to_contain_text("已手动释放 1 件")
    p.click("#release-matching")
    expect(p.locator("#search-stats .stat strong")).to_have_count(4)
    expect(p.locator("#search-stats")).to_contain_text("30.76")
    expect(p.locator("#search-results")).to_contain_text("已手动释放")
    p.click("#undo-all")
    expect(p.locator("#search-results .row-check")).to_have_count(0)
    p.click("#release-all")
    p.click("#dialog-close")
    assert len(sf.calls)==total
    p.evaluate("""()=>showSearchResults({site:'US',mode:'real',products:[],filtered_total:501,
        filtered_items:Array.from({length:500},(_,i)=>({product:{asin:'B'+String(i).padStart(9,'0'),price:19},
        reasons:[{label:'缺少售价',code:'price_missing'}]}))})""")
    p.click("#view-filtered")
    expect(p.locator("#release-all")).to_contain_text("已载入")
    p.click("#release-all")
    expect(p.locator("#release-info")).to_contain_text("仍有 1 件被过滤")
    p.click("#dialog-close")
    print("PASS 03 zero results, reason, release, KPI, undo and 500/501 limit without extra calls")
    goto("asin")
    p.select_option("#a-source","sorftime")
    p.fill("#a-asin",A)
    p.click("#btn-asin")
    p.click("#modal-ok")
    expect(p.locator("#tab-report .volume-chart svg")).to_be_visible()
    expect(p.locator("#tab-report .product-groups section")).to_have_count(4)
    body=p.locator("#tab-report").text_content()
    for word in ("规格属性","材质","铝合金","免工具安装","自然 / 广告","收纳架精准投放","年销量","2026-06"):
        assert word in body,word
    assert "product_detail" not in body and "monthly_sales" not in body
    assert body.index("organizer")<body.index("desk tray")
    assert p.evaluate("monthlyPoints([{month:'2025-02',orders:0},{date:'202503',sales:900}])")==[["2025-02",0],["2025-03",900]]
    with p.expect_download() as event:
        p.click("#btn-report-export")
    html=event.value.path().read_text(encoding="utf-8")
    assert "volume-chart" in html and "统计周期" in html and "product_traffic_terms" not in html
    p.click('[data-tab="evidence"]')
    expect(p.locator("#tab-evidence .mix")).to_have_count(1)
    shot("data-desktop","#tab-evidence")
    shot("trend-desktop","#tab-evidence .volume-chart")
    fits()
    print("PASS 04 detail, comparison, monthly chart, traffic, ads and exported HTML")
    p.click('[data-tab="ask"]')
    expect(p.locator("#ask-ai-model")).to_contain_text("[免费]")
    p.select_option("#ask-ai-model","hy4flash-free")
    p.click("#btn-ask-ai")
    expect(p.locator("#ask-ai-output .safe-report aside")).to_contain_text("核验毛利")
    assert ("codebuddy","hy4flash-free") in requests
    goto("research")
    p.fill("#r-asin",A)
    p.select_option("#ai-engine","agy")
    p.select_option("#ai-model","sample-v2")
    p.click("#ai-refresh")
    p.click("#ai-check")
    expect(p.locator("#ai-model-state")).to_contain_text("已就绪")
    assert ("agy","sample-v2") in approved and ("agy",True) in requests
    p.click("#btn-ai-run")
    box=p.locator("#ai-result")
    expect(box.locator(".safe-report code")).to_have_text("收纳架")
    expect(box.locator(".safe-report img,a,script,.safe-report [style],.safe-report [class]")).to_have_count(0)
    assert not p.evaluate("window.unsafe") and "\u202e" not in box.text_content() and "\u200b" not in box.text_content()
    box.get_by_text("纯文本原文",exact=True).click()
    expect(box.locator("pre")).to_be_visible()
    box.get_by_text("排版视图",exact=True).click()
    expect(box.locator("blockquote")).to_be_visible()
    print("PASS 05 model selector on both panels, refresh, canary, XSS, links, images and bidi")
    p.evaluate("""()=>renderAiSafeReport($('ai-result'),{text:
        Array.from({length:205},()=>('|'+'x|'.repeat(23))).join('\\n')+
        '\\n|'+'y'.repeat(700)+'|\\n\\n'+Array.from({length:10},(_,i)=>'  '.repeat(i)+'- abc').join('\\n')+
        '\\n'+'选'.repeat(80000)})""")
    expect(box.locator("tr")).to_have_count(200)
    expect(box.locator("tr").first.locator("th")).to_have_count(20)
    expect(box.locator("ul ul ul ul ul ul ul")).to_have_count(0)
    box.get_by_text("下一段",exact=True).click()
    expect(box.locator("small")).to_contain_text("第 2 / 2")
    p.evaluate("text=>renderAiSafeReport($('ai-result'),{text,engine:'agy'})",REPORT)
    shot("ai-desktop","#ai-result")
    print("PASS 06 table, nesting and UTF-8 page budgets")
    goto("voc")
    p.fill("#vf-asin",A)
    p.click("#btn-voc-fetch")
    p.click("#modal-ok")
    voice=p.locator("#voc-result .voice-view")
    expect(voice).to_contain_text("说明书不够清楚")
    expect(voice.locator(".sentiment")).to_have_count(2)
    assert "internal" not in voice.text_content()
    shot("voice-desktop",".voice-view")
    print("PASS 07 structured voice comparison without group metadata")
    for width in (390,320):
        p.set_viewport_size({"width":width,"height":844})
        fits()
        shot("voice-"+str(width),".voice-view")
        for pg in ("search","trend","settings","research","asin","voc"):
            goto(pg)
            fits()
            if pg=="asin":
                p.click('[data-tab="evidence"]')
                fits()
                shot("data-"+str(width),"#tab-evidence")
                shot("trend-"+str(width),"#tab-evidence .volume-chart")
            if pg=="research":
                shot("ai-"+str(width),"#ai-result")
        print("PASS",width,"px mobile pages, no document overflow")


if __name__=="__main__":
    browser_guard.install(driver=Path(playwright.__file__).resolve().parent/"driver")
    suite()
    print("ALL V32 UI E2E PASSED (9/9)")
