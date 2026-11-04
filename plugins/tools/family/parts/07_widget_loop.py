def _widget_loop():
    while True:
        try:
            _widget_tick()
        except Exception as e:                                  # noqa: BLE001 - logged, the loop goes on
            core.log.warning(f"[family] widget state: {type(e).__name__}: {e}")
        time.sleep(WIDGET_TICK_S)


core.STARTUP_TASKS.append(_widget_loop)


def _server_url_warning() -> str:
    """A house with Firebase whose address for the phones is a LAN or VPN one: the tickle wakes the phone anywhere, but its pull then fails
    away from home (the phone shows no connection). Empty when the address is reachable from outside."""
    host = urllib.parse.urlparse(server_url()).hostname or ""
    try:
        a = ipaddress.ip_address(host)
        private = not a.is_global                  # a LAN, a VPN, loopback, link-local
    except ValueError:
        private = bool(host) and (host.endswith((".local", ".lan", ".internal", ".home.arpa")) or "." not in host)
    if CLOUD and server_url() and private:
        return f"the address for the phones ({host}) is not reachable from outside the house network: away from home they cannot pull (widgets, updates)"
    return ""


def _warn_server_url():
    w = _server_url_warning()
    if w:
        core.log.warning(f"[family] {w}")


core.STARTUP_TASKS.append(_warn_server_url)


