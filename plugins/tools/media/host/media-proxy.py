#!/usr/bin/env python3
"""The media player's local HLS proxy (role Media player, user unit yashome-media-proxy): mpv asks it, it asks the site.

    GET /p/<headers>/<scheme>/<host>/<path>   -> <scheme>://<host>/<path>
<headers> is base64url JSON {name: value} (a site's Referer, Origin, User-Agent): sent with every request of that stream,
so the addresses relative to a playlist go through here too; absolute addresses inside a playlist are rewritten to come
here as well. Why: some streaming sites' servers drop a connection or hang now and then and redirect each request to
another server; mpv (ffmpeg) does not retry, this does (short timeouts, a new redirect each try), remembers the server
that answered and fetches the next segments of a playlist ahead. With curl_cffi (installed beside it in its venv) it
looks like a browser; without it, plain urllib. Listens on 127.0.0.1 only; nothing is kept on disk."""
import base64
import json
import re
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urljoin, urlsplit

TRIES = 8
AHEAD = 4
CACHE_MAX = 24                      # segments kept (a few MB each)
BODY_MAX = 64 * 1024 * 1024
CONNECT_S, READ_S = 4, 10
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:132.0) Gecko/20100101 Firefox/132.0"
HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,40}$")
SEG_LINE = re.compile(r"^[^#\s].*$", re.M)
URI_ATTR = re.compile(r'URI="([^"]+)"')


def encode_headers(headers: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(headers or {}, separators=(",", ":")).encode()).decode().rstrip("=") or "e30"


def decode_headers(h: str) -> dict:
    try:
        d = json.loads(base64.urlsafe_b64decode(h + "=" * (-len(h) % 4)))
    except ValueError:
        return {}
    if not isinstance(d, dict):
        return {}
    return {k: v for k, v in list(d.items())[:10] if isinstance(k, str) and HEADER_RE.match(k) and isinstance(v, str)
            and len(v) <= 4000 and not re.search(r"[\x00-\x1f]", v)}


def split(path: str):
    """/p/<h>/<scheme>/<rest> -> (headers, upstream url, the proxy prefix of that stream) or None."""
    m = re.match(r"^/p/([A-Za-z0-9_-]{1,8000})/(https?)/(.+)$", path)
    if not m:
        return None
    return decode_headers(m.group(1)), f"{m.group(2)}://{m.group(3)}", f"/p/{m.group(1)}/"


def to_proxy(prefix: str, url: str) -> str:
    scheme, rest = url.split("://", 1)
    return f"{prefix}{scheme}/{quote(rest, safe='/:?&=%@+,;~!$*()[]')}"


def rewrite_playlist(text: str, base: str, prefix: str) -> tuple:
    """Every address of a playlist through the proxy (relative ones made absolute first); the segments in order."""
    order = []

    def one(u):
        u = u.strip()
        absu = urljoin(base, u)
        if not absu.startswith(("http://", "https://")):
            return u
        p = to_proxy(prefix, absu)
        order.append(p)
        return p
    out = SEG_LINE.sub(lambda m: one(m.group(0)), text)
    out = URI_ATTR.sub(lambda m: 'URI="%s"' % to_proxy(prefix, urljoin(base, m.group(1))), out)
    return out, order


