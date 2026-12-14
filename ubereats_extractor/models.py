"""Canonical column schemas and shared constants for Uber Eats extraction."""

from __future__ import annotations

MENU_COLUMNS = [
    "Restaurant",
    "Menu",
    "Category",
    "Subsection",
    "Item",
    "Description",
    "Price",
    "Currency",
    "Calories",
    "Dietary / Tags",
    "Badges",
    "Available",
    "Sold Out",
    "Has Customizations",
    "Modifier Groups Count",
    "Sides & Customizations Summary",
    "Item ID",
    "Menu ID",
    "Category ID",
    "Subsection ID",
    "Image URL",
    "Item URL",
]

SIDE_COLUMNS = [
    "Restaurant",
    "Menu",
    "Category",
    "Item",
    "Item Price",
    "Currency",
    "Modifier Group",
    "Required",
    "Min Selections",
    "Max Selections",
    "Option",
    "Option Price",
    "Default Qty",
    "Option Min Qty",
    "Option Max Qty",
    "Option Sold Out",
    "Parent Group",
    "Parent Option",
    "Depth",
    "Item ID",
    "Group ID",
    "Option ID",
]

STRUCTURE_COLUMNS = [
    "Level",
    "Menu",
    "Category",
    "Subsection",
    "Item",
    "Modifier Group",
    "Option",
    "Required / Rule",
    "Price",
    "Currency",
    "Notes / Description",
]

CATEGORY_COLUMNS = [
    "Restaurant",
    "Menu",
    "Category",
    "Item Count",
    "Customizable Items",
    "Min Price",
    "Max Price",
    "Avg Price",
    "Currency",
]

INFO_COLUMNS = ["Field", "Value"]

ZERO_DECIMAL_CURRENCIES = {"JPY", "KRW", "VND", "CLP", "ISK", "PYG", "UGX", "RWF"}
MENU_API_HINTS = ("getStoreV1", "getStoreV2", "getStoreMenu")
DEFAULT_TIMEOUT_MS = 90_000

LOCALE_BY_COUNTRY_PATH = {
    "au": "en-AU",
    "be": "nl-BE",
    "br": "pt-BR",
    "ca": "en-CA",
    "ch": "de-CH",
    "cl": "es-CL",
    "cr": "es-CR",
    "de": "de-DE",
    "ec": "es-EC",
    "es": "es-ES",
    "fr": "fr-FR",
    "gb": "en-GB",
    "gt": "es-GT",
    "ie": "en-IE",
    "it": "it-IT",
    "jp": "ja-JP",
    "ke": "en-KE",
    "lk": "en-LK",
    "mx": "es-MX",
    "nl": "nl-NL",
    "nz": "en-NZ",
    "pa": "es-PA",
    "pl": "pl-PL",
    "pt": "pt-PT",
    "se": "sv-SE",
    "tw": "zh-TW",
    "uk": "en-GB",
    "us": "en-US",
    "za": "en-ZA",
}
