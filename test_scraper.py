import csv
import io
import json
import subprocess
import sys
import threading
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

from openpyxl import load_workbook

import uber_eats_menu_scraper as scraper
from ubereats_extractor.browser import _is_profile_lock_error, _launch_context
from ubereats_extractor.exporter import build_tsv, build_zip_bytes
from ubereats_extractor.models import MENU_COLUMNS
from ubereats_extractor.storage import ScrapeStorage
from ubereats_extractor.web_ui import WebExtractorServer, make_handler


def _sample_store_payload() -> dict:
    return {
        "status": "success",
        "data": {
            "storeUuid": "store-111",
            "title": "Urban Burger & Grill",
            "currencyCode": "USD",
            "priceBucket": "$$",
            "isOpen": True,
            "isOrderable": True,
            "cuisineList": ["Burgers", "American", "Comfort Food"],
            "rating": {"ratingValue": 4.7, "reviewCount": 420},
            "location": {
                "address": "123 Market St",
                "city": "San Francisco",
                "region": "CA",
                "postalCode": "94103",
                "country": "US",
                "latitude": 37.7749,
                "longitude": -122.4194,
            },
            "hours": [
                {
                    "days": "Mon-Sun",
                    "sectionHours": [{"startTime": "11:00", "endTime": "22:00", "title": "All Day"}],
                }
            ],
            "sections": [
                {"uuid": "menu-lunch", "title": "Lunch & Dinner", "isSelected": True},
                {"uuid": "menu-breakfast", "title": "Breakfast"},
            ],
            "subsectionsMap": {
                "sub-smash": {"uuid": "sub-smash", "title": "Smash Burgers"},
            },
            "catalogSectionsMap": {
                "menu-lunch": [
                    {
                        "catalogSectionUUID": "cat-burgers",
                        "type": "VERTICAL_GRID",
                        "payload": {
                            "standardItemsPayload": {
                                "title": {"text": "Signature Burgers"},
                                "catalogItems": [
                                    {
                                        "uuid": "item-classic",
                                        "title": "Classic Smash Burger",
                                        "itemDescription": "Double patty, cheddar, house sauce.",
                                        "price": 1499,
                                        "hasCustomizations": True,
                                        "subsectionUuid": "sub-smash",
                                        "nutritionalInfo": {"calories": {"lowerRange": 720, "upperRange": 850}},
                                        "dietaryLabels": ["Halal"],
                                        "endorsements": ["Popular"],
                                        "imageUrl": "https://example.com/classic.jpg",
                                    },
                                    {
                                        "uuid": "item-fries",
                                        "title": "Crispy Garlic Fries",
                                        "itemDescription": "Hand-cut fries with roasted garlic.",
                                        "price": 599,
                                        "hasCustomizations": False,
                                        "isSoldOut": True,
                                        "dietaryLabels": ["Vegan", "Gluten-Free"],
                                    },
                                ],
                            }
                        },
                    },
                    {
                        "catalogSectionUUID": "cat-drinks",
                        "type": "HORIZONTAL_GRID",
                        "payload": {
                            "regularCarouselPayload": {
                                "title": {"text": "Drinks"},
                                "catalogItems": [
                                    {
                                        "uuid": "item-soda",
                                        "title": "Craft Cola",
                                        "price": 350,
                                        "hasCustomizations": False,
                                    }
                                ],
                            }
                        },
                    },
                ]
            },
        },
    }


def _sample_breakfast_payload() -> dict:
    return {
        "__menu_title": "Breakfast",
        "__menu_uuid": "menu-breakfast",
        "data": {
            "storeUuid": "store-111",
            "title": "Urban Burger & Grill",
            "currencyCode": "USD",
            "catalogSectionsMap": {
                "menu-breakfast": [
                    {
                        "catalogSectionUUID": "cat-morning",
                        "payload": {
                            "standardItemsPayload": {
                                "title": {"text": "Breakfast Sandwiches"},
                                "catalogItems": [
                                    {
                                        "uuid": "item-egg-bun",
                                        "title": "Bacon Egg & Cheese",
                                        "price": 899,
                                        "hasCustomizations": False,
                                    }
                                ],
                            }
                        },
                    }
                ]
            },
        },
    }


