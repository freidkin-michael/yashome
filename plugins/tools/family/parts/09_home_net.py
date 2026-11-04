# ---- presence: a phone with its live link open from the house network is at home ----------------
# Each paired phone gets the device person_<name> (home, event). The address is the socket's own:
# a proxy's or a VPN's address is not a home address (the house's network: BIND_ADDRESS's /24);
# the app also reports its Wi-Fi gateway, which counts when the house learned it (home_wifi.json).
_lan_seen: dict = {}           # uid -> when a live link from a home address was last open
_away_since: dict = {}         # uid -> when a report said "not the house network"; only a home report/pull clears it
_person_state: dict = {}       # uid -> home (bool) as last published
_person_devs: set = set()      # the person_<name> devices this plug-in registered
_started = time.time()


def _is_home_addr(host: str) -> bool:
    try:
        a = ipaddress.ip_address(host)
    except ValueError:
        return False
    a = getattr(a, "ipv4_mapped", None) or a
    return any(a in n for n in _home_nets() if n.version == a.version)


def _home_nets() -> list:
    """The house's network: BIND_ADDRESS's /24, else the /24 of the phones' address when it is a private IPv4 one;
    else none, and no address counts as home (a guessed range would take a friend's router for the house)."""
    if HOME_NETS:
        return HOME_NETS
    try:
        a = ipaddress.ip_address(urllib.parse.urlsplit(server_url()).hostname or "")
    except ValueError:
        return []
    return [ipaddress.ip_network(f"{a}/24", strict=False)] if a.version == 4 and a.is_private else []


_reported: dict = {}           # uid -> (gateway, ssid, wifi address) last reported, to log a change once
NET_HOME_MAX_S = 24 * 3600     # "home" drops on an away report or after this long without any contact; a home pull or report renews it
NET_FIELD_MAX = 64             # a network value from the phone is clipped to this many characters
_net_home: dict = {}           # uid -> [home?, when] from the app's last network report (kept over a restart)


def _net_file():
    return core.plugin_state("family") / "net_home.json"


def _net_save() -> None:
    try:
        core.atomic_json_dump(_net_file(), _net_home, indent=1)
    except OSError as e:
        core.log.warning(f"[family] network reports not saved: {e}")


def _net_load() -> None:
    try:
        for u, v in json.loads(_net_file().read_text(encoding="utf-8")).items():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], bool) and isinstance(v[1], (int, float)):
                _net_home[u] = v                                # a file of another shape is not believed
                if not v[0]:
                    _away_since[u] = v[1]                       # an away report survives a restart: the socket may not undo it
    except (OSError, ValueError, AttributeError):
        pass


_net_load()


def _clean_net(v) -> str:
    """A network value from the phone: text only, control characters dropped, at most NET_FIELD_MAX characters."""
    if not isinstance(v, str):
        return ""
    return "".join(c for c in v if c.isprintable())[:NET_FIELD_MAX].strip()


def _wifi_file():
    return core.plugin_state("family") / "home_wifi.json"


def _home_wifi() -> dict:
    """The house's Wi-Fi as the phones showed it: {"gateways": [...], "ssids": [...]} (learned, plugin-state/family/home_wifi.json)."""
    try:
        v = json.loads(_wifi_file().read_text(encoding="utf-8"))
        return {k: [str(x) for x in v.get(k) or [] if isinstance(x, str)][:8] for k in ("gateways", "ssids")}
    except (OSError, ValueError, AttributeError):
        return {"gateways": [], "ssids": []}


def _learn_wifi(gw: str, ssid: str) -> None:
    w, changed = _home_wifi(), False
    for k, v in (("gateways", gw), ("ssids", ssid)):
        if v and v not in w[k]:
            w[k] = (w[k] + [v])[-8:]
            changed = True
    if changed:
        try:
            core.atomic_json_dump(_wifi_file(), w, indent=1, ensure_ascii=False)
            core.log.info(f"[family] the house's Wi-Fi, as a phone at home shows it: gateways {w['gateways']} names {w['ssids']}")
        except OSError as e:
            core.log.warning(f"[family] home Wi-Fi not saved: {e}")


def _note_gateway(uid: str, gw, ssid=None, wifi_ip=None, ssid_known: bool = True) -> bool:
    """The app reports its Wi-Fi network's gateway, its OWN address on that network (a VPN's is skipped) and, with the location
    permission, the network's name. The phone is home when the address is in the house's network or the gateway is one the house
    learned (even when a VPN carries its live link) AND, once a name is learned, the NAME matches (a router elsewhere may have the same
    default address and subnet); a phone that may not read the name (ssid_known False) is judged by the address alone. A report from
    the house's network through a gateway the house knows (or the first one) teaches it that gateway, and the name when none is
    known yet; a report whose name did not match teaches nothing. The socket address is no help here: it is the reverse proxy's."""
    gw_s, ssid_s, ip_s = _clean_net(gw), _clean_net(ssid), _clean_net(wifi_ip)
    known = _home_wifi()
    addr_home = bool(ip_s) and _is_home_addr(ip_s)
    net_ok = addr_home or (bool(gw_s) and gw_s in known["gateways"])
    ok = net_ok and (not known["ssids"] or not ssid_known or ssid_s in known["ssids"])
    first_ssid = ssid_known and not known["ssids"]
    full_ok = ok and (not known["ssids"] or (ssid_known and ssid_s in known["ssids"]))
    if addr_home and full_ok and gw_s and (not known["gateways"] or gw_s in known["gateways"]):
        _learn_wifi(gw_s, ssid_s if first_ssid else "")       # a name is learned once; never from a report that failed it
    if _reported.get(uid) != (gw_s, ssid_s, ip_s):
        _reported[uid] = (gw_s, ssid_s, ip_s)
        core.log.info(f"[family] {uid} reports Wi-Fi gateway {gw_s!r} address {ip_s!r} ssid {ssid_s!r}: {'home' if ok else 'not the house network'}")
    if ok:
        _away_since.pop(uid, None)
        _lan_seen[uid] = time.time()
    else:
        _away_since[uid] = time.time()
        _lan_seen.pop(uid, None)                               # a positive away report: not home at once, no grace
    if (_net_home.get(uid) or [None])[0] != ok or time.time() - (_net_home.get(uid) or [0, 0])[1] > 600:
        _net_home[uid] = [ok, time.time()]                     # a state: home until a report says otherwise (a change is written at once)
        _net_save()
    return ok


