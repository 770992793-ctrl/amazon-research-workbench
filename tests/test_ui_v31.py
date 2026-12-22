"""Offline Chromium E2E verification for v3.1.0 UI features.

Run: python -B tests/test_ui_v31.py
Covers: Sorftime dual-source settings & Points balance, AI CLI status/canary/tutorial,
Sorftime potential/low-price/demand panels, VOC fetch with customers_say=null & warnings,
patent high-cost double confirmation & unverified_draft banner, AI plain-text XSS safety
(textContent only) + degraded/429/409 handling, P3-10 job drawer, P3-11 skill currency,
and 390px/320px mobile zero-overflow check.
"""
import os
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
from test_service import FakeProvider, A
import playwright
from playwright.sync_api import sync_playwright, expect


class MockSorftime:
    def __init__(self, label="SF测试账号"):
        self.label = label
        self.calls = []
        self.credit = 888

    def balance(self):
        return self.credit

    def call_tool(self, name, arguments, estimated_cost=0):
        self.calls.append((name, arguments, estimated_cost))
        self.credit -= estimated_cost
        if name == "potential_product":
            return [{"asin": A, "title": "Potential Organizer", "price": 24.99, "month_sales": 620}], {"trusted_delta": estimated_cost}
        if name == "category_low_price_search":
            return [{"node_id": "123456", "name": "Desk Trays", "avg_price": 14.5}], {"trusted_delta": estimated_cost}
        if name == "unmet_demand_search_from_name":
            return [{"demand_id": "D9001", "demand_name": "quiet desk fan", "score": 88}], {"trusted_delta": estimated_cost}
        if name == "product_reviews":
            return [{"rating": 2, "title": "Broke fast", "body": "Broke on the first day of use"}], {"trusted_delta": estimated_cost}
        if name == "patent_request":
            return {"publication_no": "US11223344B2", "title": "Magnetic Desk Holder", "status": "Active"}, {"trusted_delta": estimated_cost}
        if name == "product_detail":
            return [{"asin": A, "title": "Mock Detail Item", "price": 19.99, "stars": 4.4, "ratings": 120}], {"trusted_delta": estimated_cost}
        if name == "product_variations":
            return [], {"trusted_delta": estimated_cost}
        if name in ("product_trend", "product_content", "product_traffic_terms", "product_sp_ad_structure"):
            return {"ok": True}, {"trusted_delta": estimated_cost}
        return {"ok": True}, {"trusted_delta": estimated_cost}


