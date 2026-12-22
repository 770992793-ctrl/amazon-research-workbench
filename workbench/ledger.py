"""Active paid-query ledger. One local writer; SQLite is the durable arbiter.

An estimate limits dispatch, not the supplier's final charge. Never retry a
dispatched request after a transport ambiguity, even on an alternate token.
"""
import hashlib
import json
import math
import re
import secrets
import threading
import time
from contextlib import closing

from . import validation as valid


def digest(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def cost(payload):
    """Use one authoritative receipt. Never add both an invoice and its lines."""
    def total(row):
        value = row.get("cost_credits") if isinstance(row, dict) else None
        if isinstance(value, bool):
            return None
        try:
            number = float(value)
            if math.isfinite(number) and 0 <= number <= 1e12:
                return number
        except (ValueError, TypeError, OverflowError):
            pass
        return None

    if isinstance(payload, dict):
        for row in [payload] + [payload.get(k) for k in ("data","result","meta","summary")]:
            value = total(row)
            if value is not None:
                return value
    if isinstance(payload, list) and payload:
        amounts = [total(row) for row in payload]
        if None not in amounts:
            return round(math.fsum(amounts), 8)
    return None


class LedgerError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


class MCPError(Exception):
    pass


class PrecheckError(MCPError):
    """Failed before dispatch. The user may retry the original quote."""


class BatchRejected(MCPError):
    """Explicit parameter rejection before execution. Never use for transport errors."""


class Meter:
    """Serial dispatch for a single job; cancellation stops future calls only."""
    def __init__(self, provider, budget, unwrap):
        self.provider = provider
        self.budget = budget
        self.unwrap = unwrap
        self.cancel = threading.Event()
        self.used = 0
        self.charges = []
        self.stopped = ""
        self.current = ""
        self.source = "xydc"
        self.audit_balance_delta = None
        self.price_version = ""
        self.high_cost_tool = None
        self.session = None
        self.estimated = False
        self.observer = None
        self.precheck_error = False
        self.entries = []

    def list_tools(self, **kw):
        return self.provider.list_tools(**kw)

    def subtotal(self, offset=0):
        part = self.charges[offset:]
        return None if None in part else round(math.fsum(part), 8)

    def call_tool(self, name, arguments, estimated_cost):
        amount = valid.number(estimated_cost, "调用预估", minimum=.01, required=True)
        if self.cancel.is_set():
            self.stopped = "已取消未派发项，已发出的调用不可撤回"
        if self.stopped:
            raise LedgerError(self.stopped)
        if self.used + amount > self.budget:
            raise LedgerError("预估将超出已确认预算，已跳过")
        if name in ("patent_search_from_image","patent_request"):
            if self.high_cost_tool != name or self.used or self.budget != amount:
                raise LedgerError("高价专利仅限二次授权的单次调用")
            self.high_cost_tool = None
        self.used += amount
        self.current = name
        try:
            result, entry = self.provider.call_tool(name, arguments, estimated_cost=amount)
            if self.source == "sorftime":
                # Only a trusted per-call receipt, never a shared balance or a field in tool text.
                trusted = valid.number(entry.get("trusted_delta"), "回执点数")
                if trusted is None:
                    self.estimated = True
                else:
                    trusted = valid.number(trusted,"回执点数",minimum=0)
                actual = amount if trusted is None else trusted
            else:
                actual = cost(self.unwrap(result))
            self.charges.append(actual)
            if entry not in self.entries:
                self.entries.append(entry)
            if actual is None:
                self.stopped = "上游未回报扣费，已停止后续调用，请核对上游账单"
            if actual is not None and actual > amount:
                self.used += actual-amount
                self.stopped = "单项回报高于预估，已停止后续调用，请核对上游账单"
            if self.observer:
                self.observer(name, arguments, result)
            return result, entry
        except (PrecheckError, BatchRejected):
            self.precheck_error = True
            self.used -= amount
            raise
        except Exception:
            self.charges.append(None)
            self.stopped = "上游请求失败或扣费不明，已停止后续调用，请核对上游账单"
            raise
        finally:
            self.current = ""


class Ledger:
    def __init__(self, db, lock, now, cap, unwrap):
        self.db, self.lock, self.now, self.cap, self.unwrap = db, lock, now, cap, unwrap
        self.caps = cap if isinstance(cap,dict) else {"xydc":cap,"sorftime":500}
        with self.lock:
            self.quotes = {}
        self.running = {}
        self.jobs_lock = threading.Lock()

    def clear_quotes(self):
        with self.lock:
            self.quotes.clear()

    @staticmethod
    def _scope(session, path, body, source, version):
        fields = {k: v for k, v in body.items()
                  if k not in {"confirm", "confirm_token", "request_id", "max_credits","max_points"}}
        return digest([source, version, session, path, fields])

    def quote(self, session, path, body, response, source="xydc", version=""):
        estimate = valid.number(response.get("estimated_cost_num"), "预估用量", minimum=.01, required=True)
        cap = self.caps[source]
        if estimate > cap:
            raise LedgerError(f"{source} 预计 {estimate:g}，超过单次上限 {cap}，请减少查询量", 400)
        with self.lock:
            clock = time.monotonic()
            self.quotes = {t: q for t, q in self.quotes.items() if q[0] > clock}
            if len(self.quotes) >= 256:
                self.quotes.pop(next(iter(self.quotes)))
            token = secrets.token_urlsafe(32)
            scope = self._scope(session,path,body,source,version)
            self.quotes[token] = (clock+300, scope, estimate, response["confirm_token"])
        return {**response, "confirm_token": token, "expires_seconds": 300}

    def replay(self, session, path, body, source=None, version="", only=False):
        rid = body.get("request_id")
        if not isinstance(rid, str) or not re.fullmatch(r"[-_a-zA-Z0-9]{8,96}", rid):
            raise LedgerError("请刷新页面后重新确认查询编号", 400)
        with closing(self.db()) as conn:
            row = conn.execute("SELECT * FROM paid_tasks WHERE request_id=?", (rid,)).fetchone()
        if not row:
            if only:
                raise LedgerError("未查到原任务，未发送付费请求，请核对后再决定是否放弃恢复")
            return None
        if row["kind"] != path:
            raise LedgerError("查询编号对应另一份请求，未派发")
        if row["owner_hash"] != digest(session):
            raise LedgerError("不能访问其他会话或不同操作的任务",403)
        if not only and row["params_hash"] != digest([source, version, path, body]):
            raise LedgerError("查询编号对应另一份请求，未派发")
        if row["status"] == "running":
            raise LedgerError("原请求正在执行，不会自动重试")
        stored = valid.strict_loads(row["result_json"])
        if (not isinstance(stored, dict) or not stored or stored.get("_truncated")
                or (row["status"] in ("failed","unknown") and not only)):
            raise LedgerError("旧结果不完整或扣费不明，已阻止重复付费")
        stored.pop("actual_cost_num", None)
        return {**stored, "cached": True, "replayed": True,
                "original_actual_cost": row["actual_cost"], "actual_cost": 0,
                "message": "已返回原结果，本次未重复扣费"}

    def claim(self, session, path, body, provider, source="xydc", version=""):
        return self._validate(session,path,body,provider,source,version,None)

    def preflight(self, session, path, body, provider, source, version, preview):
        return self._validate(session,path,body,provider,source,version,preview)

    def _validate(self, session, path, body, provider, source, version, preview):
        rid = body.get("request_id")
        if not isinstance(rid, str) or not re.fullmatch(r"[-_a-zA-Z0-9]{8,96}", rid):
            raise LedgerError("请刷新页面后重新确认查询编号", 400)
        # Keep the original external token in the digest; a new quote is not a retry.
        fingerprint = digest([source, version, path, body])
        with self.lock, closing(self.db()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM paid_tasks WHERE request_id=?", (rid,)).fetchone()
            if row:
                return None, self.replay(session,path,body,source,version)
            token = body.get("confirm_token")
            quote = self.quotes.get(token) if isinstance(token, str) else None
            if not quote or quote[0] < time.monotonic() or quote[1] != self._scope(session, path, body, source, version):
                raise LedgerError("报价已失效或参数变化，请重新查询确认")
            if provider is None:
                raise LedgerError("已切换到演示模式，未执行")
            _, _, estimate, internal = quote
            credits = body.get("max_credits")
            budget = valid.number(estimate if credits is None else credits, "本次预算", .01, self.caps[source], required=True)
            if source=="sorftime" and body.get("max_points") is not None:
                budget = min(budget,valid.number(body["max_points"],"点数预算",.01,self.caps[source],required=True))
            if estimate > budget:
                raise LedgerError("预算低于报价，未执行；请调整筛选条件", 400)
            if preview is not None:
                if not preview.get("needs_confirmation") or preview.get("confirm_token")!=internal or preview.get("estimated_cost_num")!=estimate:
                    raise LedgerError("报价已变化，请重新确认")
                return estimate, None
            conn.execute("INSERT INTO paid_tasks(request_id,kind,params_hash,status,estimated_cost,"
                         "actual_cost,result_json,created_at,provider,billing_unit,price_version,owner_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (rid, path, fingerprint, "running", estimate, None, "{}", self.now(),
                          source, "points" if source=="sorftime" else "credits",version,digest(session)))
            del self.quotes[token]
        body.update(confirm_token=internal, max_credits=estimate)
        meter = Meter(provider, estimate, self.unwrap)
        meter.session = session
        meter.original_quote = (token,quote)
        meter.source = source
        meter.price_version = version
        if source=="sorftime" and path=="/api/compliance/patent-search" and body.get("high_cost_ack") is True:
            meter.high_cost_tool = {"image":"patent_search_from_image","detail":"patent_request"}.get(body.get("mode"))
        with self.jobs_lock:
            self.running[rid] = meter
        return meter, None

    def unclaim(self, rid, meter):
        """Only used when all attempts provably failed before any charge."""
        if meter.charges or meter.used or not meter.precheck_error:
            raise LedgerError("无法撤销已派发任务")
        with self.lock, closing(self.db()) as conn, conn:
            conn.execute("DELETE FROM paid_tasks WHERE request_id=? AND status='running'", (rid,))
            token,quote=meter.original_quote
            self.quotes[token]=quote
        with self.jobs_lock:
            self.running.pop(rid,None)

    def finish(self, rid, meter, result, status):
        result = {**result, "actual_cost": meter.subtotal(), "request_id": rid}
        source = "estimated" if meter.estimated else "receipt"
        if result["actual_cost"] is None:
            source = ""
        if meter.source=="sorftime":
            result.update(cost_source=source or "estimated",estimated_cost_num=meter.budget,
                          provider="sorftime",billing_unit="points",price_version=meter.price_version,
                          audit_balance_delta=meter.audit_balance_delta)
        if meter.cancel.is_set() and meter.stopped:
            result["cancelled"] = True
        if meter.stopped or result["actual_cost"] is None:
            result["billing_note"] = meter.stopped or "上游未完整回报费用；请核对上游账单"
        errors = result.get("errors") or result.get("failed") or result.get("warnings")
        state = ("failed" if status >= 400 else "unknown" if result["actual_cost"] is None else "cancelled" if result.get("cancelled")
                 else "partial" if errors or meter.stopped else "done")
        result["job_status"] = state
        try:
            with self.lock, closing(self.db()) as conn, conn:
                updated = conn.execute("UPDATE paid_tasks SET status=?,actual_cost=?,audit_balance_delta=?,cost_source=?,result_json=? "
                                       "WHERE request_id=? AND status='running'",
                                       (state, result["actual_cost"], meter.audit_balance_delta, source, json.dumps(result, ensure_ascii=False,
                                        allow_nan=False, separators=(",", ":")), rid))
                if updated.rowcount != 1:
                    raise LedgerError("账本写入异常，请勿重复提交，请先核对费用")
        finally:
            with self.jobs_lock:
                self.running.pop(rid, None)
        return result

    def cancel(self, session, rid):
        with self.jobs_lock:
            meter = self.running.get(rid)
            if not meter:
                raise LedgerError("任务已结束或不存在")
            if meter.session != session:
                raise LedgerError("仅发起任务的会话可以取消",403)
            meter.cancel.set()

    def jobs(self,extended=False):
        extra = ",provider,billing_unit,price_version,audit_balance_delta,cost_source,reconciled_balance" if extended else ""
        with closing(self.db()) as conn:
            rows = [dict(r) for r in conn.execute("SELECT request_id AS id,kind,status,estimated_cost,"
                     f"actual_cost,created_at{extra} FROM paid_tasks ORDER BY created_at DESC,rowid DESC LIMIT 50")]
        with self.jobs_lock:
            for row in rows:
                meter = self.running.get(row["id"])
                if meter:
                    row.update(completed=len(meter.charges), current=meter.current,
                               cancelling=meter.cancel.is_set())
        return rows