class Upstream:
    """Fetching with retries; the server that answered last is tried first (every other try a fresh redirect)."""

    def __init__(self):
        self.edge, self.tl = {}, threading.local()

    def _session(self):
        if not hasattr(self.tl, "s"):
            try:
                from curl_cffi import requests as cr
                self.tl.s = ("cffi", cr.Session(impersonate="firefox"))
            except ImportError:
                self.tl.s = ("urllib", None)
        return self.tl.s

    def _get(self, url, headers):
        kind, s = self._session()
        if kind == "cffi":
            r = s.get(url, headers=headers, timeout=(CONNECT_S, READ_S), allow_redirects=True)
            return r.status_code, r.headers.get("Content-Type", ""), r.content[:BODY_MAX], r.url
        import urllib.request
        import urllib.error
        req = urllib.request.Request(url, headers={"User-Agent": UA, **headers})
        try:
            with urllib.request.urlopen(req, timeout=CONNECT_S + READ_S) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read(BODY_MAX), r.geturl()
        except urllib.error.HTTPError as e:
            return e.code, "", b"", url

    def fetch(self, url, headers):
        host = urlsplit(url).netloc
        err = "no answer"
        for i in range(TRIES):
            e = self.edge.get(host)
            u = url.replace(host, e, 1) if e and i % 2 == 0 else url
            try:
                code, ctype, body, final = self._get(u, headers)
                if code == 200:
                    fin = urlsplit(final).netloc
                    if fin and fin != host:
                        self.edge[host] = fin
                    return 200, ctype, body, final
                if code in (401, 403, 404, 410):
                    return code, ctype, b"", final
                err = f"HTTP {code}"
            except Exception as ex:       # noqa: BLE001 - a flaky server: try again
                err = type(ex).__name__
                self.tl.__dict__.pop("s", None)
                if u != url:
                    self.edge.pop(host, None)
            print(f"retry {i + 1} {urlsplit(u).netloc}: {err}", flush=True)
            time.sleep(0.3)
        raise OSError(err)


class Proxy:
    def __init__(self, up=None):
        self.up = up or Upstream()
        self.cache, self.inflight, self.next = OrderedDict(), {}, {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(3)

    def get(self, path):
        """(status, content type, body) of /p/... ; playlists rewritten, segments cached and fetched ahead."""
        parts = split(path)
        if not parts:
            return 404, "text/plain", b"not a proxied address"
        headers, url, prefix = parts
        with self.lock:
            hit = self.cache.get(path)
            if hit:
                self.cache.move_to_end(path)
            ev = None if hit else self.inflight.get(path)
            mine = not hit and ev is None
            if mine:
                ev = self.inflight[path] = threading.Event()
        if hit:
            self._ahead(path)
            return hit
        if not mine:
            ev.wait(120)
            with self.lock:
                if path in self.cache:
                    return self.cache[path]
        try:
            code, ctype, body, final = self.up.fetch(url, headers)
            if code == 200 and (".m3u8" in url.split("?")[0] or "mpegurl" in ctype.lower() or body[:7] == b"#EXTM3U"):
                text, order = rewrite_playlist(body.decode("utf-8", "replace"), final, prefix)
                with self.lock:
                    for a, b in zip(order, order[1:] + [None]):
                        self.next[a] = b
                    while len(self.next) > 20000:
                        self.next.pop(next(iter(self.next)))
                return 200, "application/vnd.apple.mpegurl", text.encode()
            res = (code, ctype or "application/octet-stream", body)
            if code == 200:
                with self.lock:
                    self.cache[path] = res
                    while len(self.cache) > CACHE_MAX:
                        self.cache.popitem(last=False)
            return res
        finally:
            if mine:
                with self.lock:
                    self.inflight.pop(path, None)
                ev.set()
                self._ahead(path)

    def _ahead(self, path):
        with self.lock:
            nxt, todo = self.next.get(path), []
            while nxt and len(todo) < AHEAD:
                if nxt not in self.cache and nxt not in self.inflight:
                    todo.append(nxt)
                nxt = self.next.get(nxt)
        for p in todo:
            self.pool.submit(self._quiet, p)

    def _quiet(self, p):
        try:
            self.get(p)
        except OSError:
            pass


def serve(port: int):
    proxy = Proxy()

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            try:
                code, ctype, body = proxy.get(self.path)
            except OSError as e:
                print(f"failed {self.path[-60:]}: {e}", flush=True)
                code, ctype, body = 502, "text/plain", b"the stream's server does not answer"
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    class S(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass

    S(("127.0.0.1", port), H).serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8767)
