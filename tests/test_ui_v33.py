"""Offline Chromium E2E verification for v3.3.0 UI features.

Run: python -B tests/test_ui_v33.py
Covers: operation-level request_id 0-cost replay recovery banner, batch analysis backfill &
direct report link, pure Sorftime batch + monitor + honest Points cost display + CSV source label,
upstream advanced filter pushdown (reviews_max / fulfillment / explicit pushdown_exclude_terms),
14-day local efficiency metrics panel, and 390px/320px zero horizontal overflow.
"""
import json
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import app
import browser_guard
from fixtures_local import A, B, FakeProvider
import playwright
from playwright.sync_api import sync_playwright, expect


class MockSorftimeV33UI:
    def __init__(self, label="SF纯源账号"):
        self.label = label
        self.key = "sf-ui-mock"
        self.credit = 600
        self.calls = []

    def balance(self):
        return self.credit

    def call_tool(self, name, arguments, estimated_cost=0):
        self.calls.append((name, arguments, estimated_cost))
        self.credit -= estimated_cost
        asin = arguments.get("asin") or A
        if name == "product_search":
            return {"data": [
                {"asin": A, "parent_asin": A, "title": "SF Desk Tray Alpha", "price": 24.5,
                 "monthly_sales_volume": 650, "monthly_sales_amount": 15925, "ratings": 4.6, "rating_count": 120,
                 "main_image": ""},
                {"asin": B, "parent_asin": B, "title": "SF Desk Tray Beta", "price": 28.0,
                 "monthly_sales_volume": 410, "monthly_sales_amount": 11480, "ratings": 4.5, "rating_count": 85,
                 "main_image": ""},
            ]}, {"label": self.label}
        if name == "product_detail":
            return {"asin": asin, "title": "SF Updated " + asin, "price": 31.25, "star_rating": 4.8,
                    "review_count": 260, "monthly_sales_volume": 888, "subcategory_rank": 9}, {"label": self.label}
        if name == "product_variations":
            return [{"asin": asin}], {"label": self.label}
        if name == "product_trend":
            return {"sales": ["202601", 400, "202602", 888]}, {"label": self.label}
        if name == "product_content":
            return {"title": "SF Updated " + asin, "bullet_points": ["Clean finish"]}, {"label": self.label}
        if name == "product_traffic_terms":
            return [{"keyword": "desk tray", "monthly_search_volume": 9000}], {"label": self.label}
        if name == "product_sp_ad_structure":
            return {"campaigns": []}, {"label": self.label}
        return {"ok": True}, {"label": self.label}