def _sample_item_detail_payload() -> dict:
    return {
        "data": {
            "uuid": "item-classic",
            "title": "Classic Smash Burger",
            "customizationsList": [
                {
                    "uuid": "grp-side",
                    "title": "Choose Your Side",
                    "minPermitted": 1,
                    "maxPermitted": 1,
                    "options": [
                        {
                            "uuid": "opt-fries",
                            "title": "French Fries",
                            "price": 0,
                            "defaultQuantity": 1,
                            "childCustomizationList": [
                                {
                                    "uuid": "grp-seasoning",
                                    "title": "Fries Seasoning",
                                    "minPermitted": 0,
                                    "maxPermitted": 1,
                                    "options": [
                                        {"uuid": "opt-truffle", "title": "Truffle Salt", "price": 100},
                                    ],
                                }
                            ],
                        },
                        {
                            "uuid": "opt-rings",
                            "title": "Onion Rings",
                            "price": 150,
                            "isSoldOut": False,
                        },
                    ],
                },
                {
                    "uuid": "grp-addons",
                    "title": "Add Toppings",
                    "minPermitted": 0,
                    "maxPermitted": 3,
                    "options": [
                        {"uuid": "opt-bacon", "title": "Smoked Bacon", "price": 200},
                        {"uuid": "opt-avocado", "title": "Avocado", "price": 250, "isSoldOut": True},
                    ],
                },
            ],
        }
    }


def test_profile_lock_fallback(tmp_path: Path):
    calls = []

    class FakeChromium:
        def launch_persistent_context(self, **kwargs):
            calls.append(kwargs["user_data_dir"])
            if kwargs["user_data_dir"] == str(tmp_path / "locked"):
                raise RuntimeError("BrowserType.launch_persistent_context: Opening in existing browser session.")
            return "fake_context"

    class FakePlaywright:
        chromium = FakeChromium()

    assert _is_profile_lock_error(RuntimeError("Opening in existing browser session."))
    ctx, temp_dir = _launch_context(FakePlaywright(), headed=True, slow_mo=0, profile_dir=str(tmp_path / "locked"))
    assert ctx == "fake_context"
    assert temp_dir is not None
    assert len(calls) == 2
    assert calls[1] == temp_dir
    Path(temp_dir).rmdir()


def test_parse_price_standard_and_zero_decimal():
    assert scraper.parse_price(1499, "USD") == ("14.99", "USD")
    assert scraper.parse_price({"amount": 250, "currencyCode": "CAD"}, "USD") == ("2.50", "CAD")
    assert scraper.parse_price(1200, "JPY") == ("1200", "JPY")
    assert scraper.parse_price("$12.50", "USD") == ("12.50", "USD")


def test_extract_store_info_multi_menu_structure_and_sides():
    dataset = scraper.assemble_full_dataset(
        [_sample_store_payload(), _sample_breakfast_payload()],
        item_detail_payloads={"item-classic": _sample_item_detail_payload()},
        source_url="https://www.ubereats.com/store/urban-burger/store-111",
    )

    info = dataset["store_info"]
    assert info["Restaurant Name"] == "Urban Burger & Grill"
    assert info["Rating"] == "4.7"
    assert "San Francisco" in info["Full Address"]

    menu_rows = dataset["menu_rows"]
    assert len(menu_rows) == 4
    classic = next(r for r in menu_rows if r["Item"] == "Classic Smash Burger")
    assert classic["Modifier Groups Count"] == 2
    assert classic["Subsection"] == "Smash Burgers"
    assert "Choose Your Side" in classic["Sides & Customizations Summary"]

    assert len(dataset["side_rows"]) == 5
    nested = next(s for s in dataset["side_rows"] if s["Option"] == "Truffle Salt")
    assert nested["Parent Group"] == "Choose Your Side"
    assert nested["Parent Option"] == "French Fries"
    assert nested["Depth"] == "1"

    # Hierarchical structure rows and item tree
    assert len(dataset["structure_rows"]) > 10
    assert "item-classic" in dataset["item_trees"]
    assert len(dataset["item_trees"]["item-classic"]) == 2


