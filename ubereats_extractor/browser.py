"""Playwright / Chrome CDP browser engine for Uber Eats menu & customization extraction."""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .models import DEFAULT_TIMEOUT_MS, MENU_API_HINTS
from .parser import (
    assemble_full_dataset,
    build_category_summary,
    clean_text,
    deep_get,
    detect_locale_from_url,
    extract_text,
    parse_price,
    unwrap_data,
)

import sys as _sys
import platform as _platform

DEFAULT_PROFILE = str(Path.home() / ".uber_eats_scraper_profile")

def _real_chrome_profile() -> str:
    """Return the OS-appropriate path to the user's real Chrome profile."""
    system = _platform.system()
    if system == "Darwin":
        return str(Path.home() / "Library" / "Application Support" / "Google" / "Chrome")
    elif system == "Windows":
        local = Path.home() / "AppData" / "Local"
        return str(local / "Google" / "Chrome" / "User Data")
    else:
        # Linux / other
        return str(Path.home() / ".config" / "google-chrome")

REAL_CHROME_PROFILE = _real_chrome_profile()

ProgressCallback = Callable[[str, str, int], None]


def _emit(cb: ProgressCallback | None, stage: str, msg: str, pct: int) -> None:
    if cb:
        try:
            cb(stage, msg, pct)
        except Exception:
            pass
    print(f"  [{pct:3d}%] {msg}")


def _extract_embedded_json_in_page(page) -> dict | None:
    """Scan SSR script tags, window state, and React Fiber tree for store JSON."""
    js = r"""
    () => {
      const hasMenuKeys = (o) => o && typeof o === 'object' && !Array.isArray(o) &&
        (o.catalogSectionsMap || o.catalogItemsMap || (Array.isArray(o.sections) && o.sections.length && o.title));

      for (const s of document.querySelectorAll('script')) {
        const t = (s.textContent || '').trim();
        if (!t || (!t.includes('catalogSectionsMap') && !t.includes('catalogItemsMap'))) continue;
        if (t.startsWith('{') && t.endsWith('}')) {
          try {
            const parsed = JSON.parse(t);
            if (hasMenuKeys(parsed)) return parsed;
            if (parsed && hasMenuKeys(parsed.data)) return parsed;
          } catch (e) {}
        }
        try {
          const eq = t.indexOf('=');
          if (eq > -1 && eq < 80) {
            const candidate = t.slice(eq + 1).trim().replace(/;$/, '');
            const parsed = JSON.parse(candidate);
            if (hasMenuKeys(parsed)) return parsed;
            if (parsed && hasMenuKeys(parsed.data)) return parsed;
          }
        } catch (e) {}
      }

      for (const key of ['__NEXT_DATA__', '__REDUX_STATE__', '__INITIAL_STATE__']) {
        try {
          const obj = window[key];
          if (obj && typeof obj === 'object') {
            const seen = new WeakSet();
            const stack = [obj];
            let steps = 0;
            while (stack.length && steps++ < 5000) {
              const cur = stack.pop();
              if (!cur || typeof cur !== 'object' || seen.has(cur)) continue;
              seen.add(cur);
              if (hasMenuKeys(cur)) return { data: cur };
              for (const k of Object.keys(cur)) {
                if (cur[k] && typeof cur[k] === 'object') stack.push(cur[k]);
              }
            }
          }
        } catch (e) {}
      }

      const fiberKey = (el) => {
        if (!el) return null;
        for (const k in el) {
          if (k.startsWith('__reactFiber$') || k.startsWith('__reactInternalInstance$')) return el[k];
        }
        return null;
      };
      let fib = fiberKey(document.querySelector('main')) || fiberKey(document.querySelector('#root, #__next')) || fiberKey(document.body);
      if (!fib) return null;
      while (fib.return) fib = fib.return;
      const seenF = new Set();
      const seenO = new WeakSet();
      let budget = 200000;
      let best = null;
      const consider = (o, d) => {
        if (!o || typeof o !== 'object' || d > 6 || budget-- < 0 || seenO.has(o)) return;
        seenO.add(o);
        if (hasMenuKeys(o)) { best = { data: o }; return; }
        if (d < 6) {
          for (const k in o) {
            if (!best && o[k] && typeof o[k] === 'object') consider(o[k], d + 1);
          }
        }
      };
      const visit = (f, d) => {
        if (!f || best || seenF.has(f) || d > 160 || budget-- < 0) return;
        seenF.add(f);
        consider(f.memoizedProps, 0);
        consider(f.memoizedState, 0);
        let c = f.child;
        while (c && !best) { visit(c, d + 1); c = c.sibling; }
      };
      visit(fib, 0);
      return best;
    }
    """
    try:
        return page.evaluate(js)
    except Exception:
        return None


