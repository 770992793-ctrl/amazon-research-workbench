"""Offline v3.3.0 billing, transport, batch, harvest, facts, metrics & backup tests.

Run: python -B tests/test_billing_v33.py
Strictly offline (offline.activate() audit hook); Python 3.9+ AST compatible.
"""
import copy
import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch

import offline

if __name__ == "__main__":
    offline.activate()

import app
from workbench import backup, ledger, observations, reconcile, sorftime, storage, transport
from fixtures_local import A, B, FakeProvider, LocalInstance


class FakeSorftimeV33:
    def __init__(self, label="SF-V33", credit=500, trusted=None):
        self.label = label
        self.key = "sf-v33-mock"
        self.credit = credit
        self.trusted = trusted
        self.calls = []
        self.fail_tool = None

    def balance(self):
        return self.credit

    def call_tool(self, name, arguments, estimated_cost=0):
        self.calls.append((name, arguments, estimated_cost))
        if self.fail_tool == name:
            raise sorftime.ServiceError("mock sorftime failure")
        self.credit -= estimated_cost
        asin = arguments.get("asin") or A
        entry = {"label": self.label}
        if self.trusted is not None:
            entry["trusted_delta"] = self.trusted
        if name == "product_detail":
            return {"asin": asin, "title": "SF Item " + asin, "price": 29.9, "star_rating": 4.7,
                    "review_count": 320, "monthly_sales_volume": 450, "subcategory_rank": 12}, entry
        if name == "product_variations":
            return [{"asin": asin}], entry
        if name == "product_trend":
            return {"sales": ["202601", 300, "202602", 450]}, entry
        if name == "product_content":
            return {"title": "SF Item " + asin, "bullet_points": ["point 1"]}, entry
        if name == "product_traffic_terms":
            return [{"keyword": "tray", "monthly_search_volume": 5000}], entry
        if name == "product_sp_ad_structure":
            return {"campaigns": []}, entry
        return {"ok": True}, entry


