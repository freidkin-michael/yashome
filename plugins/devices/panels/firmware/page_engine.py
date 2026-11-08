"""Pages: one engine for every panel (Michael 07.11: "a common mechanism for the tabs, not one per panel").

Every renderer that draws pages - the ESP canvas screens (gen.py) and the Android view (view.html) - takes its page rules
from here: how many pages, when the first one comes back, what a swipe is, what a page name may be. A panel kind says
only WHETHER its renderer draws pages (draws_pages); nothing here is per board, so a new screen gets pages as they are.
The server checks a layout's pages with clean() and on_pages(), and hands RULES to the builder and to view.html
(GET /api/panels/hw, a layout's page_rules). Pure Python, no house import: gen.py runs on its own too.
"""
import re

RULES = {
    "max": 3,               # pages on any panel whose renderer draws them
    "idle_ms": 120000,      # 2+ pages: this long without a touch brings the first page back
    "swipe_part": 8,        # a swipe goes at least 1/swipe_part of the screen's width across...
    "swipe_ratio": 2,       # ...and swipe_ratio times as far across as up or down...
    "swipe_ms": 1000,       # ...within this long (Android; LVGL's gesture is one per touch)
    "swipe_px_max": 255,    # LVGL takes a gesture distance of at most 255 px
    "swipe_wrap": True,     # past the last page a swipe goes to the first and back (Michael 07.11); 2 pages: both toggle
    "name_max": 16,         # characters of a page name
}
PAGE_ID = re.compile(r"[A-Za-z0-9_-]{1,16}")
KINDS = {"canvas": True, "android": True, "list": False}   # does that kind's renderer draw pages


class PageError(ValueError):
    """A layout's pages are refused: the text says why (the server answers 400 with it)."""


def draws_pages(kind: str) -> bool:
    return KINDS.get(kind, False)


def pages_max(kind: str) -> int:
    """How many pages a panel of that kind takes: RULES["max"] where its renderer draws them, else 1."""
    return RULES["max"] if draws_pages(kind) else 1


def swipe_px(w: int) -> int:
    """How far a finger goes across a screen w wide to turn the page."""
    return min(RULES["swipe_px_max"], w // RULES["swipe_part"])


def swipe_to(n: int, step: int, count: int):
    """The page (1-based) a swipe from page n goes to: step +1 the next, -1 the one before; past an end the other end when
    RULES["swipe_wrap"], else None. One page: None."""
    if count < 2:
        return None
    to = n + step
    if RULES["swipe_wrap"]:
        return (to - 1) % count + 1
    return to if 1 <= to <= count else None


def clean(pages: list, kind: str, esp_letters=None) -> list:
    """The [{id, name}] of a request, checked, names trimmed. esp_letters: the ESP font's letters (a regex): on an ESP
    screen a name with a letter it has not would fail the build, and ESPHome would put its own value in a $."""
    most = pages_max(kind)
    if len(pages) > most:
        raise PageError(f"this panel takes at most {most} page(s)")
    out = []
    for p in pages:
        pid, pname = (p.get("id"), p.get("name")) if isinstance(p, dict) else (None, None)
        if not (isinstance(pid, str) and PAGE_ID.fullmatch(pid)):
            raise PageError("page id: 1-16 latin letters, digits, - or _")
        pname = pname.strip() if isinstance(pname, str) else ""
        if not 0 < len(pname) <= RULES["name_max"] or not pname.isprintable():
            raise PageError(f"page name: 1-{RULES['name_max']} printable characters")
        if esp_letters is not None:
            if "$" in pname:
                raise PageError("page name: no $ on an ESP screen")
            if not esp_letters.fullmatch(pname):
                raise PageError("page name: a letter the ESP screen's font does not have")
        out.append({"id": pid, "name": pname})
    if len({p["id"] for p in out}) != len(out) or len({p["name"].casefold() for p in out}) != len(out):
        raise PageError("page id or name duplicated")
    return out


def on_pages(widgets: list, pages: list) -> list:
    """Every widget's `page` is one of pages (none = the first page), or refused: a widget is never dropped or moved here.
    Fewer than 2 pages are stored as no pages, so such a panel's layout and firmware stay what they were: `page` goes."""
    ids = {p["id"] for p in pages}
    for w in widgets:
        if "page" in w and not (isinstance(w["page"], str) and w["page"] in ids):
            raise PageError(f"widget {w.get('id')}: page is not on this panel")
    if len(pages) > 1:
        return widgets
    return [{k: v for k, v in w.items() if k != "page"} for w in widgets]