def test_export_csv_xlsx_zip_tsv_and_cli(tmp_path: Path):
    raw_snapshot = {
        "url": "https://www.ubereats.com/store/urban-burger/store-111",
        "source": "api",
        "store_payloads": [_sample_store_payload(), _sample_breakfast_payload()],
        "item_details": {"item-classic": _sample_item_detail_payload()},
    }
    json_path = tmp_path / "sample_raw.json"
    json_path.write_text(json.dumps(raw_snapshot), encoding="utf-8")

    outdir = tmp_path / "exports"
    res = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).parent / "uber_eats_menu_scraper.py"),
            "--from-json",
            str(json_path),
            "--outdir",
            str(outdir),
            "-o",
            "urban_test",
            "--format",
            "both",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Menu Items : 4" in res.stdout

    xlsx_file = outdir / "urban_test.xlsx"
    wb = load_workbook(xlsx_file)
    assert wb.sheetnames == [
        "Menu Items",
        "Sides & Customizations",
        "Menu Structure",
        "Categories & Menus",
        "Restaurant Info",
    ]
    assert wb["Menu Items"].max_row == 5
    assert wb["Sides & Customizations"].max_row == 6
    assert isinstance(wb["Menu Items"]["G2"].value, float)

    # Verify ZIP and TSV helpers
    ds, _ = scraper.load_from_json_file(json_path)
    zbytes = build_zip_bytes(ds, "urban_test")
    with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
        names = set(zf.namelist())
        assert "urban_test.xlsx" in names
        assert "urban_test.csv" in names
        assert "urban_test_sides.csv" in names
        assert "urban_test_structure.csv" in names

    tsv = build_tsv(ds["menu_rows"], MENU_COLUMNS)
    assert "Classic Smash Burger" in tsv
    assert "\t" in tsv


def test_storage_and_web_ui_api(tmp_path: Path):
    storage = ScrapeStorage(base_dir=tmp_path / "data")
    state = WebExtractorServer(storage=storage)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    try:
        base = f"http://127.0.0.1:{port}"
        # 1. Dashboard HTML loads
        html = urllib.request.urlopen(base + "/").read().decode("utf-8")
        assert "Uber Eats Menu" in html

        # 2. Import JSON via POST /api/import-json
        payload = json.dumps({
            "url": "https://www.ubereats.com/store/urban-burger/store-111",
            "store_payloads": [_sample_store_payload()],
            "item_details": {"item-classic": _sample_item_detail_payload()},
        }).encode("utf-8")
        req = urllib.request.Request(
            base + "/api/import-json",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        imported = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))
        res_id = imported["entry"]["id"]

        # 3. History lists the saved restaurant
        hist = json.loads(urllib.request.urlopen(base + "/api/history").read().decode("utf-8"))
        assert len(hist) == 1
        assert hist[0]["restaurant_name"] == "Urban Burger & Grill"

        # 4. Export endpoints work (xlsx, csv, zip, tsv)
        xlsx_data = urllib.request.urlopen(f"{base}/api/export/{res_id}/xlsx").read()
        assert xlsx_data[:2] == b"PK"

        csv_data = urllib.request.urlopen(f"{base}/api/export/{res_id}/csv").read().decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(csv_data)))
        assert len(rows) == 3

        tsv_data = urllib.request.urlopen(f"{base}/api/export/{res_id}/tsv?tab=sides").read().decode("utf-8")
        assert "Choose Your Side" in tsv_data
    finally:
        httpd.shutdown()
        httpd.server_close()
