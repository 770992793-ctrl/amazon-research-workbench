# -*- coding: utf-8 -*-
"""Backend core for the local Amazon product-selection workbench.

Stdlib only, Python 3.9+.  Submodules:
  security   -- DPAPI/obfuscated token store, atomic writes, masking
  ledger     -- session quotes and persistent paid-query receipts
  storage    -- SQLite migrations, payloads, FTS5 search, backup, paging
  http_guard -- Host/Origin/CSRF session guard, body limits, CSV, gzip
"""
from . import http_guard, ledger, security, storage

from .version import APP_VERSION as __version__
__all__ = ["security", "ledger", "storage", "http_guard", "__version__"]
