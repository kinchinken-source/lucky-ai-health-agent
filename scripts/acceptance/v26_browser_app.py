"""Loopback-only synthetic real application; shares the V2.6 request ledger."""
import os
from scripts.acceptance.v26_live_support import build
app,ledger,accounting=build(os.environ['LUCKY26_ROOT'],os.environ['LUCKY26_CASE'])
