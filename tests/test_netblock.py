import socket

import pytest

from tests import netblock


def test_install_blocks_outside_hosts_but_allows_loopback_and_unix(monkeypatch, tmp_path):
    netblock.install(monkeypatch)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(netblock.NetworkBlocked):
            s.connect(("93.184.216.34", 80))
        with pytest.raises(netblock.NetworkBlocked):
            s.connect(("example.com", 80))
        with pytest.raises(netblock.NetworkBlocked):
            socket.getaddrinfo("example.com", 443)
        with pytest.raises(netblock.NetworkBlocked):
            socket.create_connection(("example.com", 443), timeout=1)
        # loopback is not blocked by us: a closed port gives a plain connection error
        s.settimeout(1)
        with pytest.raises(OSError) as e:
            s.connect(("127.0.0.1", 1))
        assert not isinstance(e.value, netblock.NetworkBlocked)
    finally:
        s.close()
    assert socket.getaddrinfo("localhost", 80)
    u = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        with pytest.raises(OSError) as e:
            u.connect(str(tmp_path / "none.sock"))
        assert not isinstance(e.value, netblock.NetworkBlocked)
    finally:
        u.close()
