"""Coalesce pending jobs by source. Balance snapshots are not per-call receipts."""
import logging
import os
import threading
from contextlib import closing

from .validation import number

LOG = logging.getLogger("workbench")


class Reconciler:
    def __init__(self, db, db_lock):
        self.db, self.db_lock = db, db_lock
        self.delay = number(os.getenv("WORKBENCH_RECONCILE_SECONDS","300"),"对账延时",0,86400,required=True)
        self.closed = False
        self.lock = threading.Lock()
        self.pending = {}
        self.timers = {}
        self.balances = {}

    def schedule(self, rid, meter):
        source = meter.source
        with self.lock:
            if self.closed or not meter.charges:
                return
            group = self.pending.setdefault(source,{})
            if source=="sorftime":
                key = getattr(meter.provider,"key",None)
                group.setdefault(key,(meter.provider,None,[]))[2].append(rid)
            else:
                entries = meter.entries or meter.provider.entries()[:1]
                for entry in entries:
                    group.setdefault(entry.get("token",entry["label"]),(meter.provider,entry,[]))[2].append(rid)
            if source not in self.timers:
                timer = threading.Timer(self.delay,self.run,(source,))
                timer.daemon = True
                self.timers[source] = timer
                timer.start()

    def run(self, source):
        with self.lock:
            groups = self.pending.pop(source,{})
            self.timers.pop(source,None)
        totals, failed = {}, set()
        for provider,entry,ids in groups.values():
            if self.closed:
                return
            try:
                raw = provider.balance() if source=="sorftime" else provider.check_quota(entry)["remaining"]
                balance = number(raw,"对账余额",required=True)
                for rid in ids:
                    totals[rid] = totals.get(rid,0)+balance
            except Exception:
                failed.update(ids)
                LOG.warning("%s 免费对账未取得余额",source)
        if totals:
            try:
                with self.db_lock:
                    if self.closed:
                        return
                    with closing(self.db()) as conn, conn:
                        for rid,value in totals.items():
                            if rid not in failed:
                                self.balances[source] = value
                                conn.execute("UPDATE paid_tasks SET reconciled_balance=? WHERE request_id=? AND provider=?",
                                             (value,rid,source))
            except Exception:
                LOG.warning("%s 对账写入失败",source)

    def close(self):
        with self.lock:
            self.closed = True
            for timer in self.timers.values():
                timer.cancel()
            self.pending.clear()
            self.timers.clear()