class BillingV33UnitTests(unittest.TestCase):
    def test_ledger_cost_anti_double_and_null_safety(self):
        # Top-level authoritative total must win over nested lines (no double counting).
        nested = {"cost_credits": 5, "data": {"cost_credits": 5, "items": [{"cost_credits": 2}, {"cost_credits": 3}]}}
        self.assertEqual(ledger.cost(nested), 5.0)
        # Top-level null must not hide a valid receipt inside data/meta/summary.
        self.assertEqual(ledger.cost({"cost_credits": None, "data": {"cost_credits": 3}}), 3.0)
        # List sums only when every item carries a valid cost.
        self.assertEqual(ledger.cost([{"cost_credits": 2}, {"cost_credits": 3}]), 5.0)
        self.assertIsNone(ledger.cost([{"cost_credits": 2}, {"cost_credits": None}]))
        # Booleans and negative/NaN values are rejected.
        self.assertIsNone(ledger.cost({"cost_credits": True}))
        self.assertIsNone(ledger.cost({"cost_credits": -1}))

    def test_transport_direct_proxy_tunnel_and_errors(self):
        # 1. Proxy URL parsing + proxy_bypass
        with patch.object(transport.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(transport.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:7897"}):
            target = transport._proxy_target("mcp.sorftime.com")
            self.assertEqual(target[:2], ("127.0.0.1", 7897))
            self.assertEqual(target[2], {})

        with patch.object(transport.urllib.request, "proxy_bypass", return_value=True), \
             patch.object(transport.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:7897"}):
            self.assertIsNone(transport._proxy_target("mcp.sorftime.com"))

        # Bare host:port Windows registry format
        with patch.object(transport.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(transport.urllib.request, "getproxies", return_value={"https": "127.0.0.1:7897"}):
            self.assertEqual(transport._proxy_target("mcp.sorftime.com")[:2], ("127.0.0.1", 7897))

        # Invalid proxy scheme raises PrecheckError before send
        with patch.object(transport.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(transport.urllib.request, "getproxies", return_value={"https": "socks5://127.0.0.1:1080"}):
            with self.assertRaises(ledger.PrecheckError):
                transport._proxy_target("mcp.sorftime.com")

        # 2. connect() with proxy calls HTTPSConnection(proxy_host, proxy_port) + set_tunnel(host, 443)
        fake_conn = MagicMock()
        fake_conn.sock = MagicMock()
        with patch.object(transport.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(transport.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:7897"}), \
             patch.object(transport.ssl, "create_default_context", return_value="CTX"), \
             patch.object(transport.http.client, "HTTPSConnection", return_value=fake_conn) as hcls:
            got = transport.connect("mcp.sorftime.com", time.monotonic() + 5)
            self.assertIs(got, fake_conn)
            self.assertEqual(hcls.call_args.args[:2], ("127.0.0.1", 7897))
            fake_conn.set_tunnel.assert_called_once_with("mcp.sorftime.com", 443, headers=None)
            fake_conn.connect.assert_called_once()

        # 3. Pre-connect failure raises PrecheckError
        bad_conn = MagicMock()
        bad_conn.connect.side_effect = OSError("refused")
        with patch.object(transport.urllib.request, "proxy_bypass", return_value=True), \
             patch.object(transport.ssl, "create_default_context", return_value="CTX"), \
             patch.object(transport.http.client, "HTTPSConnection", return_value=bad_conn):
            with self.assertRaises(ledger.PrecheckError):
                transport.connect("mcp.sorftime.com", time.monotonic() + 5)

        # 4. Wall-clock deadline remaining() raises TimeoutError when expired
        with self.assertRaises(TimeoutError):
            transport.remaining(time.monotonic() - 0.1)

        # 5. Keep-alive reuse across sequential post() calls on same proxy
        t = transport.Transport("https://mcp.sorftime.com/amazon")
        sock = MagicMock()
        conn = MagicMock()
        conn.sock = sock
        resp = MagicMock()
        resp.status = 200
        resp.headers = {"Content-Type": "application/json"}
        resp.will_close = False
        resp.isclosed.return_value = True
        resp.read1.side_effect = [b'{"ok":1}', b"", b'{"ok":2}', b""]
        resp.length = 0
        conn.getresponse.return_value = resp
        with patch.object(transport, "_proxy_target", return_value=None), \
             patch.object(transport, "connect", return_value=conn) as mk:
            with t.post(b"{}", {}, timeout=5) as r1:
                self.assertEqual(r1.read(100), b'{"ok":1}')
            with t.post(b"{}", {}, timeout=5) as r2:
                self.assertEqual(r2.read(100), b'{"ok":2}')
            self.assertEqual(mk.call_count, 1)
            # Idle TTL expired -> discard and reconnect before sending
            t._conn_at = time.monotonic() - (transport.IDLE_TTL + 5.0)
            resp.read1.side_effect = [b'{"ok":3}', b""]
            with t.post(b"{}", {}, timeout=5) as r3:
                self.assertEqual(r3.read(100), b'{"ok":3}')
            self.assertEqual(mk.call_count, 2)
            # Peer-closed socket detected via _socket_stale before sending (offline mock)
            fake_sock = MagicMock(spec=transport.socket.socket)
            with patch.object(transport.select, "select", return_value=([], [], [])):
                self.assertFalse(transport._socket_stale(fake_sock))
            with patch.object(transport.select, "select", return_value=([fake_sock], [], [])):
                self.assertTrue(transport._socket_stale(fake_sock))
                resp.read1.side_effect = [b'{"ok":4}', b""]
                conn.sock = fake_sock
                with t.post(b"{}", {}, timeout=5) as r4:
                    self.assertEqual(r4.read(100), b'{"ok":4}')
                self.assertEqual(mk.call_count, 3)


class BillingV33IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.local = LocalInstance().__enter__()
        self.addCleanup(self.local.__exit__)
        self.r = self.local.request
        self.xy = FakeProvider()
        self.sf = FakeSorftimeV33()
        self.no_remote = patch.object(app.MCPClient, "_post", side_effect=AssertionError("network forbidden"))
        self.no_remote.start()
        self.addCleanup(self.no_remote.stop)

    def use_providers(self, xy=True, sf=False):
        p1 = patch.object(app, "get_pool", return_value=self.xy if xy else None)
        p2 = patch.object(app, "get_sorftime", return_value=self.sf if sf else None)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def confirm(self, path, body):
        q = self.r(path, body)
        self.assertTrue(q["needs_confirmation"], q)
        out = {**body, "confirm": True, "request_id": str(uuid.uuid4()),
               "confirm_token": q["confirm_token"], "max_credits": q["estimated_cost_num"]}
        if q.get("billing_unit") == "points" or q.get("provider") == "sorftime":
            out["max_points"] = q["estimated_cost_num"]
        return out

    def test_precheck_unclaim_and_balance_preflight_do_not_burn_quote(self):
        # 1. Sorftime insufficient balance fails BEFORE claim -> quote stays valid when balance increases.
        self.use_providers(xy=False, sf=True)
        self.sf.credit = 1
        q = self.r("/api/asin", {"asin": A, "site": "US"})
        self.assertTrue(q["needs_confirmation"])
        self.assertEqual(q["estimated_cost_num"], 9)
        req = {"asin": A, "site": "US", "confirm": True, "request_id": str(uuid.uuid4()),
               "confirm_token": q["confirm_token"], "max_points": q["estimated_cost_num"]}
        self.r("/api/asin", req, status=400)
        self.assertEqual(len(self.sf.calls), 0)
        # Raise balance and reuse the exact same quote token!
        self.sf.credit = 200
        ok = self.r("/api/asin", req)
        self.assertEqual(ok["job_status"], "done")
        self.assertEqual(ok["cost_source"], "estimated")
        self.assertEqual(ok["actual_cost"], 9)

        # 2. PrecheckError on first tool unclaims paid_tasks and keeps quote reusable.
        self.use_providers(xy=True, sf=False)
        q2 = self.r("/api/search", {"site": "US", "limit": 2})
        req2 = {"site": "US", "limit": 2, "confirm": True, "request_id": str(uuid.uuid4()),
                "confirm_token": q2["confirm_token"], "max_credits": q2["estimated_cost_num"]}
        orig_call = self.xy.call_tool
        def precheck_boom(name, args, estimated_cost):
            raise ledger.PrecheckError("precheck network fail")
        with patch.object(self.xy, "call_tool", side_effect=precheck_boom):
            self.r("/api/search", req2, status=502)
        with closing(app.db()) as conn:
            row = conn.execute("SELECT * FROM paid_tasks WHERE request_id=?", (req2["request_id"],)).fetchone()
            self.assertIsNone(row)
        # Reusing exact same quote & request_id succeeds once transport recovers.
        res2 = self.r("/api/search", req2)
        self.assertEqual(res2["job_status"], "done")

    def test_post_payment_db_failure_preserves_acquired_data(self):
        self.use_providers(xy=True, sf=False)
        req = self.confirm("/api/search", {"site": "US", "limit": 2})
        real_finish = self.local.server.ledger.finish
        def boom_finish(*args, **kwargs):
            raise sqlite3.OperationalError("disk full simulated")
        with patch.object(self.local.server.ledger, "finish", side_effect=boom_finish):
            out = self.r("/api/search", req)
        self.assertIn("storage_warning", out)
        self.assertEqual(out["job_status"], "unknown")
        self.assertTrue(out.get("products"))

    def test_cross_session_cancel_and_replay_only(self):
        self.use_providers(xy=True, sf=False)
        # Cross-session cancel rejected 403
        self.xy.gate = threading.Event()
        req = self.confirm("/api/asin", {"asin": A})
        result = {}
        worker = threading.Thread(target=lambda: result.update(self.r("/api/asin", req)))
        worker.start()
        try:
            self.assertTrue(self.xy.started.wait(2))
            # Create a second session cookie/csrf
            r2, page2 = self.local.http("GET", "/", {})
            cookie2 = r2.getheader("Set-Cookie").split(";")[0]
            import re
            csrf2 = re.search(r'name="csrf-token" content="([^"]+)"', page2.decode())[1]
            self.r("/api/jobs/" + req["request_id"] + "/cancel", {},
                   headers={"Cookie": cookie2, "X-CSRF-Token": csrf2}, status=403)
            # Owner session succeeds
            self.r("/api/jobs/" + req["request_id"] + "/cancel", {})
        finally:
            self.xy.gate.set()
            worker.join(3)
        self.assertTrue(result.get("cancelled"))

        # replay_only: rejects confirm+replay_only, rejects other session, replays 0-cost for owner
        self.r("/api/asin", {"request_id": req["request_id"], "replay_only": True, "confirm": True}, status=400)
        self.r("/api/asin", {"request_id": req["request_id"], "replay_only": True},
               headers={"Cookie": cookie2, "X-CSRF-Token": csrf2}, status=403)
        replayed = self.r("/api/asin", {"request_id": req["request_id"], "replay_only": True})
        self.assertTrue(replayed["replayed"])
        self.assertEqual(replayed["actual_cost"], 0)

    def test_reconciler_coalesces_and_updates_balance(self):
        self.use_providers(xy=False, sf=True)
        req = self.confirm("/api/asin", {"asin": A, "site": "US"})
        self.r("/api/asin", req)
        rec = self.local.server.reconciler
        self.sf.credit = 432
        rec.run("sorftime")
        jobs = self.r("/api/jobs?extended=1")["jobs"]
        row = next(j for j in jobs if j["id"] == req["request_id"])
        self.assertEqual(row["reconciled_balance"], 432)
        self.assertEqual(row["cost_source"], "estimated")

    def test_100_asin_batch_parent_dedup_and_pure_sorftime_batch_monitor(self):
        # 1. Xiyou 100-ASIN batch with shared parent ad dedup & per-ASIN section_status
        self.use_providers(xy=True, sf=False)
        asins = ["B01000%04d" % i for i in range(100)]
        self.local.server.ledger.caps["xydc"] = 5000
        parents = [{"asin": a, "site": "US", "parent_asin": asins[0]} for a in asins]
        # Force every returned item to share parentAsin=asins[0]
        orig_call = self.xy.call_tool
        def shared_parent_call(name, arguments, estimated_cost):
            res, entry = orig_call(name, arguments, estimated_cost)
            if name == "get_asin_info":
                for ent in res["structuredContent"]["data"]["entities"]:
                    ent["parentAsin"] = asins[0]
            elif name == "get_parent_asin_ad_overview":
                res["structuredContent"]["data"] = {"parentAsin": asins[0], "includedVariationAsins": asins[:5]}
            return res, entry
        with patch.object(self.xy, "call_tool", side_effect=shared_parent_call):
            req = self.confirm("/api/asin/batch", {"asins": asins, "site": "US", "parents": parents})
            out = self.r("/api/asin/batch", req)
        self.assertEqual(len(out["results"]), 100)
        ad_calls = [c for c in self.xy.calls if c[0] == "get_parent_asin_ad_overview"]
        self.assertEqual(len(ad_calls), 1)
        self.assertEqual(out["results"][0]["section_status"]["get_parent_asin_ad_overview"], "ok")
        self.assertEqual(out["results"][1]["section_status"]["get_parent_asin_ad_overview"], "shared")

        # 2. Pure Sorftime batch & monitor (Points billing)
        self.use_providers(xy=False, sf=True)
        self.sf.credit = 500
        req_sf = self.confirm("/api/asin/batch", {"asins": [A, B], "site": "US"})
        out_sf = self.r("/api/asin/batch", req_sf)
        self.assertEqual(out_sf["provider"], "sorftime")
        self.assertEqual(len(out_sf["results"]), 2)
        self.assertTrue(all(r["ok"] for r in out_sf["results"]))
        cid = self.r("/api/candidates", {"asin": A, "site": "US", "watch": True})["id"]
        mon_req = self.confirm("/api/candidates/monitor", {"ids": [cid]})
        self.assertEqual(mon_req["max_points"], 3)
        mon_out = self.r("/api/candidates/monitor", mon_req)
        self.assertEqual(mon_out["provider"], "sorftime")
        self.assertEqual(mon_out["results"][0]["price"], 29.9)

    def test_upstream_pushdown_free_harvest_br_site_facts_and_metrics(self):
        self.use_providers(xy=True, sf=False)
        # BR site allowed on Xiyou
        self.assertNotIn("BR", app.SORFTIME_ONLY_SITES)
        self.assertEqual(app.build_search_args({"site": "BR"}, 2)["country"], "BR")

        # Upstream filter pushdown + free internalCategoryTree & asinsTrends harvest
        orig_call = self.xy.call_tool
        def enriched_search(name, arguments, estimated_cost):
            res, entry = orig_call(name, arguments, estimated_cost)
            if name == "search_products":
                res["structuredContent"]["data"]["list"][0]["internalCategoryTree"] = {
                    "categoryId": "8888",
                    "categoryName": {"original": "Desk Organizers", "translated": "桌面收纳"},
                    "path": [{"categoryId": "8000", "categoryName": {"original": "Office", "translated": "办公"}}],
                }
                res["structuredContent"]["data"]["list"][0]["asinsTrends"] = {
                    "trends": [{"month": "2026-01", "orders": 420}, {"month": "2026-02", "orders": 510}]
                }
            return res, entry
        with patch.object(self.xy, "call_tool", side_effect=enriched_search):
            body = {"site": "US", "limit": 2, "reviews_max": 150, "fulfillment": "FBA",
                    "pushdown_exclude_terms": ["ceramic", "glass"]}
            req = self.confirm("/api/search", body)
            out = self.r("/api/search", req)
        self.assertEqual(out["job_status"], "done")
        search_call = next(c for c in self.xy.calls if c[0] == "search_products")
        self.assertEqual(search_call[1]["rangeFilters"]["ratings"], [{"max": 151}])
        self.assertEqual(search_call[1]["filters"]["fulfillmentTypes"], ["FBA"])
        self.assertEqual(search_call[1]["filters"]["title"], {"exclude": {"text": ["ceramic", "glass"]}})

        # Verify free category_cache harvest + resolve_name works without paid category-search
        with closing(app.db()) as conn:
            self.assertEqual(observations.resolve_name(conn, "US", "Desk Organizers"), "8888")
            facts = conn.execute("SELECT field, period FROM product_facts WHERE asin=?", (A,)).fetchall()
            fields = {r["field"] for r in facts}
            self.assertIn("price", fields)
            self.assertIn("asinsTrends", fields)
            self.assertIn("monthly_trend", fields)

        # Verify usage_metrics POST + GET
        self.assertEqual(self.r("/api/metrics/event", {"event_type": "page", "page": "search", "site": "US", "clicks": 2})["ok"], True)
        self.assertEqual(self.r("/api/metrics/event", {
            "event_type": "round", "page": "search", "site": "US",
            "credits_cost": 12, "points_cost": 5, "clicks": 4, "elapsed_ms": 15000, "candidate_count": 2,
            "unknown": False, "estimated": True
        })["ok"], True)
        summary = self.r("/api/metrics/summary?days=14")
        self.assertEqual(summary["rounds"], 1)
        self.assertEqual(summary["candidate_count"], 2)
        self.assertEqual(summary["credits_per_candidate"], 6.0)
        self.assertEqual(summary["points_per_candidate"], 2.5)
        self.assertEqual(summary["avg_clicks"], 4.0)
        self.assertEqual(summary["avg_elapsed_ms"], 15000.0)
        self.assertEqual(summary["estimated_rounds"], 1)
        self.assertEqual(summary["page_clicks"]["search"], 2)

    def test_backup_v4_to_v5_upgrade_downgrade_reject_and_startup_backup_gate(self):
        # 1. v4 -> v5 restore succeeds; v5 downgrade rejected when DB is older
        self.r("/api/candidates", {"asin": A, "site": "US", "title": "V4 Upgrade Item"})
        v5 = self.r("/api/backup")
        self.assertEqual(v5["schema_version"], 5)
        v4 = copy.deepcopy(v5)
        v4["schema_version"] = 4
        v4.pop("sha256")
        for tbl in ("product_facts", "usage_metrics"):
            v4["data"].pop(tbl)
            v4["manifest"].pop(tbl)
        for row in v4["data"]["paid_tasks"]:
            for col in ("owner_hash", "reconciled_balance", "cost_source"):
                row.pop(col, None)
        v4["sha256"] = backup.digest(v4)
        preview = self.r("/api/backup/import", {"backup": v4})
        self.assertEqual(preview["version"], 4)
        res = self.r("/api/backup/import", {"backup": v4, "confirm": True, "restore_token": preview["restore_token"]})
        self.assertTrue(res["ok"])

        with closing(app.db()) as conn, patch.object(storage, "SCHEMA_VERSION", 4):
            with self.assertRaises(ValueError):
                backup.validate(conn, v5)

        # 2. startup_backup: pre-upgrade when user_version < SCHEMA_VERSION, daily once per day
        bdir = app.BASE / "backups"
        if bdir.exists():
            for p in bdir.iterdir():
                p.unlink()
        with closing(app.db()) as conn:
            conn.execute("PRAGMA user_version=4")
        app.startup_backup()
        pre = list(bdir.glob("pre-upgrade-*.sqlite3"))
        self.assertEqual(len(pre), 1)
        with closing(app.db()) as conn:
            conn.execute("PRAGMA user_version=%d" % storage.SCHEMA_VERSION)
        app.startup_backup()
        daily = list(bdir.glob("daily-*.sqlite3"))
        self.assertEqual(len(daily), 1)
        mtime_first = daily[0].stat().st_mtime_ns
        app.startup_backup()
        self.assertEqual(len(list(bdir.glob("daily-*.sqlite3"))), 1)
        self.assertEqual(daily[0].stat().st_mtime_ns, mtime_first)


if __name__ == "__main__":
    unittest.main()
