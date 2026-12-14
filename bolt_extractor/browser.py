"""Playwright browser engine for Bolt Food menu extraction.

Bolt Food (food.bolt.eu) renders its menu entirely in the DOM with
stable CSS class names — no JSON API is exposed to the browser.

DOM structure:
  li.provider-menu-category          → one per category section
    h2.provider-menu-category-title  → category name
    li.provider-menu-dish            → one per item
      p.provider-menu-dish-name        → item name
      p.provider-menu-dish-description → description
      span.provider-menu-dish-price    → price (e.g. "7,20 €")
      img.provider-menu-dish-image     → image
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

DEFAULT_TIMEOUT_MS = 90_000
ProgressCallback = Callable[[str, str, int], None]


def _emit(cb: ProgressCallback | None, stage: str, msg: str, pct: int) -> None:
    if cb:
        try:
            cb(stage, msg, pct)
        except Exception:
            pass
    print(f"  [{pct:3d}%] {msg}")


def _dom_scrape(page, url: str) -> dict:
    """Scrape Bolt Food menu from the rendered DOM."""
    js = r'''
    () => {
        const clean = s => (s || '').replace(/\s+/g, ' ').trim();
        const items = [];
        const h1 = document.querySelector('h1');
        const storeName = h1 ? clean(h1.textContent) : '';

        let currency = '';
        const fp = document.querySelector('.provider-menu-dish-price');
        if (fp) { const m = clean(fp.textContent).match(/[€$£₽]/); if (m) currency = m[0]; }

        document.querySelectorAll('li.provider-menu-category').forEach(section => {
            const catEl = section.querySelector('h2.provider-menu-category-title, h2, h3');
            const catName = catEl ? clean(catEl.textContent) : 'Menu';
            section.querySelectorAll('li.provider-menu-dish').forEach(dish => {
                const nameEl = dish.querySelector('.provider-menu-dish-name');
                const priceEl = dish.querySelector('.provider-menu-dish-price');
                const descEl = dish.querySelector('.provider-menu-dish-description');
                const imgEl = dish.querySelector('img');
                const name = nameEl ? clean(nameEl.textContent) : '';
                if (!name) return;
                items.push({
                    name,
                    category: catName,
                    price: priceEl ? clean(priceEl.textContent) : '',
                    description: descEl ? clean(descEl.textContent) : '',
                    imageUrl: imgEl ? (imgEl.src || '') : '',
                    soldOut: dish.textContent.toLowerCase().includes('esgotado') ||
                             dish.textContent.toLowerCase().includes('sold out'),
                });
            });
        });
        return { storeName, currency, items };
    }
    '''
    try:
        raw = page.evaluate(js) or {}
    except Exception:
        raw = {}

    rest_name = (raw.get("storeName") or "").strip()
    if not rest_name:
        try:
            rest_name = page.title().split("|")[0].split("-")[0].strip()
        except Exception:
            pass
    rest_name = rest_name or "bolt_restaurant"

    # Detect currency
    currency_sym = raw.get("currency", "")
    currency = {"€": "EUR", "$": "USD", "£": "GBP", "₽": "RUB"}.get(currency_sym, currency_sym)
    if not currency:
        # Try to infer from price strings
        for it in raw.get("items") or []:
            m = re.search(r"[€$£₽]|EUR|USD|GBP", it.get("price", ""))
            if m:
                sym = m.group(0)
                currency = {"€": "EUR", "$": "USD", "£": "GBP", "₽": "RUB"}.get(sym, sym)
                break

    menu_rows = []
    for it in raw.get("items") or []:
        price_raw = re.sub(r"[^\d.,]", "", it.get("price", "")).replace(",", ".")
        try:
            price_str = f"{float(price_raw):.2f}"
        except Exception:
            price_str = price_raw

        menu_rows.append({
            "Restaurant": rest_name,
            "Menu": "Menu",
            "Category": it.get("category", "Menu"),
            "Subsection": "",
            "Item": it.get("name", ""),
            "Description": it.get("description", ""),
            "Price": price_str,
            "Currency": currency,
            "Calories": "",
            "Dietary / Tags": "",
            "Badges": "",
            "Available": "No" if it.get("soldOut") else "Yes",
            "Sold Out": "Yes" if it.get("soldOut") else "No",
            "Has Customizations": "Unknown",
            "Modifier Groups Count": 0,
            "Sides & Customizations Summary": "",
            "Item ID": "",
            "Menu ID": "",
            "Category ID": "",
            "Subsection ID": "",
            "Image URL": it.get("imageUrl", ""),
            "Item URL": "",
        })

    from ubereats_extractor.parser import build_category_summary
    store_info = {
        "Restaurant Name": rest_name,
        "Store URL": url,
        "Currency": currency,
        "Rating": raw.get("rating", ""),
        "Extraction Source": "bolt_dom",
        "Scraped At (UTC)": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ).strftime("%Y-%m-%d %H:%M:%S"),
    }
    return {
        "platform": "bolt",
        "restaurant_name": rest_name,
        "store_uuid": "",
        "store_info": store_info,
        "menu_rows": menu_rows,
        "side_rows": [],
        "structure_rows": [],
        "category_rows": build_category_summary(menu_rows),
        "item_trees": {},
    }


def _load_and_extract(
    page,
    url: str,
    timeout_ms: int,
    sides_mode: str = "auto",
    address: str = "",
    on_progress: ProgressCallback | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    _emit(on_progress, "navigating", "Opening Bolt Food restaurant page...", 10)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as e:
        _emit(on_progress, "nav_warn", f"Navigation warning: {e}", 12)

    # Wait for menu items to render (Bolt needs up to 10s on cold profile)
    _emit(on_progress, "waiting", "Waiting for menu to render...", 30)
    try:
        page.wait_for_selector("li.provider-menu-dish", timeout=30000)
    except Exception:
        # Even if selector wait times out, still try to scrape — items may be present
        pass
    page.wait_for_timeout(2000)

    _emit(on_progress, "dom_scrape", "Scraping rendered menu from DOM...", 55)
    dataset = _dom_scrape(page, url)
    raw_snapshot = {"payloads": [], "url": page.url or url, "source": "bolt_dom"}

    _emit(
        on_progress,
        "done",
        f"Done! {len(dataset['menu_rows'])} items extracted.",
        100,
    )
    return dataset, raw_snapshot


def fetch_menu(
    url: str,
    headed: bool = True,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    slow_mo: int = 0,
    profile: str | None = None,
    extra_args: list[str] | None = None,
    sides_mode: str = "auto",
    address: str = "",
    on_progress: ProgressCallback | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run: pip3 install playwright && playwright install chromium"
        ) from exc

    from pathlib import Path

    profile_dir = profile or str(Path.home() / ".bolt_food_scraper_profile")
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    _emit(on_progress, "launching", "Starting browser for Bolt Food...", 5)

    with sync_playwright() as p:
        args = ["--disable-blink-features=AutomationControlled"]
        if extra_args:
            args.extend(extra_args)
        kwargs = dict(
            user_data_dir=profile_dir,
            # Bolt Food works best with headless Chromium — real Chrome (headed or not)
            # triggers bot-detection and returns a blank page.
            headless=True,
            slow_mo=slow_mo,
            locale="en-US",
            viewport={"width": 1440, "height": 900},
            args=args,
        )
        # Use Chromium directly — Bolt Food blocks headless real Chrome (bot detection)
        context = p.chromium.launch_persistent_context(**kwargs)

        page = context.pages[0] if context.pages else context.new_page()
        try:
            return _load_and_extract(
                page, url, timeout_ms=timeout_ms,
                sides_mode=sides_mode, address=address, on_progress=on_progress,
            )
        finally:
            context.close()


def fetch_via_cdp(
    cdp_url: str,
    url: str,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    sides_mode: str = "auto",
    address: str = "",
    on_progress: ProgressCallback | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed.") from exc

    _emit(on_progress, "launching", f"Connecting to Chrome at {cdp_url}...", 5)
    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(cdp_url)
        except Exception as e:
            raise RuntimeError(f"Could not attach to Chrome at {cdp_url}: {e}") from e
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        try:
            return _load_and_extract(
                page, url, timeout_ms=timeout_ms,
                sides_mode=sides_mode, address=address, on_progress=on_progress,
            )
        finally:
            page.close()
