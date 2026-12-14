"""Playwright browser engine for Glovo menu extraction.

Glovo (glovoapp.com) uses Next.js RSC — the catalog is never sent as a
parseable JSON API response. Instead, the fully-rendered DOM is the only
reliable data source.

Strategy:
  1. Navigate, wait for product tiles to appear in the DOM.
  2. Scrape using Glovo's data-testid selectors:
       [data-testid^="sublist-"]   → category containers
       [data-testid="product-tile"] → product cards
  3. Try __NEXT_DATA__ / window state as a secondary source.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

from .parser import assemble_full_dataset

DEFAULT_TIMEOUT_MS = 90_000
ProgressCallback = Callable[[str, str, int], None]

GLOVO_API_HINTS = (
    "/api/storeAddress/",
    "/api/stores/",
    "getStore",
    "restaurantDetail",
)


def _emit(cb: ProgressCallback | None, stage: str, msg: str, pct: int) -> None:
    if cb:
        try:
            cb(stage, msg, pct)
        except Exception:
            pass
    print(f"  [{pct:3d}%] {msg}")


def _looks_like_menu(j: Any) -> bool:
    if not isinstance(j, dict):
        return False
    data = j.get("data") or j
    if not isinstance(data, dict):
        return False
    store = data.get("store") or data
    sections = (
        store.get("sections")
        or store.get("categories")
        or data.get("sections")
        or data.get("categories")
    )
    if isinstance(sections, list) and sections:
        first = next((s for s in sections if isinstance(s, dict)), None)
        if first and (first.get("products") or first.get("items") or first.get("dishes")):
            return True
    return False


def _extract_embedded(page) -> dict | None:
    js = r"""
    () => {
        const looksLikeMenu = (o) => {
            if (!o || typeof o !== 'object') return false;
            const d = o.data || o;
            if (!d || typeof d !== 'object') return false;
            const store = d.store || d;
            const secs = store.sections || store.categories || d.sections || d.categories;
            if (Array.isArray(secs) && secs.length && secs[0] &&
                (secs[0].products || secs[0].items || secs[0].dishes)) return true;
            return false;
        };
        try {
            const nd = window.__NEXT_DATA__;
            if (nd) {
                const pp = nd.props && (nd.props.pageProps || nd.props);
                if (looksLikeMenu(pp)) return pp;
                const stack = [pp];
                let steps = 0;
                while (stack.length && steps++ < 4000) {
                    const cur = stack.pop();
                    if (!cur || typeof cur !== 'object') continue;
                    if (looksLikeMenu(cur)) return cur;
                    for (const k of Object.keys(cur)) {
                        if (cur[k] && typeof cur[k] === 'object') stack.push(cur[k]);
                    }
                }
            }
        } catch(e) {}
        return null;
    }
    """
    try:
        return page.evaluate(js)
    except Exception:
        return None


def _dom_scrape(page, url: str) -> dict:
    """
    Primary Glovo scraper.

    Glovo's StoreBody has N section children, each with:
      h2/h3/h4                              → category name
      [data-testid="product-row"]           → list-view items
      [data-testid="product-tile"]          → carousel items (best-sellers)

    Inside each product-row:
      P.pintxo-typography-body1             → item name
      SPAN.pintxo-typography-body2          → price
      P.pintxo-typography-body2.ItemRow_*   → description
    """
    js = """
    () => {
        const clean = s => (s || '').replace(/\\s+/g, ' ').trim();
        const priceRe = /\\d+[.,]\\d{2}/;

        // Restaurant name
        let storeName = '';
        const infoCard = document.querySelector('[data-testid="store-info-card"]');
        if (infoCard) {
            const h = infoCard.querySelector('h2, h3, [class*="name"]');
            storeName = h ? clean(h.textContent) : '';
        }
        if (!storeName) {
            for (const h of document.querySelectorAll('h1, h2')) {
                const t = clean(h.textContent);
                if (t && t.length > 1 && t.length < 80) { storeName = t; break; }
            }
        }

        // Rating
        const ratingEl = document.querySelector('[data-testid="store-rating"]');
        const rating = ratingEl ? clean(ratingEl.textContent).replace(/[^\\d.%]/g, '').slice(0, 6) : '';

        const items = [];
        const seen = new Set();

        // Walk each top-level StoreBody section
        const storeBody = document.querySelector('.StoreBody_storeBody__kP5QT')
                       || document.querySelector('[class*="StoreBody"]')
                       || document.querySelector('[class*="storeBody"]');

        const container = storeBody || document.querySelector('main');
        const sectionCandidates = container ? [...container.children] : [];

        sectionCandidates.forEach(section => {
            // Category name from first heading in section
            const hEl = section.querySelector('h2, h3, h4');
            const catName = hEl ? clean(hEl.textContent) : 'Menu';

            // Collect all product cards in this section
            const cards = [
                ...section.querySelectorAll('[data-testid="product-row"]'),
                ...section.querySelectorAll('[data-testid="product-tile"]'),
            ];

            cards.forEach(card => {
                // Name: p.pintxo-typography-body1  (Glovo's specific class)
                let name = '';
                const nameEl = card.querySelector('.pintxo-typography-body1')
                            || card.querySelector('p:first-of-type');
                if (nameEl) name = clean(nameEl.textContent);
                if (!name) {
                    // Fallback: first leaf element that isn't a price
                    for (const el of card.querySelectorAll('p, span')) {
                        if (el.children.length > 0) continue;
                        const t = clean(el.textContent);
                        if (t && t.length > 2 && !priceRe.test(t) && !/^[€$£]/.test(t)) {
                            name = t; break;
                        }
                    }
                }
                if (!name || name.length < 2) return;

                // Price: span.pintxo-typography-body2  (first occurrence is price)
                let price = '';
                const priceEl = card.querySelector('span.pintxo-typography-body2')
                             || card.querySelector('[class*="price"], [class*="Price"]');
                if (priceEl) {
                    const t = clean(priceEl.textContent);
                    if (priceRe.test(t)) price = t;
                }
                if (!price) {
                    for (const el of card.querySelectorAll('span, div')) {
                        if (el.children.length > 0) continue;
                        const t = clean(el.textContent);
                        if (priceRe.test(t) && t.length < 15) { price = t; break; }
                    }
                }

                // Description: p with ItemRow_description class
                let desc = '';
                const descEl = card.querySelector('[class*="description" i], [class*="Description" i]');
                if (descEl) desc = clean(descEl.textContent);
                if (!desc) {
                    // Second <p> that isn't the name
                    const paras = [...card.querySelectorAll('p')];
                    for (const p of paras) {
                        const t = clean(p.textContent);
                        if (t && t !== name && !priceRe.test(t)) { desc = t; break; }
                    }
                }

                // Image
                const img = card.querySelector('img');
                const imageUrl = img ? (img.src || img.getAttribute('data-src') || '') : '';

                // Sold out
                const txt = card.textContent.toLowerCase();
                const soldOut = txt.includes('esgotado') || txt.includes('sold out') ||
                                txt.includes('unavailable');

                const sig = catName + '|' + name;
                if (seen.has(sig)) return;
                seen.add(sig);

                items.push({ name, category: catName, price, description: desc, imageUrl, soldOut });
            });
        });

        return { storeName, rating, items };
    }
    """
    try:
        raw = page.evaluate(js) or {}
    except Exception:
        raw = {}

    rest_name = (raw.get("storeName") or "").strip()
    if not rest_name or len(rest_name) < 2:
        try:
            rest_name = page.title().split("|")[0].split("-")[0].strip()
        except Exception:
            pass
    rest_name = rest_name or "glovo_restaurant"

    # Detect currency from price strings
    currency = ""
    for it in raw.get("items") or []:
        m = re.search(r"[€$£₽]|EUR|USD|GBP|PLN", it.get("price", ""))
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

        cat = " ".join(w.capitalize() for w in it.get("category", "menu").split())

        menu_rows.append({
            "Restaurant": rest_name,
            "Menu": "Menu",
            "Category": cat,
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
        "Extraction Source": "glovo_dom",
        "Scraped At (UTC)": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }
    return {
        "platform": "glovo",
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
    captured: list[dict] = []

    def on_response(resp):
        try:
            r_url = resp.url
            if any(h in r_url for h in GLOVO_API_HINTS):
                j = resp.json()
                if isinstance(j, dict) and _looks_like_menu(j):
                    captured.append(j)
        except Exception:
            pass

    page.on("response", on_response)
    _emit(on_progress, "navigating", "Opening Glovo restaurant page...", 10)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as e:
        _emit(on_progress, "nav_warn", f"Navigation warning: {e}", 12)

    # Wait for product tiles to render (Glovo RSC takes a few seconds)
    _emit(on_progress, "waiting", "Waiting for menu to render...", 30)
    try:
        page.wait_for_selector('[data-testid="product-tile"]', timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(2000)

    # Try JSON API first (future-proofing if Glovo ever exposes one)
    if not captured:
        emb = _extract_embedded(page)
        if emb:
            captured.append(emb)

    if captured:
        _emit(on_progress, "assembling", "Building Glovo menu dataset from API...", 80)
        dataset = assemble_full_dataset(captured, source_url=page.url or url, source="glovo")
        raw_snapshot = {"payloads": captured, "url": page.url or url, "source": "glovo"}
    else:
        # Primary path for Glovo: DOM scraping
        _emit(on_progress, "dom_scrape", "Scraping rendered menu from DOM...", 55)
        dataset = _dom_scrape(page, url)
        raw_snapshot = {"payloads": [], "url": page.url or url, "source": "glovo_dom"}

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

    profile_dir = profile or str(Path.home() / ".glovo_scraper_profile")
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    _emit(on_progress, "launching", "Starting browser for Glovo...", 5)

    with sync_playwright() as p:
        args = ["--disable-blink-features=AutomationControlled"]
        if extra_args:
            args.extend(extra_args)
        kwargs = dict(
            user_data_dir=profile_dir,
            headless=not headed,
            slow_mo=slow_mo,
            locale="en-US",
            viewport={"width": 1440, "height": 900},
            args=args,
        )
        try:
            context = p.chromium.launch_persistent_context(channel="chrome", **kwargs)
        except Exception:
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
