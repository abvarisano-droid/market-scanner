"""Opt-in network block for pytest (VERIFY_BLOCK_NETWORK=1, see tests/conftest.py and scripts/verify.sh).

Only loopback hosts and unix sockets may be used; any other connect or DNS lookup raises NetworkBlocked."""
import socket

LOOPBACK = {"localhost", "127.0.0.1", "::1", ""}


class NetworkBlocked(OSError):
    pass


def _check(host):
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host is not None and str(host) not in LOOPBACK and not str(host).startswith("127."):
        raise NetworkBlocked(f"network blocked by VERIFY_BLOCK_NETWORK: {host}")


def install(monkeypatch):
    real_connect, real_connect_ex, real_gai = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def guard_addr(sock, address):
        if sock.family != getattr(socket, "AF_UNIX", None):
            _check(address[0])

    def connect(self, address):
        guard_addr(self, address)
        return real_connect(self, address)

    def connect_ex(self, address):
        guard_addr(self, address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *a, **k):
        _check(host)
        return real_gai(host, *a, **k)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
