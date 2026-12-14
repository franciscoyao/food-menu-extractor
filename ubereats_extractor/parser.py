"""Multi-shape JSON parser for Uber Eats store, menu, and item customization payloads."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from .models import LOCALE_BY_COUNTRY_PATH, ZERO_DECIMAL_CURRENCIES


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def deep_get(d: Any, *keys: str) -> Any:
    if not isinstance(d, dict):
        return None
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None


def extract_text(val: Any) -> str:
    """Extract readable text from plain strings, lists, or Uber rich-text objects."""
    if val is None:
        return ""
    if isinstance(val, str):
        return clean_text(val)
    if isinstance(val, dict):
        for key in ("text", "title", "value", "label", "accessibilityText"):
            if key in val and val[key]:
                return extract_text(val[key])
        rich = val.get("richTextElements")
        if isinstance(rich, list):
            parts = [extract_text(el) for el in rich]
            return clean_text(" ".join(p for p in parts if p))
    if isinstance(val, list):
        parts = [extract_text(x) for x in val]
        return clean_text(", ".join(p for p in parts if p))
    return clean_text(val)


def _format_amount(amount: Any, currency_code: str = "") -> tuple[str, str]:
    if amount is None or amount == "" or isinstance(amount, bool):
        return "", currency_code
    try:
        numeric = float(amount)
    except (TypeError, ValueError):
        return clean_text(amount), currency_code

    currency = (currency_code or "").upper()
    if isinstance(amount, int) or numeric.is_integer():
        divisor = 1 if currency in ZERO_DECIMAL_CURRENCIES else 100
        value = numeric / divisor
        if divisor == 1:
            return f"{int(round(value))}", currency_code
        return f"{value:.2f}", currency_code
    return f"{numeric:.2f}", currency_code


def parse_price(price: Any, default_currency: str = "") -> tuple[str, str]:
    """Return (price_string, currency_code) from any Uber Eats price structure."""
    if price is None:
        return "", default_currency
    if isinstance(price, (int, float)) and not isinstance(price, bool):
        return _format_amount(price, default_currency)
    if isinstance(price, dict):
        currency = deep_get(price, "currencyCode", "currency") or default_currency
        for key in ("amount", "value", "amountE5"):
            if key in price and price[key] is not None:
                if key == "amountE5":
                    try:
                        return f"{float(price[key]) / 100000:.2f}", currency
                    except (TypeError, ValueError):
                        pass
                return _format_amount(price[key], currency)
        if "price" in price and price["price"] is not None:
            return parse_price(price["price"], currency)
        for text_key in ("formatted", "displayValue", "text"):
            if price.get(text_key):
                return parse_price(price[text_key], currency)
        return "", currency
    if isinstance(price, str):
        txt = clean_text(price)
        m = re.search(r"([+-]?\d+(?:[.,]\d{1,2})?)", txt)
        if m:
            num = m.group(1).replace(",", ".")
            try:
                return f"{float(num):.2f}", default_currency
            except ValueError:
                return txt, default_currency
        return txt, default_currency
    return "", default_currency


def price_float(price_str: Any) -> float | None:
    if price_str in (None, ""):
        return None
    try:
        return float(str(price_str).replace(",", "."))
    except ValueError:
        return None


def unwrap_data(payload: Any) -> dict:
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data")
    return data if isinstance(data, dict) else payload


def unwrap_item(obj: Any) -> dict | None:
    if not isinstance(obj, dict):
        return None
    for wrapper in ("payload", "item", "catalogItem", "menuItem"):
        inner = obj.get(wrapper)
        if isinstance(inner, dict) and (
            deep_get(inner, "title", "name", "uuid", "price", "catalogItems") is not None
        ):
            merged = dict(inner)
            if obj.get("uuid") and not merged.get("uuid"):
                merged["uuid"] = obj["uuid"]
            return merged
    return obj


def detect_locale_from_url(url: str) -> str:
    try:
        parts = [p.lower() for p in urlparse(url).path.split("/") if p]
        if parts and parts[0] in LOCALE_BY_COUNTRY_PATH:
            return LOCALE_BY_COUNTRY_PATH[parts[0]]
    except Exception:
        pass
    return "en-US"


# --------------------------------------------------------------------------- #
# Store / Restaurant Metadata Extraction
# --------------------------------------------------------------------------- #

def _format_location(loc: Any) -> dict[str, str]:
    if not isinstance(loc, dict):
        return {}
    formatted = clean_text(loc.get("address"))
    street = clean_text(deep_get(loc, "streetAddress", "address1", "address"))
    address2 = clean_text(deep_get(loc, "address2", "address_2", "unit"))
    city = clean_text(deep_get(loc, "city"))
    state = clean_text(deep_get(loc, "region", "state"))
    postal = clean_text(deep_get(loc, "postalCode", "postal_code", "zipCode"))
    country = clean_text(deep_get(loc, "country"))
    lat = deep_get(loc, "latitude", "lat")
    lng = deep_get(loc, "longitude", "lng", "lon")

    if formatted and city and city.lower() in formatted.lower():
        full_address = formatted if (not country or country in formatted) else f"{formatted}, {country}"
    else:
        full_parts = [p for p in [street or formatted, address2, city, state, postal, country] if p]
        full_address = ", ".join(dict.fromkeys(full_parts))
    return {
        "Full Address": full_address,
        "Street Address": street,
        "City": city,
        "State / Region": state,
        "Postal Code": postal,
        "Country": country,
        "Latitude": str(lat) if lat is not None else "",
        "Longitude": str(lng) if lng is not None else "",
    }


def _format_time_val(val: Any) -> str:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        mins = int(round(val))
        if 0 <= mins <= 1440:
            return f"{mins // 60:02d}:{mins % 60:02d}"
    return clean_text(val)


def _format_hours(hours: Any) -> str:
    if not hours:
        return ""
    if isinstance(hours, str):
        return clean_text(hours)
    if isinstance(hours, list):
        chunks = []
        for entry in hours:
            if not isinstance(entry, dict):
                chunks.append(clean_text(entry))
                continue
            days = extract_text(deep_get(entry, "days", "dayRange", "dayOfWeek", "title"))
            periods = entry.get("sectionHours") or entry.get("periods") or entry.get("hours") or []
            if isinstance(periods, list) and periods:
                p_strs = []
                for p in periods:
                    if isinstance(p, dict):
                        start = _format_time_val(deep_get(p, "startTime", "open", "start"))
                        end = _format_time_val(deep_get(p, "endTime", "close", "end"))
                        title = extract_text(deep_get(p, "sectionTitle", "title"))
                        span = f"{start}-{end}" if (start or end) else ""
                        if title and span:
                            p_strs.append(f"{title}: {span}")
                        elif span or title:
                            p_strs.append(span or title)
                joined = ", ".join(p_strs)
                chunks.append(f"{days}: {joined}" if days and joined else (joined or days))
            else:
                start = _format_time_val(deep_get(entry, "startTime", "open"))
                end = _format_time_val(deep_get(entry, "endTime", "close"))
                span = f"{start}-{end}" if (start or end) else ""
                chunks.append(f"{days}: {span}" if days and span else (span or days))
        return " | ".join(c for c in chunks if c)
    if isinstance(hours, dict):
        return clean_text(json.dumps(hours, ensure_ascii=False))
    return ""


def extract_store_info(payload: dict, source_url: str = "", source: str = "api") -> dict[str, str]:
    """Extract comprehensive restaurant metadata from a getStoreV1 payload."""
    data = unwrap_data(payload)
    name = extract_text(deep_get(data, "title", "name", "storeName"))
    store_uuid = clean_text(deep_get(data, "storeUuid", "uuid", "id"))
    currency = clean_text(deep_get(data, "currencyCode", "currency"))
    canonical = clean_text(deep_get(data, "canonicalUrl", "shareUrl", "url")) or source_url

    rating_obj = data.get("rating") if isinstance(data.get("rating"), dict) else {}
    rating_val = deep_get(rating_obj, "ratingValue", "rating", "score")
    if rating_val is None and not isinstance(data.get("rating"), dict):
        rating_val = data.get("rating")
    review_count = deep_get(rating_obj, "reviewCount", "review_count", "count")
    if not review_count:
        review_count = extract_text(
            rating_obj.get("reviewCountDisplay") or rating_obj.get("review_count_display")
        )

    cuisines = extract_text(deep_get(data, "cuisineList", "categories", "cuisines", "tags"))
    price_bucket = clean_text(deep_get(data, "priceBucket", "priceRange", "price_range"))
    phone = clean_text(deep_get(data, "phoneNumber", "phone"))

    eta = extract_text(
        deep_get(data, "etaRange", "deliveryTime", "eta")
        or deep_get(data.get("storeInfoSummary") or {}, "etaRange")
    )
    fare = data.get("fareInfo") or {}
    delivery_fee = ""
    if isinstance(fare, dict):
        fee_val = deep_get(fare, "serviceFee", "deliveryFee", "totalFee")
        if fee_val is not None:
            delivery_fee, _ = parse_price(fee_val, currency)
        elif fare.get("text"):
            delivery_fee = extract_text(fare["text"])

    is_open = deep_get(data, "isOpen", "is_open")
    is_orderable = deep_get(data, "isOrderable", "is_orderable")
    hours_text = _format_hours(data.get("hours"))

    menus_raw = data.get("sections") or data.get("menus") or []
    menu_names = [
        extract_text(deep_get(m, "title", "name"))
        for m in menus_raw
        if isinstance(m, dict) and extract_text(deep_get(m, "title", "name"))
    ]

    hero_img = data.get("heroImageUrls") or data.get("heroImageUrl") or ""
    if isinstance(hero_img, list) and hero_img:
        last_img = hero_img[-1]
        hero_img = last_img.get("url", "") if isinstance(last_img, dict) else str(last_img)
    elif isinstance(hero_img, dict):
        hero_img = deep_get(hero_img, "url", "href") or ""

    loc = _format_location(data.get("location"))

    return {
        "Restaurant Name": name,
        "Store UUID": store_uuid,
        "Store URL": canonical,
        "Currency": currency,
        "Price Range": price_bucket,
        "Rating": str(rating_val) if rating_val is not None else "",
        "Review Count": str(review_count) if review_count is not None else "",
        "Cuisines / Categories": cuisines,
        "Menus Available": ", ".join(dict.fromkeys(menu_names)),
        "Is Open": str(is_open) if is_open is not None else "",
        "Is Orderable": str(is_orderable) if is_orderable is not None else "",
        "Delivery ETA": eta,
        "Delivery / Service Fee": delivery_fee,
        "Phone": phone,
        "Hours": hours_text,
        "Full Address": loc.get("Full Address", ""),
        "Street Address": loc.get("Street Address", ""),
        "City": loc.get("City", ""),
        "State / Region": loc.get("State / Region", ""),
        "Postal Code": loc.get("Postal Code", ""),
        "Country": loc.get("Country", ""),
        "Latitude": loc.get("Latitude", ""),
        "Longitude": loc.get("Longitude", ""),
        "Hero Image URL": clean_text(hero_img),
        "Extraction Source": source,
        "Scraped At (UTC)": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }


# --------------------------------------------------------------------------- #
# Customization / Sides Extraction (Recursive for Nested Child Options)
# --------------------------------------------------------------------------- #

def _extract_group_list(obj: Any) -> list[dict]:
    if not isinstance(obj, dict):
        return []
    for key in (
        "customizationsList",
        "customizations",
        "childCustomizationList",
        "childCustomizations",
        "modifierGroups",
        "optionGroups",
    ):
        val = obj.get(key)
        if isinstance(val, list) and val:
            return [g for g in val if isinstance(g, dict)]
    return []


def parse_customizations(
    item_payload: dict,
    default_currency: str = "",
) -> tuple[list[dict[str, Any]], str, list[dict[str, Any]]]:
    """
    Parse all modifier groups, side options, and nested child customizations.

    Returns:
      (flat_option_records, summary_string, hierarchical_group_tree)
    """
    data = unwrap_data(item_payload)
    inner = unwrap_item(data) or data
    groups = _extract_group_list(inner) or _extract_group_list(data)
    if not groups:
        return [], "", []

    records: list[dict[str, Any]] = []
    top_summaries: list[str] = []

    def walk_groups(
        group_list: list[dict],
        parent_group: str = "",
        parent_option: str = "",
        depth: int = 0,
    ) -> list[dict[str, Any]]:
        tree_nodes: list[dict[str, Any]] = []
        for grp in group_list:
            grp_title = extract_text(deep_get(grp, "title", "name", "displayName")) or "Options"
            grp_uuid = clean_text(deep_get(grp, "uuid", "id"))
            min_perm = grp.get("minPermitted")
            if min_perm is None:
                min_perm = grp.get("minSelections")
            max_perm = grp.get("maxPermitted")
            if max_perm is None:
                max_perm = grp.get("maxSelections")
            required = bool(min_perm and str(min_perm).isdigit() and int(min_perm) > 0)

            options = (
                grp.get("options")
                or grp.get("customizationOptions")
                or grp.get("choices")
                or []
            )
            opt_labels: list[str] = []
            opt_nodes: list[dict[str, Any]] = []

            for opt in options:
                if not isinstance(opt, dict):
                    continue
                opt_title = extract_text(deep_get(opt, "title", "name"))
                if not opt_title:
                    continue
                opt_uuid = clean_text(deep_get(opt, "uuid", "id"))
                opt_price_raw = deep_get(opt, "price", "priceTag", "displayPrice")
                opt_price_str, opt_cur = parse_price(opt_price_raw, default_currency)

                qty = opt.get("quantity") if isinstance(opt.get("quantity"), dict) else {}
                default_qty = deep_get(opt, "defaultQuantity")
                if default_qty is None:
                    default_qty = qty.get("default")
                opt_min_qty = deep_get(opt, "minPermitted")
                if opt_min_qty is None:
                    opt_min_qty = qty.get("min")
                opt_max_qty = deep_get(opt, "maxPermitted")
                if opt_max_qty is None:
                    opt_max_qty = qty.get("max")
                opt_sold_out = bool(opt.get("isSoldOut", False))

                records.append({
                    "Currency": opt_cur or default_currency,
                    "Modifier Group": grp_title,
                    "Required": "Yes" if required else "No",
                    "Min Selections": "" if min_perm is None else str(min_perm),
                    "Max Selections": "" if max_perm is None else str(max_perm),
                    "Option": opt_title,
                    "Option Price": opt_price_str,
                    "Default Qty": "" if default_qty is None else str(default_qty),
                    "Option Min Qty": "" if opt_min_qty is None else str(opt_min_qty),
                    "Option Max Qty": "" if opt_max_qty is None else str(opt_max_qty),
                    "Option Sold Out": "Yes" if opt_sold_out else "No",
                    "Parent Group": parent_group,
                    "Parent Option": parent_option,
                    "Depth": str(depth),
                    "Group ID": grp_uuid,
                    "Option ID": opt_uuid,
                })

                p_val = price_float(opt_price_str)
                if p_val is not None and p_val > 0:
                    opt_labels.append(f"{opt_title} (+{opt_price_str})")
                else:
                    opt_labels.append(opt_title)

                child_groups = _extract_group_list(opt)
                children_tree = (
                    walk_groups(
                        child_groups,
                        parent_group=grp_title,
                        parent_option=opt_title,
                        depth=depth + 1,
                    )
                    if child_groups
                    else []
                )
                opt_nodes.append({
                    "id": opt_uuid,
                    "title": opt_title,
                    "price": opt_price_str,
                    "currency": opt_cur or default_currency,
                    "sold_out": opt_sold_out,
                    "default_qty": default_qty,
                    "children": children_tree,
                })

            if depth == 0 and opt_labels:
                req_tag = "Required" if required else "Optional"
                bounds = []
                if min_perm is not None:
                    bounds.append(f"min {min_perm}")
                if max_perm is not None:
                    bounds.append(f"max {max_perm}")
                rule = f"{req_tag}, {', '.join(bounds)}" if bounds else req_tag
                top_summaries.append(f"[{rule}] {grp_title}: {', '.join(opt_labels)}")

            tree_nodes.append({
                "id": grp_uuid,
                "title": grp_title,
                "required": required,
                "min": min_perm,
                "max": max_perm,
                "options": opt_nodes,
            })
        return tree_nodes

    tree = walk_groups(groups)
    return records, " | ".join(top_summaries), tree


# --------------------------------------------------------------------------- #
# Menu / Category / Subsection / Item Extraction
# --------------------------------------------------------------------------- #

def _extract_nutrition_and_tags(item: dict) -> tuple[str, str, str]:
    calories = ""
    nut = item.get("nutritionalInfo")
    if isinstance(nut, dict):
        cal_obj = deep_get(nut, "calories", "energy")
        if isinstance(cal_obj, dict):
            lo = cal_obj.get("lowerRange")
            hi = cal_obj.get("upperRange")
            disp = extract_text(cal_obj.get("displayString") or cal_obj.get("text"))
            if disp:
                calories = disp
            elif lo is not None and hi is not None and lo != hi:
                calories = f"{lo}-{hi} cal"
            elif lo is not None or hi is not None:
                calories = f"{lo if lo is not None else hi} cal"
        elif cal_obj is not None:
            calories = extract_text(cal_obj)
    if not calories:
        calories = extract_text(deep_get(item, "calories", "calorieText"))

    tags: list[str] = []
    for k in ("dietaryLabels", "itemTags", "dietaryInfo", "tags", "allergens"):
        val = item.get(k)
        if isinstance(val, list):
            for el in val:
                t = extract_text(el)
                if t:
                    tags.append(t)
        elif isinstance(val, str) and val.strip():
            tags.append(clean_text(val))

    badges: list[str] = []
    for k in ("endorsements", "badges", "itemAttributes"):
        val = item.get(k)
        if isinstance(val, list):
            for el in val:
                t = extract_text(el)
                if t:
                    badges.append(t)
    analytics = item.get("catalogItemAnalyticsData")
    if isinstance(analytics, dict):
        endorsement = analytics.get("endorsementMetadata")
        if isinstance(endorsement, dict) and endorsement.get("endorsementType"):
            badges.append(clean_text(str(endorsement["endorsementType"]).replace("_", " ").title()))
    attr_info = item.get("itemAttributeInfo")
    if isinstance(attr_info, dict) and attr_info.get("dietaryLabels"):
        for el in attr_info["dietaryLabels"] or []:
            t = extract_text(el)
            if t:
                tags.append(t)
    if item.get("isPopular"):
        badges.append("Popular")

    return calories, ", ".join(dict.fromkeys(tags)), ", ".join(dict.fromkeys(badges))


def _iter_section_payload_items(entry: dict) -> tuple[str, list[dict]]:
    if not isinstance(entry, dict):
        return "", []
    payload = entry.get("payload")
    if isinstance(payload, dict):
        for subkey in (
            "standardItemsPayload",
            "regularCarouselPayload",
            "horizontalGridPayload",
            "featuredItemsPayload",
            "verticalGridPayload",
        ):
            block = payload.get(subkey)
            if isinstance(block, dict):
                cat_title = extract_text(deep_get(block, "title", "name", "heading"))
                items = block.get("catalogItems") or block.get("items") or []
                if isinstance(items, list):
                    return cat_title, [x for x in items if isinstance(x, dict)]

        if isinstance(payload.get("catalogItems"), list):
            cat_title = extract_text(deep_get(payload, "title", "name"))
            return cat_title, [x for x in payload["catalogItems"] if isinstance(x, dict)]

        for val in payload.values():
            if isinstance(val, dict) and isinstance(val.get("catalogItems"), list):
                cat_title = extract_text(deep_get(val, "title", "name"))
                return cat_title, [x for x in val["catalogItems"] if isinstance(x, dict)]

        if deep_get(payload, "title", "name") is not None and (
            "price" in payload or "priceTagline" in payload or "itemDescription" in payload
        ):
            return "", [payload]

    if deep_get(entry, "title", "name") is not None and (
        "price" in entry or "priceTagline" in entry or "itemDescription" in entry
    ):
        return "", [entry]
    return "", []


def extract_menu_from_store_payload(
    payload: dict,
    forced_menu_name: str = "",
    forced_menu_uuid: str = "",
) -> tuple[
    str,
    str,
    str,
    list[dict[str, Any]],
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
]:
    """
    Extract menu items from a `getStoreV1` payload.

    Returns:
      (restaurant, store_uuid, currency, items, embedded_side_records, embedded_trees)
    """
    data = unwrap_data(payload)
    restaurant = extract_text(deep_get(data, "title", "name", "storeName"))
    store_uuid = clean_text(deep_get(data, "storeUuid", "uuid", "id"))
    currency = clean_text(deep_get(data, "currencyCode", "currency"))

    items_map: dict[str, dict] = {}
    for key in ("catalogItemsMap", "itemsMap", "items", "itemMap"):
        m = data.get(key)
        if isinstance(m, dict):
            for k, v in m.items():
                if isinstance(v, dict):
                    items_map[k] = v

    sections_list = data.get("sections") or []
    menus_list = data.get("menus") or []
    title_by_uuid: dict[str, str] = {}
    for sec in sections_list:
        if isinstance(sec, dict):
            su = sec.get("uuid") or sec.get("id") or sec.get("section_id")
            st = extract_text(deep_get(sec, "title", "name"))
            if su and st:
                title_by_uuid[su] = st

    subsections_map = data.get("subsectionsMap") or {}
    sub_title_by_uuid: dict[str, str] = {}
    if isinstance(subsections_map, dict):
        for sub_uuid, sub_obj in subsections_map.items():
            if isinstance(sub_obj, dict):
                st = extract_text(deep_get(sub_obj, "title", "name"))
                if st:
                    sub_title_by_uuid[sub_uuid] = st

    active_menu_name = forced_menu_name
    if not active_menu_name and sections_list:
        for sec in sections_list:
            if isinstance(sec, dict) and (sec.get("isSelected") or sec.get("isActive")):
                active_menu_name = extract_text(deep_get(sec, "title", "name"))
                if active_menu_name:
                    break
    if not active_menu_name and len(sections_list) == 1 and isinstance(sections_list[0], dict):
        active_menu_name = extract_text(deep_get(sections_list[0], "title", "name"))

    items_out: list[dict[str, Any]] = []
    embedded_customs: dict[str, list[dict[str, Any]]] = {}
    embedded_trees: dict[str, list[dict[str, Any]]] = {}
    seen: set[str] = set()

    def add_item(
        menu_name: str,
        menu_uuid: str,
        category_name: str,
        category_uuid: str,
        subsection_name: str,
        subsection_uuid: str,
        raw_item: dict,
    ) -> None:
        item = unwrap_item(raw_item)
        if not isinstance(item, dict):
            return
        title = extract_text(deep_get(item, "title", "name"))
        if not title:
            return

        item_uuid = clean_text(deep_get(item, "uuid", "id", "itemId", "item_id", "menuItemUuid"))
        api_sec_id = clean_text(deep_get(item, "sectionUuid", "sectionId") or menu_uuid)
        api_sub_id = clean_text(deep_get(item, "subsectionUuid", "subsectionId") or category_uuid)
        sec_id = clean_text(category_uuid or api_sec_id)
        sub_id = clean_text(subsection_uuid or api_sub_id)
        sub_name = subsection_name or (sub_title_by_uuid.get(sub_id, "") if sub_id != sec_id else "")

        price_raw = deep_get(item, "price", "priceTagline", "priceTag", "displayPrice", "fullPrice", "price_formatted")
        price_str, item_cur = parse_price(price_raw, currency)

        desc = extract_text(deep_get(item, "itemDescription", "description"))
        image = deep_get(item, "imageUrl", "image", "imageURL", "image_url") or ""
        if isinstance(image, dict):
            image = deep_get(image, "url", "href") or ""
        item_url = clean_text(deep_get(item, "canonicalUrl", "shareUrl", "url"))

        calories, dietary_tags, badges = _extract_nutrition_and_tags(item)
        is_sold_out = bool(item.get("isSoldOut", item.get("is_sold_out", False)))
        is_available = item.get("isAvailable", item.get("is_available"))
        if is_available is None:
            is_available = not is_sold_out

        inline_custs, inline_summary, inline_tree = parse_customizations(item, item_cur or currency)
        has_cust = item.get("hasCustomizations")
        if has_cust is None:
            has_cust = bool(inline_custs)

        sig = f"{menu_name}|{category_name}|{sub_name}|{item_uuid or title}|{price_str}"
        if sig in seen:
            return
        seen.add(sig)

        if inline_custs and item_uuid:
            embedded_customs[item_uuid] = inline_custs
            embedded_trees[item_uuid] = inline_tree

        items_out.append({
            "Restaurant": restaurant,
            "Menu": menu_name or "Main Menu",
            "Category": category_name or "Uncategorized",
            "Subsection": sub_name,
            "Item": title,
            "Description": desc,
            "Price": price_str,
            "Currency": item_cur or currency,
            "Calories": calories,
            "Dietary / Tags": dietary_tags,
            "Badges": badges,
            "Available": "Yes" if is_available else "No",
            "Sold Out": "Yes" if is_sold_out else "No",
            "Has Customizations": "Yes" if has_cust else ("No" if has_cust is False else "Unknown"),
            "Modifier Groups Count": len(inline_tree),
            "Sides & Customizations Summary": inline_summary,
            "Item ID": item_uuid,
            "Menu ID": menu_uuid,
            "Category ID": sec_id,
            "Subsection ID": sub_id,
            "Image URL": clean_text(image),
            "Item URL": item_url,
            "_has_cust_raw": item.get("hasCustomizations"),
            "_api_section_uuid": api_sec_id,
            "_api_subsection_uuid": api_sub_id,
        })

    # Strategy A: `catalogSectionsMap`
    csm = data.get("catalogSectionsMap")
    if isinstance(csm, dict) and csm:
        for sec_uuid, entries in csm.items():
            if not isinstance(entries, list):
                continue
            mapped_title = title_by_uuid.get(sec_uuid, "")
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                block_cat_uuid = clean_text(deep_get(entry, "catalogSectionUUID", "uuid")) or sec_uuid
                block_cat_title, block_items = _iter_section_payload_items(entry)
                if block_cat_title:
                    menu_name = mapped_title or active_menu_name or "Main Menu"
                    cat_name = block_cat_title
                    menu_uuid = forced_menu_uuid or sec_uuid
                else:
                    menu_name = mapped_title or active_menu_name or "Main Menu"
                    cat_name = mapped_title or extract_text(entry.get("title")) or "Menu"
                    menu_uuid = forced_menu_uuid or sec_uuid

                for it in block_items:
                    ref_uuid = it.get("uuid")
                    resolved = dict(items_map[ref_uuid], **it) if (ref_uuid and ref_uuid in items_map) else it
                    add_item(menu_name, menu_uuid, cat_name, block_cat_uuid, "", "", resolved)

    # Strategy B: `menus[].categories[].items`
    if not items_out and isinstance(menus_list, list) and menus_list:
        for menu in menus_list:
            if not isinstance(menu, dict):
                continue
            m_name = extract_text(deep_get(menu, "title", "name")) or active_menu_name or "Main Menu"
            m_uuid = clean_text(deep_get(menu, "uuid", "id", "menu_id"))
            for cat in menu.get("categories") or menu.get("sections") or []:
                if not isinstance(cat, dict):
                    continue
                c_name = extract_text(deep_get(cat, "title", "name")) or "Uncategorized"
                c_uuid = clean_text(deep_get(cat, "uuid", "id", "category_id", "section_id"))
                for it in cat.get("items") or cat.get("itemRefs") or cat.get("catalogItems") or []:
                    if not isinstance(it, dict):
                        continue
                    ref_uuid = it.get("uuid")
                    resolved = items_map.get(ref_uuid, it) if ref_uuid else it
                    add_item(m_name, m_uuid, c_name, c_uuid, "", "", resolved)

    # Strategy C: `sections[].itemRefs` / `sections[].items`
    if not items_out and isinstance(sections_list, list):
        for sec in sections_list:
            if not isinstance(sec, dict):
                continue
            c_name = extract_text(deep_get(sec, "title", "name")) or "Menu"
            c_uuid = clean_text(deep_get(sec, "uuid", "id", "section_id"))
            for ref in sec.get("itemRefs") or sec.get("items") or []:
                if not isinstance(ref, dict):
                    continue
                ref_uuid = ref.get("uuid")
                resolved = items_map.get(ref_uuid, ref) if ref_uuid else ref
                add_item(active_menu_name or "Main Menu", forced_menu_uuid, c_name, c_uuid, "", "", resolved)

    # Strategy D: raw `items_map`
    if not items_out and items_map:
        for _k, it in items_map.items():
            c_name = extract_text(deep_get(it, "sectionTitle", "section", "category")) or "Menu"
            add_item(active_menu_name or "Main Menu", forced_menu_uuid, c_name, "", "", "", it)

    # Strategy E: recursive sweep last resort
    if not items_out:
        for cand in _recursive_item_sweep(data):
            add_item(
                active_menu_name or "Main Menu",
                forced_menu_uuid,
                cand.get("__section", "") or "Menu",
                "",
                "",
                "",
                cand,
            )

    return restaurant, store_uuid, currency, items_out, embedded_customs, embedded_trees


def _recursive_item_sweep(node: Any, section: str = "") -> list[dict]:
    found: list[dict] = []
    if isinstance(node, dict):
        title = deep_get(node, "title", "name")
        has_price = any(k in node for k in ("price", "priceTag", "displayPrice", "priceTagline"))
        if title and has_price and isinstance(title, (str, dict)):
            item = dict(node)
            item["__section"] = section
            found.append(item)
        new_section = section
        if title and not has_price:
            t_str = extract_text(title)
            if t_str and len(t_str) < 80:
                new_section = t_str
        for v in node.values():
            found.extend(_recursive_item_sweep(v, new_section))
    elif isinstance(node, list):
        for v in node:
            found.extend(_recursive_item_sweep(v, section))
    return found


def build_category_summary(menu_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for r in menu_rows:
        grouped.setdefault((r.get("Restaurant", ""), r.get("Menu", ""), r.get("Category", "")), []).append(r)

    summary: list[dict[str, Any]] = []
    for (rest, menu, cat), items in grouped.items():
        prices = [p for p in (price_float(it.get("Price", "")) for it in items) if p is not None]
        cust_count = sum(1 for it in items if it.get("Has Customizations") == "Yes")
        currency = next((it.get("Currency", "") for it in items if it.get("Currency")), "")
        summary.append({
            "Restaurant": rest,
            "Menu": menu,
            "Category": cat,
            "Item Count": len(items),
            "Customizable Items": cust_count,
            "Min Price": f"{min(prices):.2f}" if prices else "",
            "Max Price": f"{max(prices):.2f}" if prices else "",
            "Avg Price": f"{sum(prices) / len(prices):.2f}" if prices else "",
            "Currency": currency,
        })
    return summary


def build_structure_rows(
    menu_rows: list[dict[str, Any]],
    item_trees: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Build a top-down hierarchical outline (Menu -> Category -> Item -> Group -> Option)."""
    rows: list[dict[str, Any]] = []
    seen_menus: set[str] = set()
    seen_cats: set[tuple[str, str]] = set()

    def walk_tree(
        menu: str,
        cat: str,
        sub: str,
        item_name: str,
        groups: list[dict[str, Any]],
        depth: int = 0,
    ) -> None:
        indent = "  " * depth
        for g in groups:
            rule = f"Required (min {g.get('min') or 1}" if g.get("required") else "Optional ("
            if g.get("max") is not None:
                rule += f", max {g['max']})" if g.get("required") else f"max {g['max']})"
            elif not g.get("required"):
                rule = "Optional"
            else:
                rule += ")"
            rows.append({
                "Level": f"{indent}Modifier Group",
                "Menu": menu,
                "Category": cat,
                "Subsection": sub,
                "Item": item_name,
                "Modifier Group": g["title"],
                "Option": "",
                "Required / Rule": rule,
                "Price": "",
                "Currency": "",
                "Notes / Description": "",
            })
            for opt in g.get("options") or []:
                rows.append({
                    "Level": f"{indent}  Option",
                    "Menu": menu,
                    "Category": cat,
                    "Subsection": sub,
                    "Item": item_name,
                    "Modifier Group": g["title"],
                    "Option": opt["title"],
                    "Required / Rule": "Sold Out" if opt.get("sold_out") else "",
                    "Price": opt.get("price", ""),
                    "Currency": opt.get("currency", ""),
                    "Notes / Description": "",
                })
                if opt.get("children"):
                    walk_tree(menu, cat, sub, item_name, opt["children"], depth + 1)

    for item in menu_rows:
        menu = item.get("Menu", "Main Menu")
        cat = item.get("Category", "Uncategorized")
        sub = item.get("Subsection", "")
        if menu not in seen_menus:
            seen_menus.add(menu)
            rows.append({
                "Level": "Menu",
                "Menu": menu,
                "Category": "",
                "Subsection": "",
                "Item": "",
                "Modifier Group": "",
                "Option": "",
                "Required / Rule": "",
                "Price": "",
                "Currency": "",
                "Notes / Description": "",
            })
        if (menu, cat) not in seen_cats:
            seen_cats.add((menu, cat))
            rows.append({
                "Level": "Category",
                "Menu": menu,
                "Category": cat,
                "Subsection": "",
                "Item": "",
                "Modifier Group": "",
                "Option": "",
                "Required / Rule": "",
                "Price": "",
                "Currency": "",
                "Notes / Description": "",
            })
        rows.append({
            "Level": "Item",
            "Menu": menu,
            "Category": cat,
            "Subsection": sub,
            "Item": item.get("Item", ""),
            "Modifier Group": "",
            "Option": "",
            "Required / Rule": "Sold Out" if item.get("Sold Out") == "Yes" else "Available",
            "Price": item.get("Price", ""),
            "Currency": item.get("Currency", ""),
            "Notes / Description": item.get("Description", ""),
        })
        item_key = item.get("Item ID") or f"{menu}|{cat}|{item.get('Item', '')}"
        tree = item_trees.get(item_key) or []
        if tree:
            walk_tree(menu, cat, sub, item.get("Item", ""), tree)

    return rows


