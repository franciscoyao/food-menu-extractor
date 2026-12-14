"""Platform detection and unified fetch router.

Given any restaurant URL, detect_platform() returns the platform name and
the fetch_menu / fetch_via_cdp call is dispatched to the right extractor.
"""

from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Platform registry
# ---------------------------------------------------------------------------

PLATFORMS: dict[str, dict[str, Any]] = {
    "ubereats": {
        "name": "Uber Eats",
        "color": "#06c167",
        "badge": "UE",
        "domains": ("ubereats.com",),
    },
    "bolt": {
        "name": "Bolt Food",
        "color": "#34d399",
        "badge": "BF",
        "domains": ("food.bolt.eu", "bolt.food", "bolt.eu"),
    },
    "glovo": {
        "name": "Glovo",
        "color": "#fbbf24",
        "badge": "GL",
        "domains": ("glovoapp.com", "glovo.com"),
    },
}

# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def detect_platform(url: str) -> str:
    """Return the platform key ('ubereats', 'bolt', 'glovo') or 'unknown'."""
    if not url:
        return "unknown"
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        host = urlparse(url).netloc.lower().lstrip("www.")
    except Exception:
        host = url.lower()

    for platform_key, info in PLATFORMS.items():
        for domain in info["domains"]:
            if host == domain or host.endswith("." + domain):
                return platform_key

    # Keyword fallback
    url_lower = url.lower()
    if "ubereats" in url_lower:
        return "ubereats"
    if "bolt" in url_lower and ("food" in url_lower or "bolt.eu" in url_lower):
        return "bolt"
    if "glovo" in url_lower:
        return "glovo"

    return "unknown"


def platform_label(url: str) -> str:
    """Human-readable platform name for a URL."""
    key = detect_platform(url)
    return PLATFORMS.get(key, {}).get("name", "Unknown Platform")


# ---------------------------------------------------------------------------
# Unified fetch_menu
# ---------------------------------------------------------------------------

def fetch_menu(
    url: str,
    headed: bool = True,
    timeout_ms: int = 90_000,
    slow_mo: int = 0,
    profile: str | None = None,
    extra_args: list[str] | None = None,
    sides_mode: str = "auto",
    address: str = "",
    on_progress: Callable[[str, str, int], None] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Detect platform from URL and delegate to the right extractor."""
    platform = detect_platform(url)

    if platform == "ubereats":
        from ubereats_extractor.browser import fetch_menu as _fetch
    elif platform == "bolt":
        from bolt_extractor.browser import fetch_menu as _fetch
    elif platform == "glovo":
        from glovo_extractor.browser import fetch_menu as _fetch
    else:
        raise ValueError(
            f"Unrecognised platform for URL: {url}\n"
            "Supported: Uber Eats (ubereats.com), Bolt Food (food.bolt.eu), Glovo (glovoapp.com)"
        )

    return _fetch(
        url=url,
        headed=headed,
        timeout_ms=timeout_ms,
        slow_mo=slow_mo,
        profile=profile,
        extra_args=extra_args,
        sides_mode=sides_mode,
        address=address,
        on_progress=on_progress,
    )


def fetch_via_cdp(
    cdp_url: str,
    url: str,
    timeout_ms: int = 90_000,
    sides_mode: str = "auto",
    address: str = "",
    on_progress: Callable[[str, str, int], None] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Detect platform from URL and delegate CDP fetch to the right extractor."""
    platform = detect_platform(url)

    if platform == "ubereats":
        from ubereats_extractor.browser import fetch_via_cdp as _fetch
    elif platform == "bolt":
        from bolt_extractor.browser import fetch_via_cdp as _fetch
    elif platform == "glovo":
        from glovo_extractor.browser import fetch_via_cdp as _fetch
    else:
        raise ValueError(
            f"Unrecognised platform for URL: {url}\n"
            "Supported: Uber Eats (ubereats.com), Bolt Food (food.bolt.eu), Glovo (glovoapp.com)"
        )

    return _fetch(
        cdp_url=cdp_url,
        url=url,
        timeout_ms=timeout_ms,
        sides_mode=sides_mode,
        address=address,
        on_progress=on_progress,
    )
