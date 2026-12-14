# Food Menu Extractor

Extract full menus, categories, items, prices and sides from **Uber Eats**, **Bolt Food** and **Glovo** into Excel or CSV.

## Requirements

- Python 3.9 or newer — [python.org/downloads](https://www.python.org/downloads/)
- Google Chrome or Chromium (for Uber Eats)

## Setup (run once)

| Platform | Command |
|----------|---------|
| **macOS / Linux** | `bash setup.sh` |
| **Windows** | Double-click `setup.bat` |

This installs the Python packages and downloads the Playwright Chromium browser.

## Launch the dashboard

| Platform | How |
|----------|-----|
| **macOS** | Double-click `Start Food Extractor.command` |
| **Windows** | Double-click `Start Food Extractor.bat` |
| **Linux** | `bash start.sh` |
| **Any** | `python3 app.py` (or `python app.py` on Windows) |

Then open [http://127.0.0.1:8765](http://127.0.0.1:8765) in your browser.

## Command-line usage

```bash
# Single URL
python3 app.py --url https://www.ubereats.com/store/...

# Batch
python3 app.py --batch urls.txt --format xlsx --outdir ./exports
```

## Supported platforms

| Platform | URL example |
|----------|------------|
| Uber Eats | `ubereats.com/store/...` |
| Bolt Food | `food.bolt.eu/.../p/...` |
| Glovo | `glovoapp.com/.../stores/...` |

## Output files

| File | Contents |
|------|----------|
| `name.xlsx` | All tabs in one Excel workbook |
| `name.csv` | Menu items |
| `name_sides.csv` | Modifier groups & options |
| `name_categories.csv` | Category summary |
| `name_restaurant.csv` | Store info |
