"""Parser for Glovo API and embedded page payloads.

Glovo (glovoapp.com) is a React/Next.js SPA. Menu data appears as:
  GET /api/storeAddress/{addressId}/store/{storeId}  (REST)
  GET /api/storeAddress/{id}/store/{id}/menu         (REST)
  or embedded in __NEXT_DATA__.props.pageProps

Canonical structure:
  store.sections[].products[]
  products have: id, name, description, price, imageUrl, available,
                 attributes (modifier groups)
  attributes[].name, .min, .max, .required,
               .attributes[] (options): name, price, default, available
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any


def _clean(v: Any) -> str:
    if v is None:
        return ""
    return re.sub(r"\s+", " ", str(v)).strip()


def _deep_get(d: Any, *keys: str) -> Any:
    if not isinstance(d, dict):
        return None
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None


def _extract_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return _clean(val)
    if isinstance(val, dict):
        for key in ("name", "title", "text", "value", "label", "displayName"):
            if val.get(key):
                return _extract_text(val[key])
    if isinstance(val, list):
        return _clean(", ".join(p for p in (_extract_text(x) for x in val) if p))
    return _clean(val)


def _fmt_price(raw: Any, currency: str = "") -> str:
    """Glovo prices may be floats (EUR) or integers (cents)."""
    if raw in (None, ""):
        return ""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return _clean(raw)
    # If value > 50 it is probably cents
    if v > 50 and v == int(v):
        return f"{v / 100:.2f}"
    return f"{v:.2f}"


# ---------------------------------------------------------------------------
# Store / Restaurant metadata
# ---------------------------------------------------------------------------

def extract_store_info(payload: dict, source_url: str = "") -> dict[str, str]:
    """Extract metadata from a Glovo store payload."""
    # Glovo wraps in payload.store or payload.data.store, or is at root
    data = payload.get("data") or payload
    store = data.get("store") or data

    name = _extract_text(_deep_get(store, "name", "storeName", "title"))
    sid = _clean(_deep_get(store, "id", "storeId", "uuid"))
    currency = _clean(_deep_get(store, "currency", "currencyCode", "currency_code"))
    address = _extract_text(_deep_get(store, "address", "fullAddress"))
    city = _extract_text(_deep_get(store, "city", "cityName"))
    country = _extract_text(_deep_get(store, "country", "countryCode"))
    rating = _clean(_deep_get(store, "rating", "ratingScore"))
    if isinstance(rating, (int, float)):
        rating = str(rating)
    elif isinstance(rating, dict):
        rating = _clean(_deep_get(rating, "average", "value") or "")
    review_count = _clean(_deep_get(store, "reviewsCount", "review_count", "reviewCount"))
    tags_raw = store.get("tags") or store.get("categories") or store.get("cuisines") or []
    categories = _extract_text(tags_raw)
    delivery_fee_raw = _deep_get(store, "deliveryFee", "delivery_fee", "deliveryPrice")
    delivery_fee = _fmt_price(delivery_fee_raw, currency) if delivery_fee_raw is not None else ""
    eta_raw = _deep_get(store, "deliveryTime", "eta", "etaMinutes", "minDeliveryTime")
    eta = _clean(str(eta_raw)) if eta_raw is not None else ""
    if eta.isdigit():
        eta = f"{eta} min"
    is_open = _clean(_deep_get(store, "open", "isOpen", "available"))
    image = _clean(_deep_get(store, "imageUrl", "image", "logo", "heroImage") or "")

    return {
        "Restaurant Name": name,
        "Store UUID": sid,
        "Store URL": source_url,
        "Currency": currency,
        "Price Range": _clean(_deep_get(store, "priceRange", "price_range") or ""),
        "Rating": str(rating) if rating else "",
        "Review Count": str(review_count) if review_count else "",
        "Cuisines / Categories": str(categories) if categories else "",
        "Is Open": str(is_open) if is_open else "",
        "Delivery ETA": eta,
        "Delivery / Service Fee": delivery_fee,
        "Full Address": str(address) if address else "",
        "City": str(city) if city else "",
        "Country": str(country) if country else "",
        "Hero Image URL": image,
        "Extraction Source": "glovo",
        "Scraped At (UTC)": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }


# ---------------------------------------------------------------------------
# Menu / items / modifiers
# ---------------------------------------------------------------------------

def _parse_modifiers(item: dict, currency: str) -> tuple[list[dict], str, list[dict]]:
    """Parse Glovo attribute groups (modifier groups) for one item."""
    groups_raw = (
        item.get("attributes")
        or item.get("modifiers")
        or item.get("optionGroups")
        or item.get("extras")
        or []
    )
    if not isinstance(groups_raw, list):
        return [], "", []

    flat: list[dict] = []
    tree: list[dict] = []
    summaries: list[str] = []

    for grp in groups_raw:
        if not isinstance(grp, dict):
            continue
        g_title = _extract_text(_deep_get(grp, "name", "title"))
        g_id = _clean(_deep_get(grp, "id", "groupId", "uuid"))
        min_sel = grp.get("min") or grp.get("minSelections") or grp.get("min_count") or 0
        max_sel = grp.get("max") or grp.get("maxSelections") or grp.get("max_count")
        required = int(min_sel) > 0 if str(min_sel).isdigit() else bool(grp.get("required"))

        choices = (
            grp.get("attributes")
            or grp.get("choices")
            or grp.get("options")
            or grp.get("items")
            or []
        )
        opt_labels: list[str] = []
        opt_nodes: list[dict] = []

        for ch in choices:
            if not isinstance(ch, dict):
                continue
            ch_title = _extract_text(_deep_get(ch, "name", "title"))
            ch_id = _clean(_deep_get(ch, "id", "uuid"))
            ch_price_raw = _deep_get(ch, "price", "additionalPrice", "priceImpact")
            ch_price = _fmt_price(ch_price_raw, currency) if ch_price_raw is not None else ""
            ch_sold_out = not bool(ch.get("available", True))
            ch_default = bool(ch.get("default") or ch.get("selected") or ch.get("isDefault"))

            flat.append({
                "Currency": currency,
                "Modifier Group": g_title,
                "Required": "Yes" if required else "No",
                "Min Selections": str(min_sel),
                "Max Selections": str(max_sel) if max_sel is not None else "",
                "Option": ch_title,
                "Option Price": ch_price,
                "Default Qty": "1" if ch_default else "0",
                "Option Min Qty": "",
                "Option Max Qty": "",
                "Option Sold Out": "Yes" if ch_sold_out else "No",
                "Parent Group": "",
                "Parent Option": "",
                "Depth": "0",
                "Group ID": g_id,
                "Option ID": ch_id,
            })

            label = f"{ch_title} (+{ch_price})" if ch_price and float(ch_price) > 0 else ch_title
            opt_labels.append(label)
            opt_nodes.append({
                "id": ch_id,
                "title": ch_title,
                "price": ch_price,
                "currency": currency,
                "sold_out": ch_sold_out,
                "default_qty": 1 if ch_default else 0,
                "children": [],
            })

        req_tag = "Required" if required else "Optional"
        bounds = []
        if str(min_sel).isdigit() and int(min_sel):
            bounds.append(f"min {min_sel}")
        if max_sel is not None and str(max_sel).isdigit():
            bounds.append(f"max {max_sel}")
        rule = f"{req_tag}, {', '.join(bounds)}" if bounds else req_tag
        if opt_labels:
            summaries.append(f"[{rule}] {g_title}: {', '.join(opt_labels)}")

        tree.append({
            "id": g_id,
            "title": g_title,
            "required": required,
            "min": min_sel,
            "max": max_sel,
            "options": opt_nodes,
        })

    return flat, " | ".join(summaries), tree


def _parse_item(
    item: dict,
    restaurant: str,
    menu_name: str,
    menu_id: str,
    category: str,
    category_id: str,
    currency: str,
    seen: set[str],
) -> tuple[dict, list[dict], list[dict]] | None:
    name = _extract_text(_deep_get(item, "name", "title", "productName"))
    if not name:
        return None

    item_id = _clean(_deep_get(item, "id", "uuid", "productId"))
    sig = f"{category}|{item_id or name}"
    if sig in seen:
        return None
    seen.add(sig)

    price_raw = _deep_get(item, "price", "basePrice", "unitPrice")
    price_str = _fmt_price(price_raw, currency) if price_raw is not None else ""
    item_currency = _clean(_deep_get(item, "currency", "currencyCode")) or currency

    desc = _extract_text(_deep_get(item, "description", "shortDescription"))
    image = _clean(_deep_get(item, "imageUrl", "image", "photo") or "")
    is_available = item.get("available")
    if is_available is None:
        is_available = item.get("isAvailable", True)
    is_sold_out = not bool(is_available)

    calories_raw = _deep_get(item, "calories", "energyKcal", "nutritionalInfo")
    if isinstance(calories_raw, dict):
        calories_raw = _deep_get(calories_raw, "calories", "energy", "kcal")
    calories = _clean(str(calories_raw)) if calories_raw else ""

    tags_raw = item.get("labels") or item.get("tags") or item.get("dietaryInfo") or []
    if isinstance(tags_raw, list):
        tags = ", ".join(_extract_text(t) for t in tags_raw if _extract_text(t))
    else:
        tags = _extract_text(tags_raw)

    mod_flat, mod_summary, mod_tree = _parse_modifiers(item, item_currency)
    has_cust = bool(mod_flat) or bool(item.get("hasAttributes") or item.get("hasModifiers"))

    row = {
        "Restaurant": restaurant,
        "Menu": menu_name,
        "Category": category,
        "Subsection": "",
        "Item": name,
        "Description": desc,
        "Price": price_str,
        "Currency": item_currency,
        "Calories": calories,
        "Dietary / Tags": tags,
        "Badges": "",
        "Available": "No" if is_sold_out else "Yes",
        "Sold Out": "Yes" if is_sold_out else "No",
        "Has Customizations": "Yes" if has_cust else "No",
        "Modifier Groups Count": len(mod_tree),
        "Sides & Customizations Summary": mod_summary,
        "Item ID": item_id,
        "Menu ID": menu_id,
        "Category ID": category_id,
        "Subsection ID": "",
        "Image URL": image,
        "Item URL": "",
    }
    return row, mod_flat, mod_tree


def assemble_full_dataset(
    payloads: list[dict],
    source_url: str = "",
    source: str = "glovo",
) -> dict:
    """Assemble the unified dataset dict from one or more Glovo API payloads."""
    if not payloads:
        return _empty_dataset()

    primary = payloads[0]
    store_info = extract_store_info(primary, source_url)
    restaurant = store_info.get("Restaurant Name") or "glovo_restaurant"
    currency = store_info.get("Currency") or ""
    store_id = store_info.get("Store UUID") or ""

    menu_rows: list[dict] = []
    side_rows: list[dict] = []
    item_trees: dict[str, list[dict]] = {}
    seen: set[str] = set()

    for payload in payloads:
        data = payload.get("data") or payload
        store = data.get("store") or data
        # Sections can be at store.sections or data.sections or root .sections
        sections = (
            store.get("sections")
            or store.get("categories")
            or data.get("sections")
            or data.get("categories")
            or []
        )
        menu_name = _extract_text(_deep_get(store, "name")) or restaurant
        menu_id = _clean(_deep_get(store, "id", "storeId")) or store_id

        for sec in sections:
            if not isinstance(sec, dict):
                continue
            cat_name = _extract_text(_deep_get(sec, "title", "name", "categoryName"))
            cat_id = _clean(_deep_get(sec, "id", "categoryId", "uuid"))
            products = sec.get("products") or sec.get("items") or sec.get("dishes") or []
            for raw_item in products:
                if not isinstance(raw_item, dict):
                    continue
                result = _parse_item(
                    raw_item, restaurant, menu_name, menu_id,
                    cat_name, cat_id, currency, seen,
                )
                if result is None:
                    continue
                item_row, mod_flat, mod_tree = result
                item_id = item_row.get("Item ID") or ""
                menu_rows.append(item_row)

                if mod_flat and item_id:
                    side_rows.extend([
                        dict(r,
                             Restaurant=restaurant,
                             Menu=menu_name,
                             Category=cat_name,
                             Item=item_row["Item"],
                             **{"Item Price": item_row["Price"]})
                        for r in mod_flat
                    ])
                    item_trees[item_id] = mod_tree

    from ubereats_extractor.parser import build_category_summary, build_structure_rows
    category_rows = build_category_summary(menu_rows)
    structure_rows = build_structure_rows(menu_rows, item_trees)

    return {
        "platform": "glovo",
        "restaurant_name": restaurant,
        "store_uuid": store_id,
        "store_info": store_info,
        "menu_rows": menu_rows,
        "side_rows": side_rows,
        "structure_rows": structure_rows,
        "category_rows": category_rows,
        "item_trees": item_trees,
    }


def _empty_dataset() -> dict:
    return {
        "platform": "glovo",
        "restaurant_name": "",
        "store_uuid": "",
        "store_info": {},
        "menu_rows": [],
        "side_rows": [],
        "structure_rows": [],
        "category_rows": [],
        "item_trees": {},
    }
