"""Export scraped ads to Excel or CSV."""
import csv
import io
import json

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

EXPORT_COLUMNS = [
    ("posted_at", "Posted At"), ("title", "Ad Name"), ("price", "Price"), ("price_value", "Price (LKR)"),
    ("negotiable", "Negotiable"), ("brand", "Brand"), ("model", "Model"), ("trim_edition", "Trim / Edition"),
    ("year", "Year"), ("condition", "Condition"), ("transmission", "Transmission"), ("body", "Body"),
    ("fuel", "Fuel"), ("engine", "Engine"), ("mileage", "Mileage"), ("location", "Location"), ("area", "District"),
    ("seller_name", "Seller"), ("phone_numbers", "Phone Numbers"), ("phones_verified", "Phone Verified"),
    ("shop_name", "Shop"), ("is_member", "Member"), ("is_verified", "Verified Seller"), ("category", "Category"),
    ("description", "Description"), ("url", "URL"), ("ad_id", "Ad ID"), ("image_urls", "Images"),
    ("first_scraped_at", "First Scraped"), ("last_scraped_at", "Last Scraped"),
]
_KNOWN_LABELS = {label for _, label in EXPORT_COLUMNS} | {
    "Brand", "Model", "Trim / Edition", "Year", "Condition", "Transmission", "Body", "Fuel", "Engine", "Mileage"}


def _rows(ads):
    """Fixed columns plus any extra ad properties (e.g. for non-car categories)."""
    extra = []
    for ad in ads:
        for label in json.loads(ad.get("properties") or "{}"):
            if label not in _KNOWN_LABELS and label not in extra:
                extra.append(label)
    header = [label for _, label in EXPORT_COLUMNS] + extra
    rows = []
    for ad in ads:
        props = json.loads(ad.get("properties") or "{}")
        rows.append([ad.get(k) for k, _ in EXPORT_COLUMNS] + [props.get(label) for label in extra])
    return header, rows


def to_xlsx(ads):
    header, rows = _rows(ads)
    wb = Workbook()
    ws = wb.active
    ws.title = "Ads"
    ws.append(header)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append([ILLEGAL_CHARACTERS_RE.sub("", v)[:32000] if isinstance(v, str) else v for v in row])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    widths = {"Ad Name": 45, "Description": 60, "URL": 50, "Phone Numbers": 26, "Images": 40}
    for i, name in enumerate(header, start=1):
        ws.column_dimensions[get_column_letter(i)].width = widths.get(name, 16)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_csv(ads):
    header, rows = _rows(ads)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    # BOM so Excel opens Sinhala/Tamil text correctly.
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
