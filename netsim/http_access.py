"""Access checks for APIs restricted to the local simulator."""


def local_access(handler, write=False):
    """Require loopback and an exact Host, with an exact Origin for browser requests."""
    host, port = handler.server.server_address[:2]
    if host != "127.0.0.1" or handler.client_address[0] != "127.0.0.1":
        return False
    hosts = handler.headers.get_all("Host") or []
    if len(hosts) != 1 or hosts[0] not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
        return False
    origins = handler.headers.get_all("Origin") or []
    return origins == ["http://" + hosts[0]] if write or origins else True