def run_suite():
    with tempfile.TemporaryDirectory(prefix="v31-ui-e2e-") as folder:
        base = Path(folder)
        sf_holder = {"client": None}
        xy_fake = FakeProvider()

        def fake_sf_get():
            return sf_holder["client"]

        def fake_sf_configure(path, data):
            act = data.get("action")
            if act == "add":
                sf_holder["client"] = MockSorftime(data.get("label") or "Sorftime")
            elif act in ("delete", "clear"):
                sf_holder["client"] = None

        orig_status = app.ai_cli.Engines.status

        def mock_cli_status(self, probe=True):
            res = orig_status(self, probe=False)
            res["engines"]["codebuddy"]["installed"] = True
            res["engines"]["codebuddy"]["version"] = "codebuddy 1.2.3"
            res["engines"]["codebuddy"]["canary"] = "not_required"
            res["engines"]["codebuddy"]["enabled"] = True
            res["engines"]["agy"]["installed"] = True
            res["engines"]["agy"]["version"] = "agy 0.9.0"
            if res["engines"]["agy"]["canary"] == "missing":
                res["engines"]["agy"]["canary"] = "required"
            res["available"] = [k for k, v in res["engines"].items() if v["enabled"]]
            return res

        def mock_cli_canary(self, engine):
            return {"engine": engine, "canary": "passed", "enabled": True}

        ai_mode = {"mode": "xss"}

        def mock_cli_run(self, engine, prompt, model=None):
            if ai_mode["mode"] == "xss":
                return {
                    "engine": engine,
                    "mode": "cli",
                    "degraded": False,
                    "text": '<img src=x onerror="window.__xss=1"><b>SAFE_LITERAL</b>\nLine 2',
                    "render_mode": "plain_text",
                    "actual_cost": 0,
                }
            return {
                "engine": engine,
                "mode": "offline-prompt",
                "degraded": True,
                "reason": "not_installed",
                "prompt": '<script>window.__xss2=1</script>OFFLINE_PROMPT_OK',
                "render_mode": "plain_text",
                "actual_cost": 0,
            }

        with patch.multiple(
            app,
            BASE=base,
            DB_PATH=base / "test.sqlite3",
            USER_DATA=base / ".user_data",
            CONFIG_PATH=base / "config.local.json",
            get_pool=lambda: xy_fake,
            load_tokens=xy_fake.entries,
            get_sorftime=fake_sf_get,
        ), patch.object(app.sorftime, "configure", side_effect=fake_sf_configure), \
           patch.object(app.ai_cli, "locate", return_value=None), \
           patch.object(app.ai_cli.Engines, "status", mock_cli_status), \
           patch.object(app.ai_cli.Engines, "canary", mock_cli_canary), \
           patch.object(app.ai_cli.Engines, "run", mock_cli_run), \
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
                    ctx = browser.new_context(viewport={"width": 1440, "height": 920}, locale="zh-CN")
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
                    expect(p.locator("#search-results .row-check")).to_have_count(12)
                    expect(p.locator("#f-site option")).to_have_count(14)

                    # 1. Settings: Sorftime add + Points balance + CLI tutorial & Canary
                    p.click('.nav[data-page="settings"]')
                    expect(p.locator("#page-settings")).to_be_visible()
                    expect(p.locator("#ai-cli-list .cli-card")).to_have_count(3)
                    p.click('#ai-os-switch [data-ai-os="macos"]')
                    expect(p.locator("#ai-cli-list")).to_contain_text("macOS")
                    p.click('[data-canary="agy"]')
                    expect(p.locator("#toast")).to_contain_text("金丝雀安全检测通过")

                    p.fill("#sf-label", "主Sorftime")
                    p.fill("#sf-key", "sf-short-ok")
                    p.click("#btn-sf-add")
                    expect(p.locator("#sf-status")).to_contain_text("主Sorftime")
                    expect(p.locator("#mode-pill")).to_contain_text("双源")
                    p.click("#btn-sf-quota")
                    expect(p.locator("#sf-quota-result")).to_contain_text("888 Points")
                    print("PASS V31-01: Settings Sorftime key + Points balance + CLI tutorial & Canary")

                    # 2. Blind discovery: Sorftime potential / low-price / demand
                    p.click('.nav[data-page="search"]')
                    p.click("#sf-explore-panel summary")
                    p.fill("#sf-pot-kw", "organizer")
                    p.click("#btn-sf-potential")
                    expect(p.locator("#modal-title")).to_contain_text("确认付费")
                    expect(p.locator(".bill")).to_contain_text("Points")
                    p.click("#modal-ok")
                    expect(p.locator("#sf-explore-result")).to_contain_text("Potential Organizer")
                    expect(p.locator("#search-results .row-check")).to_have_count(12)

                    p.click('[data-sf-tab="low-price"]')
                    p.fill("#sf-lp-pmin", "10")
                    p.fill("#sf-lp-star-min", "4.2")
                    p.click("#btn-sf-low-price")
                    p.click("#modal-ok")
                    expect(p.locator("#sf-explore-result")).to_contain_text("Desk Trays")
                    last_lp = sf_holder["client"].calls[-1]
                    assert last_lp[0] == "category_low_price_search"
                    assert last_lp[1]["average_price_min"] == 1000 and last_lp[1]["average_star_min"] == 42, last_lp

                    p.click('[data-sf-tab="demand"]')
                    p.select_option("#sf-dem-mode", "unmet")
                    p.fill("#sf-dem-dname", "desk fan")
                    p.click("#btn-sf-demand")
                    p.click("#modal-ok")
                    expect(p.locator("#sf-explore-result")).to_contain_text("D9001")
                    print("PASS V31-02: Sorftime potential / low-price (raw unit scaling) / demand")

                    # 3. VOC fetch (with customers_say=null on SA site + warnings)
                    p.click('.nav[data-page="voc"]')
                    p.select_option("#vf-site", "SA")
                    p.fill("#vf-asin", A)
                    p.select_option("#vf-star", "10")
                    p.click("#btn-voc-fetch")
                    expect(p.locator(".bill")).to_contain_text("Points")
                    p.click("#modal-ok")
                    expect(p.locator("#voc-result")).to_contain_text("不支持 Customers Say")
                    expect(p.locator("#voc-result")).to_contain_text("Customers Say 暂无汇总数据")
                    print("PASS V31-03: VOC Sorftime fetch + customers_say=null + warnings")

                    # 4. Compliance high-cost patent search double confirmation & unverified_draft
                    p.click('.nav[data-page="compliance"]')
                    p.select_option("#pat-mode", "detail")
                    p.fill("#pat-asin", A)
                    p.fill("#pat-pubno", "US11223344B2")
                    before_calls = len(sf_holder["client"].calls)
                    p.click("#btn-patent-search")
                    expect(p.locator("#toast")).to_contain_text("高危授权")
                    assert len(sf_holder["client"].calls) == before_calls
                    p.check("#pat-highcost-ack")
                    p.click("#btn-patent-search")
                    expect(p.locator("#modal-ok")).to_be_disabled()
                    p.check("#modal-high-ack")
                    expect(p.locator("#modal-ok")).to_be_enabled()
                    p.click("#modal-ok")
                    expect(p.locator("#patent-result")).to_contain_text("未过门禁")
                    expect(p.locator("#patent-result")).to_contain_text("US11223344B2")
                    print("PASS V31-04: Compliance high-cost patent double ack & unverified_draft banner")

                    # 5. Local CLI AI plain-text XSS safety + degraded + 429/409
                    p.click('.nav[data-page="research"]')
                    p.fill("#r-asin", A)
                    p.fill("#r-q", "评估风险")
                    # Seed a candidate so evidence is non-empty for CLI run
                    p.evaluate(
                        """async (asin) => {
                            const csrf = document.querySelector('meta[name="csrf-token"]').content;
                            await fetch('/api/candidates', {
                                method:'POST',
                                headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
                                body:JSON.stringify({asin, site:'US', title:'Test Item', price:19.99})
                            });
                        }""",
                        A,
                    )
                    ai_mode["mode"] = "xss"
                    p.click("#btn-ai-run")
                    expect(p.locator("#ai-result pre.ai-plain-output")).to_contain_text("<img src=x")
                    xss_check = p.evaluate(
                        """() => ({
                            xss: !!window.__xss,
                            childTags: document.querySelector('#ai-result pre.ai-plain-output').children.length
                        })"""
                    )
                    assert not xss_check["xss"] and xss_check["childTags"] == 0, xss_check

                    ai_mode["mode"] = "degraded"
                    p.click("#btn-ai-run")
                    expect(p.locator("#ai-result")).to_contain_text("已降级为离线提示词")
                    expect(p.locator("#ai-result pre.ai-plain-output")).to_contain_text("<script>window.__xss2=1</script>")
                    assert not p.evaluate("() => !!window.__xss2")

                    # Verify 429 & 409 UI messages via route intercept on /api/ai/run
                    allow_statuses.update({429, 409})
                    for code, expected in ((429, "HTTP 429"), (409, "HTTP 409")):
                        def make_handler(c):
                            return lambda route: route.fulfill(status=c, content_type="application/json", body='{"error":"mock"}')
                        p.route("**/api/ai/run", make_handler(code))
                        p.click("#btn-ai-run")
                        expect(p.locator("#ai-result")).to_contain_text(expected)
                        p.unroute("**/api/ai/run")
                    allow_statuses.clear()
                    print("PASS V31-05: Local CLI AI plain-text XSS safety + degraded + 429/409")

                    # 6. P3-10 Job drawer & P3-11 Skill currency switch
                    p.click("#btn-jobs")
                    expect(p.locator("#job-list")).to_contain_text("Sorftime 隐赚选品")
                    expect(p.locator("#job-list")).to_contain_text("Points")
                    expect(p.locator("#job-list")).to_contain_text("余额变动")
                    p.click("#btn-jobs-close")

                    p.click('.nav[data-page="skills"]')
                    p.locator('[data-skill-type="利润规则"]').first.click()
                    p.locator('[data-skill-apply]').first.click()
                    for k, v in {"price": 20, "fee": 15, "cost": 10, "ads": 2, "cvr": 10, "goal": 25}.items():
                        p.fill('#sk-calc [name="%s"]' % k, str(v))
                    expect(p.locator("#sk-output")).to_contain_text("$5.00")
                    expect(p.locator("#sk-output")).to_contain_text("$0.20")
                    p.select_option("#sk-currency", "GBP")
                    expect(p.locator("#sk-output")).to_contain_text("£5.00")
                    expect(p.locator("#sk-output")).to_contain_text("£0.20")
                    p.click("#dialog-close")
                    print("PASS V31-06: P3-10 job drawer (Chinese + Points + delta) & P3-11 skill currency")

                    # 7. Mobile 390px & 320px zero horizontal overflow on all new v3.1 views
                    for w in (390, 320):
                        p.set_viewport_size({"width": w, "height": 844})
                        for pg in ("search", "asin", "trend", "voc", "research", "compliance", "settings"):
                            p.locator("#nav-toggle").click()
                            p.locator('.nav[data-page="%s"]' % pg).click()
                            expect(p.locator("#page-" + pg)).to_be_visible()
                            res = p.evaluate("() => [document.documentElement.scrollWidth, innerWidth]")
                            assert res[0] <= res[1] + 1, (w, pg, res)
                    print("PASS V31-07: Mobile 390px & 320px zero horizontal overflow on all v3.1 pages")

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
    print("ALL V31 UI E2E PASSED (7/7)")