def _auto_scroll_page(page) -> None:
    """Scroll down smoothly so lazy sections/images populate if needed."""
    try:
        page.evaluate(
            """
            async () => {
              const step = Math.max(window.innerHeight * 0.85, 600);
              const maxScroll = Math.min(document.body.scrollHeight || 0, 12000);
              for (let y = 0; y <= maxScroll; y += step) {
                window.scrollTo(0, y);
                await new Promise(r => setTimeout(r, 140));
              }
              window.scrollTo(0, 0);
            }
            """
        )
    except Exception:
        pass


def _try_set_delivery_address(page, address: str, on_progress: ProgressCallback | None) -> None:
    """Best-effort address entry when the user specifies --address."""
    if not address:
        return
    _emit(on_progress, "address", f"Setting delivery address: {address}", 15)
    try:
        selectors = [
            'input[placeholder*="delivery address" i]',
            'input[placeholder*="enter address" i]',
            '[data-testid="location-typeahead-input"]',
        ]
        for sel in selectors:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible():
                loc.click()
                loc.fill(address)
                page.wait_for_timeout(1200)
                page.keyboard.press("ArrowDown")
                page.keyboard.press("Enter")
                page.wait_for_timeout(1800)
                return
    except Exception:
        pass


def _scrape_dom_fallback(page, url: str) -> dict[str, Any]:
    restaurant = ""
    try:
        restaurant = page.title().split("|")[0].split("-")[0].strip()
    except Exception:
        pass
    try:
        page.wait_for_selector("h1, h2, h3", timeout=8000)
    except Exception:
        pass
    _auto_scroll_page(page)

    js = r"""
    () => {
      const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
      const priceRe = /(?:CA\$|US\$|A\$|R\$|€|\$|£|¥)\s?\d[\d.,]*|\d+[.,]\d{2}\s?(?:€|R\$)/;
      const vis = (el) => el && el.getBoundingClientRect().height > 0;
      const h1 = document.querySelector('h1');
      const storeName = h1 ? clean(h1.textContent) : '';
      const heads = Array.from(document.querySelectorAll('[data-testid="store-section-name"], h2, h3'))
        .filter((el) => vis(el) && clean(el.textContent))
        .map((el) => ({ name: clean(el.textContent), top: el.getBoundingClientRect().top + window.scrollY }))
        .sort((a, b) => a.top - b.top);
      const sectionAt = (top) => {
        let cur = 'Menu';
        for (const h of heads) if (h.top <= top + 6) cur = h.name;
        return cur;
      };
      const items = [];
      const seen = new Set();
      const tiles = Array.from(document.querySelectorAll('li, [data-testid*="store-item"], [role="button"]'))
        .filter((el) => priceRe.test(el.textContent || '') && (el.textContent || '').length < 500);
      for (const tile of tiles) {
        const txt = clean(tile.textContent);
        const price = (txt.match(priceRe) || [''])[0];
        const nameEl = tile.querySelector('[data-testid="store-item-name"], h3, h4, span');
        let name = nameEl ? clean(nameEl.textContent) : txt;
        name = clean(name.replace(price, ''));
        if (!name || name.length < 2) continue;
        const top = tile.getBoundingClientRect().top + window.scrollY;
        const cat = sectionAt(top);
        const sig = `${cat}|${name}|${price}`;
        if (seen.has(sig)) continue;
        seen.add(sig);
        const img = tile.querySelector('img');
        items.push({
          category: cat,
          title: name,
          price: price,
          imageUrl: img ? (img.currentSrc || img.src || '') : '',
        });
      }
      return { storeName, items };
    }
    """
    try:
        raw = page.evaluate(js) or {}
    except Exception:
        raw = {}

    rest_name = clean_text(raw.get("storeName")) or restaurant or "ubereats_menu"
    synthetic_items = []
    for it in raw.get("items") or []:
        p_str, _ = parse_price(it.get("price"))
        synthetic_items.append({
            "Restaurant": rest_name,
            "Menu": "Main Menu",
            "Category": it.get("category", "Menu"),
            "Subsection": "",
            "Item": it.get("title", ""),
            "Description": "",
            "Price": p_str,
            "Currency": "",
            "Calories": "",
            "Dietary / Tags": "",
            "Badges": "",
            "Available": "Yes",
            "Sold Out": "No",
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

    return {
        "restaurant_name": rest_name,
        "store_uuid": "",
        "store_info": {
            "Restaurant Name": rest_name,
            "Store UUID": "",
            "Store URL": url,
            "Extraction Source": "dom",
            "Scraped At (UTC)": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        },
        "menu_rows": synthetic_items,
        "side_rows": [],
        "structure_rows": [],
        "category_rows": build_category_summary(synthetic_items),
        "item_trees": {},
    }


def _fetch_additional_menus_in_page(
    page,
    base_payload: dict,
    locale_code: str,
    on_progress: ProgressCallback | None,
) -> list[dict]:
    data = unwrap_data(base_payload)
    store_uuid = clean_text(deep_get(data, "storeUuid", "uuid", "id"))
    sections = data.get("sections") or []
    csm = data.get("catalogSectionsMap") or {}
    if not store_uuid or len(sections) <= 1:
        return []

    to_fetch: list[dict[str, str]] = []
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        sec_uuid = clean_text(deep_get(sec, "uuid", "id"))
        sec_title = extract_text(deep_get(sec, "title", "name"))
        if not sec_uuid or sec_uuid in csm:
            continue
        to_fetch.append({"uuid": sec_uuid, "title": sec_title})

    if not to_fetch:
        return []

    _emit(
        on_progress,
        "menus",
        f"Fetching {len(to_fetch)} additional menu(s): {', '.join(x['title'] for x in to_fetch[:4])}",
        55,
    )
    js = r"""
    async ({ storeUuid, menus, localeCode }) => {
      const results = [];
      for (const m of menus) {
        for (let attempt = 0; attempt < 2; attempt++) {
          try {
            const resp = await fetch(`/_p/api/getStoreV1?localeCode=${encodeURIComponent(localeCode)}`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'x-csrf-token': 'x' },
              credentials: 'include',
              body: JSON.stringify({ storeUuid, sectionUuid: m.uuid, diningMode: 'DELIVERY' })
            });
            if (resp.ok) {
              const json = await resp.json();
              json.__menu_title = m.title || '';
              json.__menu_uuid = m.uuid || '';
              results.push(json);
              break;
            }
          } catch (e) {}
          await new Promise((r) => setTimeout(r, 250));
        }
      }
      return results;
    }
    """
    try:
        return page.evaluate(js, {"storeUuid": store_uuid, "menus": to_fetch, "localeCode": locale_code}) or []
    except Exception:
        return []


def _fetch_item_details_in_page(
    page,
    store_uuid: str,
    menu_rows: list[dict[str, Any]],
    locale_code: str,
    sides_mode: str,
    on_progress: ProgressCallback | None,
) -> dict[str, dict[str, Any]]:
    if sides_mode == "none" or not store_uuid:
        return {}

    targets: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for row in menu_rows:
        item_id = row.get("Item ID", "")
        if not item_id or item_id in seen_ids:
            continue
        has_cust_raw = row.get("_has_cust_raw")
        if sides_mode == "auto":
            if has_cust_raw is False or row.get("Sides & Customizations Summary"):
                continue
        seen_ids.add(item_id)
        targets.append({
            "menuItemUuid": item_id,
            "sectionUuid": row.get("_api_section_uuid") or row.get("Menu ID") or row.get("Category ID") or "",
            "subsectionUuid": row.get("_api_subsection_uuid") or row.get("Subsection ID") or row.get("Category ID") or "",
        })

    if not targets:
        return {}

    _emit(on_progress, "sides", f"Fetching sides & customizations for {len(targets)} item(s)...", 68)
    js = r"""
    async ({ storeUuid, targets, localeCode }) => {
      const out = {};
      const concurrency = 4;
      let idx = 0;
      async function worker() {
        while (idx < targets.length) {
          const item = targets[idx++];
          for (let attempt = 0; attempt < 2; attempt++) {
            try {
              const resp = await fetch(`/_p/api/getMenuItemV1?localeCode=${encodeURIComponent(localeCode)}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'x-csrf-token': 'x' },
                credentials: 'include',
                body: JSON.stringify({
                  storeUuid,
                  menuItemUuid: item.menuItemUuid,
                  sectionUuid: item.sectionUuid || '',
                  subsectionUuid: item.subsectionUuid || '',
                }),
              });
              if (resp.ok) {
                const json = await resp.json();
                if (json && (json.data || json.customizationsList)) {
                  out[item.menuItemUuid] = json;
                }
                break;
              }
              if (resp.status === 429) {
                await new Promise((r) => setTimeout(r, 600));
                continue;
              }
              break;
            } catch (e) {
              await new Promise((r) => setTimeout(r, 200));
            }
          }
          await new Promise((r) => setTimeout(r, 70));
        }
      }
      await Promise.all(Array.from({ length: Math.min(concurrency, targets.length) }, worker));
      return out;
    }
    """
    try:
        fetched = page.evaluate(js, {"storeUuid": store_uuid, "targets": targets, "localeCode": locale_code}) or {}
        _emit(
            on_progress,
            "sides_done",
            f"Collected customizations for {len(fetched)}/{len(targets)} item(s).",
            88,
        )
        return fetched
    except Exception as e:
        _emit(on_progress, "sides_warn", f"Customization fetch warning: {e}", 85)
        return {}


def _is_profile_lock_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "existing browser session",
            "already in use",
            "processsingleton",
            "singletonlock",
            "target page, context or browser has been closed",
        )
    )


