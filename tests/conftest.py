import http.server
import os

import pytest

# A page opens about 15 files at once. The default queue of 5 drops some on a busy machine, and the page never draws.
http.server.ThreadingHTTPServer.request_queue_size = 64


@pytest.fixture(autouse=True)
def _block_network(monkeypatch):
    """Opt in with VERIFY_BLOCK_NETWORK=1: only loopback and unix sockets work (tests/netblock.py)."""
    if os.environ.get("VERIFY_BLOCK_NETWORK") == "1":
        from tests import netblock
        netblock.install(monkeypatch)


@pytest.fixture(autouse=True)
def _isolated_yahoo(monkeypatch, tmp_path_factory):
    """Tests fake Yahoo, so they skip the 0.25s call pacing (tests of the pacer pass `interval=` themselves), and
    the fundamentals cache points at an empty temp folder so no test reads the real data/cache (where, say,
    info_A.json is Agilent) through the fresh-row or stale-row lookups. Tests may still point CACHE elsewhere."""
    from scanner import data
    monkeypatch.setattr(data, "CALL_INTERVAL", 0)
    monkeypatch.setattr(data, "CACHE", tmp_path_factory.mktemp("yahoo_cache"))