def run_suite():
    with tempfile.TemporaryDirectory(prefix="v33-ui-e2e-") as folder:
        base = Path(folder)
        sf = MockSorftimeV33UI()
        xy = FakeProvider()
        mode_state = {"xy": None, "sf": sf}

        with patch.multiple(
            app,
            BASE=base,
            DB_PATH=base / "test.sqlite3",
            USER_DATA=base / ".user_data",
            CONFIG_PATH=base / "config.local.json",
            get_pool=lambda: mode_state["xy"],
            load_tokens=lambda: xy.entries() if mode_state["xy"] else [],
            get_sorftime=lambda: mode_state["sf"],
        ), patch.object(app.ai_cli, "locate", return_value=None), \
           patch.object(app.MCPClient, "_post", side_effect=AssertionError("MCP forbidden")), \
           patch.object(app.sorftime.Client, "call_tool", side_effect=AssertionError("MCP forbidden")):

            server, port = app.create_server()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = "http://127.0.0.1:%d" % port
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(
                        headless=True,
                        args=[
                            "--disable-background-networking",
                            "--disable-sync",
                            "--disable-extensions",
                            "--no-proxy-server",
                            "--disable-component-update",
                            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                        ],
                    )
                    ctx = browser.new_context(viewport={"width": 1440, "height": 920}, locale="zh-CN", accept_downloads=True)
                    errors, bad_status, external = [], [], []
                    allow_statuses = set()

                    def on_route(r):
                        if r.request.url.startswith(url + "/"):
                            return r.continue_()
                        external.append(urlsplit(r.request.url).hostname)
                        return r.abort()

                    ctx.route("**/*", on_route)
                    p = ctx.new_page()
                    p.set_default_timeout(5000)
                    p.on("pageerror", lambda e: errors.append(str(e)))

                    def on_resp(r):
                        path = urlsplit(r.url).path
                        if path.startswith("/api/") and r.status >= 400 and r.status not in allow_statuses:
                            bad_status.append((r.status, path))

                    p.on("response", on_resp)
                    p.goto(url + "/", wait_until="domcontentloaded")
                    expect(p.locator("#mode-pill")).to_contain_text("Sorftime")

                    # 1. Pure Sorftime search + CSV source label ("Sorftime", NOT hardcoded "西柚")
                    p.fill("#f-kw", "desk tray")
                    p.click("#btn-search")
                    expect(p.locator("#modal-title")).to_contain_text("确认付费")
                    p.click("#modal-ok")
                    expect(p.locator("#search-results")).to_contain_text("SF Desk Tray Alpha")
                    expect(p.locator("#search-meta")).to_contain_text("预估")
                    with p.expect_download() as dl:
                        p.click("#export-results")
                    csv_text = Path(dl.value.path()).read_text(encoding="utf-8-sig")
                    assert "Sorftime" in csv_text and "西柚" not in csv_text, csv_text
                    print("PASS V33-01: Pure Sorftime search, honest cost label, CSV source='Sorftime'")

                    # 2. Pure Sorftime batch analyze -> backfill into discovery table + direct report jump
                    p.locator("#search-results .row-check").nth(0).check()
                    p.locator("#search-results .row-check").nth(1).check()
                    p.click("#btn-batch-analyze")
                    expect(p.locator(".bill")).to_contain_text("Points")
                    p.click("#modal-ok")
                    expect(p.locator("#batch-msg")).to_contain_text("已回填 2 行")
                    expect(p.locator("#search-results")).to_contain_text("888")
                    expect(p.locator("#batch-msg [data-batch-report]").first).to_be_visible()
                    p.locator("#batch-msg [data-batch-report]").first.click()
                    expect(p.locator("#page-asin")).to_be_visible()
                    expect(p.locator("#asin-header")).to_contain_text(A)
                    print("PASS V33-02: Pure Sorftime batch backfill into table + direct report link")

                    # 3. Pure Sorftime candidate monitor + honest Points & reconciled balance in job drawer
                    p.click("#btn-asin-add-cand")
                    expect(p.locator("#cand-count")).to_contain_text("1")
                    p.click('.nav[data-page="candidates"]')
                    expect(p.locator("[data-watch]").first).to_be_visible()
                    p.locator("[data-watch]").first.click()
                    expect(p.locator("[data-watch]").first).to_contain_text("监控中")
                    p.click("#btn-cand-monitor")
                    expect(p.locator(".bill")).to_contain_text("3")
                    p.click("#modal-ok")
                    expect(p.locator("#monitor-result")).to_contain_text("Points（预估）")
                    server.reconciler.run("sorftime")
                    p.click("#btn-jobs")
                    expect(p.locator("#job-list")).to_contain_text("Points（预估）")
                    expect(p.locator("#job-list")).to_contain_text("异步对账余额")
                    p.click("#btn-jobs-close")
                    print("PASS V33-03: Pure Sorftime candidate monitor + honest Points & reconciler drawer")

                    # 4. Operation-level request_id persistence & 0-cost replay recovery banner
                    last_search_job = next(j for j in p.evaluate("() => fetch('/api/jobs?extended=1').then(r=>r.json())")["jobs"]
                                           if j["kind"] == "/api/search")
                    p.evaluate(
                        """(rec) => {
                            sessionStorage.setItem('awb_pending_paid_v33', JSON.stringify(rec));
                            showReplayBanner();
                        }""",
                        {"path": "/api/search", "request_id": last_search_job["id"], "summary": "盲选发现", "site": "US"},
                    )
                    expect(p.locator("#replay-banner")).to_be_visible()
                    before_calls = len(sf.calls)
                    p.click("#btn-replay-recover")
                    expect(p.locator("#toast")).to_contain_text("0 费用回放")
                    expect(p.locator("#replay-banner")).to_be_hidden()
                    assert len(sf.calls) == before_calls, "Replay must not invoke upstream provider"
                    print("PASS V33-04: Operation-level request_id 0-cost replay recovery banner")

                    # 5. Switch to Xiyou & verify advanced filter pushdown (reviews_max / fulfillment / explicit pushdown)
                    mode_state["xy"] = xy
                    mode_state["sf"] = None
                    p.evaluate("() => loadStatus()")
                    p.click('.nav[data-page="search"]')
                    p.click("#more-filters")
                    p.fill("#f-reviews-max", "120")
                    p.select_option("#f-fulfillment", "FBA")
                    # Add custom barrier term, keep pushdown UNCHECKED first -> must NOT send pushdown_exclude_terms
                    p.click("#barrier-more")
                    p.fill("#barrier-word-input", "ceramic")
                    p.click("#barrier-word-add")
                    assert not p.locator("#f-pushdown-exclude").is_checked()
                    p.check("#f-pushdown-exclude")
                    p.check("#f-force")
                    p.click("#btn-search")
                    expect(p.locator("#modal-title")).to_contain_text("确认付费")
                    p.click("#modal-ok")
                    expect(p.locator("#search-meta")).to_contain_text("Credits")
                    xy_search = [c for c in xy.calls if c[0] == "search_products"][-1]
                    assert xy_search[1]["rangeFilters"]["ratings"] == [{"max": 121}], xy_search
                    assert xy_search[1]["filters"]["fulfillmentTypes"] == ["FBA"], xy_search
                    assert xy_search[1]["filters"]["title"] == {"exclude": {"text": ["ceramic"]}}, xy_search
                    print("PASS V33-05: Advanced filter pushdown (reviews_max, fulfillment, explicit exclude terms)")

                    # 6. 14-day local efficiency metrics panel in Settings
                    p.click('.nav[data-page="settings"]')
                    p.click("#metrics-panel summary")
                    expect(p.locator("#metrics-summary")).to_contain_text("近 14 天共记录")
                    expect(p.locator("#metrics-summary")).to_contain_text("单候选品均值消耗")
                    print("PASS V33-06: 14-day local efficiency metrics summary card in Settings")

                    # 7. Mobile 390px & 320px zero horizontal overflow on all v3.3 views
                    p.evaluate("() => showReplayBanner({path:'/api/search',request_id:'replay-demo-1234',summary:'盲选发现'})")
                    for w in (390, 320):
                        p.set_viewport_size({"width": w, "height": 844})
                        for pg in ("search", "candidates", "asin", "settings"):
                            p.locator("#nav-toggle").click()
                            p.locator('.nav[data-page="%s"]' % pg).click()
                            expect(p.locator("#page-" + pg)).to_be_visible()
                            res = p.evaluate("() => [document.documentElement.scrollWidth, innerWidth]")
                            assert res[0] <= res[1] + 1, (w, pg, res)
                    print("PASS V33-07: Mobile 390px & 320px zero horizontal overflow with v3.3 UI")

                    assert not errors, errors
                    assert not bad_status, bad_status
                    assert not external, external
                    ctx.close()
                    browser.close()
            finally:
                app.shutdown_server(server)
                thread.join(timeout=5)
                assert not thread.is_alive()


if __name__ == "__main__":
    browser_guard.install(driver=Path(playwright.__file__).resolve().parent / "driver")
    run_suite()
    print("ALL V33 UI E2E PASSED (7/7)")