def _launch_with_channel_fallback(p, kwargs: dict[str, Any]):
    try:
        return p.chromium.launch_persistent_context(channel="chrome", **kwargs)
    except Exception as exc:
        if _is_profile_lock_error(exc):
            raise
        return p.chromium.launch_persistent_context(**kwargs)


def _launch_context(
    p,
    headed: bool,
    slow_mo: int,
    profile_dir: str,
    extra_args: list[str] | None = None,
    on_progress: ProgressCallback | None = None,
) -> tuple[Any, str | None]:
    args = ["--disable-blink-features=AutomationControlled"]
    if extra_args:
        args.extend(extra_args)
    kwargs = dict(
        user_data_dir=profile_dir,
        headless=not headed,
        slow_mo=slow_mo,
        locale="en-US",
        viewport={"width": 1440, "height": 900},
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        args=args,
    )
    try:
        return _launch_with_channel_fallback(p, kwargs), None
    except Exception as exc:
        if not _is_profile_lock_error(exc):
            raise
        temp_dir = tempfile.mkdtemp(prefix="uber_eats_profile_")
        _emit(
            on_progress,
            "launching",
            "Profile in use by another Chrome window; opening a fresh browser session...",
            7,
        )
        alt_kwargs = dict(kwargs, user_data_dir=temp_dir)
        # Drop any profile-directory flag that might assume the locked profile.
        alt_kwargs["args"] = [a for a in args if not a.startswith("--profile-directory=")]
        try:
            return _launch_with_channel_fallback(p, alt_kwargs), temp_dir
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise


