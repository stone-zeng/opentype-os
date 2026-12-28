"""Compile an exact, case-insensitive routing table for the offline pages."""

from typing import TYPE_CHECKING

from fontTools.otlLib.builder import buildLigatureSubstSubtable

if TYPE_CHECKING:
    from src.display.browser import Browser
    from src.display.framebuffer import Framebuffer

SITES = {
    "google": ("google.com",),
    "github": ("github.com", "github.com/stone-zeng/opentype-os"),
    "wikipedia": ("wikipedia.org", "wiki.org"),
    "example": ("example.com",),
    "deepseek": ("deepseek.com", "chat.deepseek.com"),
    "youtube": ("youtube.com", "youtu.be"),
    "x": ("x.com",),
    "chatgpt": ("chatgpt.com",),
}
ABOUT = ("blank", "help", "os")
INLINE = {"html": "", "embed": "html:", "data": "data:text/html,"}
ALIASES = {"twitter.com": "moved", "chat.openai.com": "openai", "openai.com": "openai"}
SPECIAL = {
    "google.com/teapot": "teapot",
    "github.com/admin": "forbidden",
    "teapot": "teapot",
    "admin": "forbidden",
}


def upgrade(path: str) -> str:
    return "https." + path.replace("/", ".")


LOCATIONS = {
    "moved": "x.com",
    "openai": "chatgpt.com",
    **{upgrade(path): path for paths in SITES.values() for path in paths},
}
PAGES = {
    **dict.fromkeys((*SITES, *ABOUT, *INLINE, "file"), 200),
    **dict.fromkeys(LOCATIONS, 302),
    "moved": 301,
    "bad": 400,
    "forbidden": 403,
    "directory": 403,
    "missing": 404,
    "absent": 404,
    "teapot": 418,
}


def routes() -> dict[str, str]:
    # Compile spelling variants into the same lookup as the canonical route.
    # Neither case-folding nor normalization modifies the display bytes.
    sites = {path: key for key, paths in SITES.items() for path in paths}
    table: dict[str, str] = dict.fromkeys(("", "http://", "https://", "file://", "file:///"), "bad")
    for path, page in (sites | ALIASES | SPECIAL).items():
        for scheme in ("", "https://", "http://"):
            target = upgrade(path) if scheme == "http://" and path in sites else page
            for www in ("", "www."):
                for slash in ("", "/"):
                    table[scheme + www + path + slash] = target
    for name in ABOUT:
        for slash in ("", "/"):
            table["about:" + name + slash] = name
    return table


def route(web: Browser, video: Framebuffer) -> None:
    c, start, end = video.cpu, web.request, web.end
    lane = video.transfer[2]
    lower = {n: lane[ord(chr(n).lower())] for n in web.data}
    c.multi({g: [web.data[n], lower[n]] for n, g in web.fresh.items()})

    def key(text: str) -> tuple[str, ...]:
        return (start, *(lower[ord(ch)] for ch in text))

    # LigatureSubst Format 1 is longest-first. The sentinel anchors every
    # site and path at both ends. Only mode prefixes may take an arbitrary
    # tail, and their shorter matches cannot shadow a complete route.
    matches: dict[tuple[str, ...], str] = {
        (*key(url), end): web.results[page] for url, page in routes().items()
    }
    for page, prefix in INLINE.items():
        matches[key(prefix or "<")] = web.results[page]
    for scheme in ("https://", "http://", "file://", "about:"):
        matches[key(scheme)] = web.results["missing"]
    c.a.add([buildLigatureSubstSubtable(matches)], c.vis(start, end, lower))

    # Unrecognized schemes have a colon before the first slash. Unknown
    # hosts and paths are 404s. The blitter clears unused routing bytes.
    colon, slash = lower[ord(":")], lower[ord("/")]
    c.a.add(
        [
            c.a.rule(start, c.const(start, web.results["bad"]), ahead=[colon]),
            c.a.rule(start, c.const(start, web.results["missing"])),
        ],
        c.vis(start, colon, slash, end),
    )
