"""Parser for Bolt Food API and DOM payloads.

Bolt Food uses a REST/GraphQL JSON API at food.bolt.eu. The restaurant page
loads a menu payload at paths like:
  GET /api/v1/restaurant/{restaurantId}/menu
  or embedded as window.__INITIAL_STATE__ / __NEXT_DATA__ in the HTML.

Canonical structure:
  payload.categories[].items[]
  payload.restaurant  (metadata)
  items have: name, description, price (integer cents), currency, imageUrl,
              is_available, is_sold_out, options[] (modifier groups)
  options have: title, choices[]: {title, price, is_default, is_sold_out}
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any


# ---------------------------------------------------------------------------
# Shared micro-utilities (duplicated here to keep the package self-contained)
# ---------------------------------------------------------------------------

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
        for key in ("name", "title", "text", "value", "label"):
            if val.get(key):
                return _extract_text(val[key])
    if isinstance(val, list):
        return _clean(", ".join(p for p in (_extract_text(x) for x in val) if p))
    return _clean(val)


def _fmt_price(cents: Any, currency: str = "") -> str:
    """Convert integer cents (Bolt Food format) to decimal string."""
    if cents in (None, ""):
        return ""
    try:
        v = float(cents)
    except (TypeError, ValueError):
        return _clean(cents)
    # Bolt Food stores prices in minor currency units (cents)
    return f"{v / 100:.2f}"


# ---------------------------------------------------------------------------
# Store / Restaurant metadata
# ---------------------------------------------------------------------------

def extract_store_info(payload: dict, source_url: str = "") -> dict[str, str]:
    """Extract metadata from a Bolt Food restaurant payload."""
    # Bolt wraps everything in payload.restaurant or payload.data.restaurant
    data = payload.get("data") or payload
    rest = data.get("restaurant") or data

    name = _extract_text(_deep_get(rest, "name", "restaurantName", "title"))
    rid = _clean(_deep_get(rest, "id", "restaurantId", "uuid"))
    currency = _clean(_deep_get(rest, "currency", "currencyCode", "currency_code"))
    address = _extract_text(_deep_get(rest, "address", "fullAddress", "location"))
    if isinstance(address, dict):
        address = _extract_text(address)
    city = _extract_text(_deep_get(rest, "city", "cityName"))
    country = _extract_text(_deep_get(rest, "country", "countryCode"))
    rating = _clean(_deep_get(rest, "rating", "ratingScore", "score"))
    review_count = _clean(_deep_get(rest, "reviewCount", "review_count", "ratingsCount"))
    categories = _extract_text(
        rest.get("categories") or rest.get("cuisines") or rest.get("tags") or ""
    )
    delivery_fee_raw = _deep_get(rest, "deliveryFee", "delivery_fee", "deliveryPrice")
    delivery_fee = ""
    if delivery_fee_raw is not None:
        delivery_fee = _fmt_price(delivery_fee_raw, currency)
    eta = _extract_text(_deep_get(rest, "deliveryTime", "eta", "etaMinutes"))
    if isinstance(eta, str) and eta.isdigit():
        eta = f"{eta} min"
    is_open = _clean(_deep_get(rest, "isOpen", "is_open", "open"))
    image = _clean(_deep_get(rest, "imageUrl", "image", "heroImage", "logo"))

    return {
        "Restaurant Name": name,
        "Store UUID": rid,
        "Store URL": source_url,
        "Currency": currency,
        "Price Range": _clean(_deep_get(rest, "priceRange", "price_range", "priceBracket")),
        "Rating": rating,
        "Review Count": review_count,
        "Cuisines / Categories": categories,
        "Is Open": str(is_open) if is_open else "",
        "Delivery ETA": str(eta) if eta else "",
        "Delivery / Service Fee": delivery_fee,
        "Full Address": str(address) if address else "",
        "City": city,
        "Country": country,
        "Hero Image URL": image,
        "Extraction Source": "bolt",
        "Scraped At (UTC)": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }


# ---------------------------------------------------------------------------
# Menu / items / modifiers
# ---------------------------------------------------------------------------

def _parse_modifiers(item: dict, currency: str) -> tuple[list[dict], str, list[dict]]:
    """Parse Bolt Food option groups (modifier groups) for one item."""
    groups_raw = (
        item.get("options")
        or item.get("modifiers")
        or item.get("optionGroups")
        or item.get("modifier_groups")
        or []
    )
    if not groups_raw:
        return [], "", []

    flat: list[dict] = []
    tree: list[dict] = []
    summaries: list[str] = []

    for grp in groups_raw:
        if not isinstance(grp, dict):
            continue
        g_title = _extract_text(_deep_get(grp, "title", "name", "category"))
        g_id = _clean(_deep_get(grp, "id", "uuid"))
        min_sel = grp.get("minSelections") or grp.get("min_selections") or grp.get("min_count") or 0
        max_sel = grp.get("maxSelections") or grp.get("max_selections") or grp.get("max_count")
        required = int(min_sel) > 0 if str(min_sel).isdigit() else False

        choices = grp.get("choices") or grp.get("items") or grp.get("options") or []
        opt_labels: list[str] = []
        opt_nodes: list[dict] = []

        for ch in choices:
            if not isinstance(ch, dict):
                continue
            ch_title = _extract_text(_deep_get(ch, "title", "name"))
            ch_id = _clean(_deep_get(ch, "id", "uuid"))
            ch_price_raw = _deep_get(ch, "price", "additionalPrice", "price_delta")
            ch_price = _fmt_price(ch_price_raw, currency) if ch_price_raw is not None else ""
            ch_sold_out = bool(ch.get("isSoldOut") or ch.get("is_sold_out") or ch.get("soldOut"))
            ch_default = bool(ch.get("isDefault") or ch.get("is_default") or ch.get("default"))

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
) -> dict | None:
    name = _extract_text(_deep_get(item, "name", "title"))
    if not name:
        return None

    item_id = _clean(_deep_get(item, "id", "uuid", "itemId"))
    sig = f"{category}|{item_id or name}"
    if sig in seen:
        return None
    seen.add(sig)

    price_raw = _deep_get(item, "price", "basePrice", "base_price")
    price_str = _fmt_price(price_raw, currency) if price_raw is not None else ""
    item_currency = _clean(_deep_get(item, "currency", "currencyCode")) or currency

    desc = _extract_text(_deep_get(item, "description", "shortDescription"))
    image = _clean(_deep_get(item, "imageUrl", "image", "photo", "image_url") or "")
    is_available = item.get("isAvailable") or item.get("is_available")
    is_sold_out = bool(item.get("isSoldOut") or item.get("is_sold_out") or item.get("soldOut"))
    if is_available is None:
        is_available = not is_sold_out

    calories = _clean(
        _deep_get(item, "calories", "calorie_count", "energyKcal") or ""
    )
    tags_raw = item.get("tags") or item.get("dietaryTags") or item.get("labels") or []
    tags = ", ".join(_extract_text(t) for t in (tags_raw if isinstance(tags_raw, list) else []))

    mod_flat, mod_summary, mod_tree = _parse_modifiers(item, item_currency)
    has_cust = bool(mod_flat) or bool(item.get("hasCustomizations") or item.get("has_options"))

    return {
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
        "Available": "Yes" if is_available else "No",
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
        "_mod_flat": mod_flat,
        "_mod_tree": mod_tree,
    }, mod_flat, mod_tree


def assemble_full_dataset(
    payloads: list[dict],
    source_url: str = "",
    source: str = "bolt",
) -> dict:
    """Assemble the unified dataset dict from one or more Bolt Food API payloads."""
    if not payloads:
        return _empty_dataset()

    primary = payloads[0]
    store_info = extract_store_info(primary, source_url)
    restaurant = store_info.get("Restaurant Name") or "bolt_restaurant"
    currency = store_info.get("Currency") or ""
    store_id = store_info.get("Store UUID") or ""

    menu_rows: list[dict] = []
    side_rows: list[dict] = []
    item_trees: dict[str, list[dict]] = {}
    seen: set[str] = set()

    for payload in payloads:
        data = payload.get("data") or payload
        # Bolt menus can be at data.categories, data.menu.categories, data.sections
        categories = (
            data.get("categories")
            or (data.get("menu") or {}).get("categories")
            or data.get("sections")
            or []
        )
        menu_name = _extract_text(_deep_get(data, "menuName", "menu_name", "title")) or "Menu"
        menu_id = _clean(_deep_get(data, "menuId", "menu_id", "id")) or store_id

        for cat in categories:
            if not isinstance(cat, dict):
                continue
            cat_name = _extract_text(_deep_get(cat, "name", "title", "category"))
            cat_id = _clean(_deep_get(cat, "id", "uuid", "categoryId"))
            items_raw = cat.get("items") or cat.get("products") or cat.get("dishes") or []
            for raw_item in items_raw:
                if not isinstance(raw_item, dict):
                    continue
                result = _parse_item(
                    raw_item, restaurant, menu_name, menu_id,
                    cat_name, cat_id, currency, seen,
                )
                if result is None:
                    continue
                if isinstance(result, tuple):
                    item_row, mod_flat, mod_tree = result
                else:
                    item_row = result
                    mod_flat, mod_tree = [], []

                item_id = item_row.get("Item ID") or ""
                # Strip internal keys before storing
                clean_row = {k: v for k, v in item_row.items() if not k.startswith("_")}
                menu_rows.append(clean_row)

                if mod_flat and item_id:
                    side_rows.extend([
                        dict(r, Restaurant=restaurant, Menu=menu_name, Category=cat_name,
                             Item=item_row["Item"], Item_Price=item_row["Price"],
                             **{"Item Price": item_row["Price"]})
                        for r in mod_flat
                    ])
                    item_trees[item_id] = mod_tree

    from ubereats_extractor.parser import build_category_summary, build_structure_rows
    category_rows = build_category_summary(menu_rows)
    structure_rows = build_structure_rows(menu_rows, item_trees)

    return {
        "platform": "bolt",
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
        "platform": "bolt",
        "restaurant_name": "",
        "store_uuid": "",
        "store_info": {},
        "menu_rows": [],
        "side_rows": [],
        "structure_rows": [],
        "category_rows": [],
        "item_trees": {},
    }