def _load_and_extract(
    page,
    url: str,
    timeout_ms: int,
    headed: bool,
    sides_mode: str = "auto",
    address: str = "",
    on_progress: ProgressCallback | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    captured_stores: list[dict[str, Any]] = []
    captured_items: dict[str, dict[str, Any]] = {}

    def on_response(resp):
        try:
            r_url = resp.url
            if any(h in r_url for h in MENU_API_HINTS):
                j = resp.json()
                if isinstance(j, dict) and j.get("data"):
                    captured_stores.append(j)
            elif "getMenuItemV1" in r_url:
                j = resp.json()
                if isinstance(j, dict):
                    d = unwrap_data(j)
                    iid = clean_text(deep_get(d, "uuid", "id", "menuItemUuid"))
                    if iid:
                        captured_items[iid] = j
        except Exception:
            pass

    page.on("response", on_response)
    _emit(on_progress, "navigating", f"Opening Uber Eats store page...", 10)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as e:
        _emit(on_progress, "nav_warn", f"Navigation warning: {e}", 12)

    if address:
        _try_set_delivery_address(page, address, on_progress)

    end_time = time.time() + timeout_ms / 1000.0
    challenge_seen = False
    notified = False
    embedded_checked_at = 0.0

    while time.time() < end_time:
        if captured_stores:
            break
        cur = page.url
        if "def.uber.com" in cur or "/challenge" in cur:
            challenge_seen = True
            if not notified:
                notified = True
                if headed:
                    _emit(
                        on_progress,
                        "captcha",
                        "Uber security check detected — please solve it in the browser window to continue.",
                        25,
                    )
                else:
                    _emit(
                        on_progress,
                        "captcha_blocked",
                        "Uber security check detected in headless mode. Switch to Visible Browser (--headed) or Attached Chrome (--cdp).",
                        25,
                    )
                    break
        elif time.time() - embedded_checked_at > 2.0:
            embedded_checked_at = time.time()
            emb = _extract_embedded_json_in_page(page)
            if emb:
                captured_stores.append(emb)
                break
        page.wait_for_timeout(800)

    source = "api"
    if not captured_stores:
        emb = _extract_embedded_json_in_page(page)
        if emb:
            captured_stores.append(emb)
            source = "embedded"

    if not captured_stores:
        if challenge_seen and not headed:
            raise RuntimeError(
                "Blocked by Uber security check (CAPTCHA) in headless mode. "
                "Please re-run using Visible Browser (--headed) or Attached Chrome (--cdp)."
            )
        _emit(on_progress, "dom_fallback", "Menu API unavailable; falling back to DOM scraper...", 45)
        dataset = _scrape_dom_fallback(page, url)
        return dataset, {"store_payloads": [], "item_details": {}, "url": page.url or url, "source": "dom"}

    _emit(on_progress, "store_captured", "Store catalog captured. Extracting menus & categories...", 42)
    locale_code = detect_locale_from_url(page.url or url)
    primary = captured_stores[0]

    extra_menus = _fetch_additional_menus_in_page(page, primary, locale_code, on_progress)
    all_store_payloads = captured_stores + extra_menus

    prelim = assemble_full_dataset(
        all_store_payloads,
        captured_items,
        source_url=page.url or url,
        source=source,
    )
    store_uuid = prelim["store_uuid"]

    if store_uuid and prelim["menu_rows"]:
        fetched_items = _fetch_item_details_in_page(
            page,
            store_uuid=store_uuid,
            menu_rows=prelim["menu_rows"],
            locale_code=locale_code,
            sides_mode=sides_mode,
            on_progress=on_progress,
        )
        captured_items.update(fetched_items)

    _emit(on_progress, "assembling", "Building tables & menu hierarchy...", 94)
    dataset = assemble_full_dataset(
        all_store_payloads,
        captured_items,
        source_url=page.url or url,
        source=source,
    )
    raw_snapshot = {
        "url": page.url or url,
        "source": source,
        "store_payloads": all_store_payloads,
        "item_details": captured_items,
    }
    _emit(
        on_progress,
        "done",
        f"Done! {len(dataset['menu_rows'])} items & {len(dataset['side_rows'])} side options extracted.",
        100,
    )
    return dataset, raw_snapshot


def fetch_menu(
    url: str,
    headed: bool = False,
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

    profile_dir = profile or DEFAULT_PROFILE
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    _emit(on_progress, "launching", "Starting browser...", 5)

    with sync_playwright() as p:
        # If an open CDP Chrome already owns `profile_dir`, reuse it seamlessly.
        active_port_file = Path(profile_dir) / "DevToolsActivePort"
        if active_port_file.exists():
            try:
                port_line = active_port_file.read_text(encoding="utf-8").splitlines()[0].strip()
                if port_line.isdigit():
                    browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port_line}")
                    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                    page = ctx.new_page()
                    try:
                        return _load_and_extract(
                            page,
                            url,
                            timeout_ms=timeout_ms,
                            headed=True,
                            sides_mode=sides_mode,
                            address=address,
                            on_progress=on_progress,
                        )
                    finally:
                        page.close()
            except Exception:
                pass

        context, temp_dir = _launch_context(
            p, headed, slow_mo, profile_dir, extra_args, on_progress=on_progress
        )
        page = context.pages[0] if context.pages else context.new_page()
        try:
            return _load_and_extract(
                page,
                url,
                timeout_ms=timeout_ms,
                headed=headed,
                sides_mode=sides_mode,
                address=address,
                on_progress=on_progress,
            )
        finally:
            context.close()
            if temp_dir:
                shutil.rmtree(temp_dir, ignore_errors=True)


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
        raise RuntimeError("Playwright is not installed. Run: pip3 install playwright") from exc

    _emit(on_progress, "launching", f"Connecting to Chrome at {cdp_url}...", 5)
    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(cdp_url)
        except Exception as e:
            raise RuntimeError(
                f"Could not attach to Chrome at {cdp_url}: {e}. "
                'Start Chrome with: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" '
                '--remote-debugging-port=9222 --user-data-dir="$HOME/.uber_eats_cdp_profile"'
            ) from e
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        try:
            return _load_and_extract(
                page,
                url,
                timeout_ms=timeout_ms,
                headed=True,
                sides_mode=sides_mode,
                address=address,
                on_progress=on_progress,
            )
        finally:
            page.close()