def assemble_full_dataset(
    store_payloads: list[dict[str, Any]],
    item_detail_payloads: dict[str, dict[str, Any]] | None = None,
    source_url: str = "",
    source: str = "api",
) -> dict[str, Any]:
    """Combine `getStoreV1` payloads and `getMenuItemV1` details into all export tables."""
    item_detail_payloads = item_detail_payloads or {}
    primary_payload = store_payloads[0] if store_payloads else {}
    store_info = extract_store_info(primary_payload, source_url=source_url, source=source)

    all_menu_rows: list[dict[str, Any]] = []
    all_side_rows: list[dict[str, Any]] = []
    item_trees: dict[str, list[dict[str, Any]]] = {}
    seen_item_sigs: set[str] = set()
    currency_default = store_info.get("Currency", "")

    for sp in store_payloads:
        rest, _suuid, cur, rows, embedded_customs, embedded_trees = extract_menu_from_store_payload(
            sp,
            forced_menu_name=sp.get("__menu_title", ""),
            forced_menu_uuid=sp.get("__menu_uuid", ""),
        )
        if rest and not store_info.get("Restaurant Name"):
            store_info["Restaurant Name"] = rest
        if cur and not currency_default:
            currency_default = cur
            store_info["Currency"] = cur

        for row in rows:
            item_id = row.get("Item ID", "")
            sig = f"{row['Menu']}|{row['Category']}|{row['Subsection']}|{item_id or row['Item']}|{row['Price']}"
            if sig in seen_item_sigs:
                continue
            seen_item_sigs.add(sig)

            detail_payload = item_detail_payloads.get(item_id)
            cust_records: list[dict[str, Any]] = []
            tree: list[dict[str, Any]] = []
            summary_str = row.get("Sides & Customizations Summary", "")

            if detail_payload:
                detail_data = unwrap_item(unwrap_data(detail_payload)) or unwrap_data(detail_payload)
                if not row["Description"]:
                    row["Description"] = extract_text(deep_get(detail_data, "itemDescription", "description"))
                if not row["Price"]:
                    p_str, p_cur = parse_price(
                        deep_get(detail_data, "price", "priceTagline", "displayPrice"),
                        row["Currency"] or currency_default,
                    )
                    row["Price"] = p_str
                    if p_cur and not row["Currency"]:
                        row["Currency"] = p_cur
                if not row["Calories"] or not row["Dietary / Tags"]:
                    cal, tags, badges = _extract_nutrition_and_tags(detail_data)
                    row["Calories"] = row["Calories"] or cal
                    row["Dietary / Tags"] = row["Dietary / Tags"] or tags
                    row["Badges"] = row["Badges"] or badges
                if not row["Image URL"]:
                    img = deep_get(detail_data, "imageUrl", "image")
                    row["Image URL"] = clean_text(img.get("url") if isinstance(img, dict) else img)

                cust_records, detail_summary, tree = parse_customizations(
                    detail_payload, row["Currency"] or currency_default
                )
                if detail_summary:
                    summary_str = detail_summary
                if cust_records:
                    row["Has Customizations"] = "Yes"
                    row["Modifier Groups Count"] = len(tree)
            elif item_id and item_id in embedded_customs:
                cust_records = embedded_customs[item_id]
                tree = embedded_trees.get(item_id, [])

            row["Sides & Customizations Summary"] = summary_str
            all_menu_rows.append(row)

            tree_key = item_id or f"{row['Menu']}|{row['Category']}|{row['Item']}"
            if tree:
                item_trees[tree_key] = tree

            for rec in cust_records:
                all_side_rows.append({
                    "Restaurant": row["Restaurant"] or store_info.get("Restaurant Name", ""),
                    "Menu": row["Menu"],
                    "Category": row["Category"],
                    "Item": row["Item"],
                    "Item Price": row["Price"],
                    "Currency": rec.get("Currency") or row["Currency"] or currency_default,
                    "Modifier Group": rec["Modifier Group"],
                    "Required": rec["Required"],
                    "Min Selections": rec["Min Selections"],
                    "Max Selections": rec["Max Selections"],
                    "Option": rec["Option"],
                    "Option Price": rec["Option Price"],
                    "Default Qty": rec["Default Qty"],
                    "Option Min Qty": rec["Option Min Qty"],
                    "Option Max Qty": rec["Option Max Qty"],
                    "Option Sold Out": rec["Option Sold Out"],
                    "Parent Group": rec["Parent Group"],
                    "Parent Option": rec["Parent Option"],
                    "Depth": rec["Depth"],
                    "Item ID": item_id,
                    "Group ID": rec["Group ID"],
                    "Option ID": rec["Option ID"],
                })

    for row in all_menu_rows:
        row.pop("_has_cust_raw", None)
        row.pop("_api_section_uuid", None)
        row.pop("_api_subsection_uuid", None)

    return {
        "restaurant_name": store_info.get("Restaurant Name", ""),
        "store_uuid": store_info.get("Store UUID", ""),
        "store_info": store_info,
        "menu_rows": all_menu_rows,
        "side_rows": all_side_rows,
        "structure_rows": build_structure_rows(all_menu_rows, item_trees),
        "category_rows": build_category_summary(all_menu_rows),
        "item_trees": item_trees,
    }
