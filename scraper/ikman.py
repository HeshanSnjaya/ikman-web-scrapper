"""ikman.lk specific logic: URL building and parsing of the embedded `window.initialData` JSON."""
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

BASE_URL = "https://ikman.lk"
SL_TZ = timezone(timedelta(hours=5, minutes=30))

SORT_OPTIONS = {
    "date_desc": ("date", "desc"),
    "date_asc": ("date", "asc"),
    "price_desc": ("price", "desc"),
    "price_asc": ("price", "asc"),
    "mileage_desc": ("mileage", "desc"),
    "mileage_asc": ("mileage", "asc"),
}

# Property keys on the ad detail page mapped to dedicated DB columns.
PROPERTY_COLUMNS = {
    "brand": "brand",
    "model": "model",
    "edition": "trim_edition",
    "model_year": "year",
    "condition": "condition",
    "transmission": "transmission",
    "body": "body",
    "fuel_type": "fuel",
    "engine_capacity": "engine",
    "mileage": "mileage",
}

_INITIAL_DATA_MARKER = "window.initialData = "


class IkmanError(Exception):
    pass


def extract_initial_data(html):
    idx = html.find(_INITIAL_DATA_MARKER)
    if idx < 0:
        raise IkmanError("Page does not contain window.initialData (blocked or layout changed?)")
    data, _ = json.JSONDecoder().raw_decode(html[idx + len(_INITIAL_DATA_MARKER):])
    return data


def model_path_segment(brand, model):
    if model.startswith(brand + "-"):
        return model[len(brand) + 1:]
    return model


def build_search_url(params, page=1):
    location = params.get("location") or "sri-lanka"
    category = params.get("category") or "cars"
    path = f"/en/ads/{location}/{category}"
    brand = params.get("brand")
    if brand:
        path += f"/{brand}"
        if params.get("model"):
            path += f"/{model_path_segment(brand, params['model'])}"

    query = []
    sort, order = SORT_OPTIONS.get(params.get("sort") or "date_desc", SORT_OPTIONS["date_desc"])
    query += [("sort", sort), ("order", order)]
    if params.get("query"):
        query.append(("query", params["query"]))
    if params.get("poster_type") and params["poster_type"] != "all_posters":
        query.append(("posterType", params["poster_type"]))
    if params.get("ad_type"):
        query.append(("type", params["ad_type"]))
    if params.get("urgent"):
        query.append(("urgent", "1"))
    if params.get("featured_member"):
        query.append(("isFeaturedMember", "true"))
    for key, values in (params.get("enum") or {}).items():
        if values:
            query.append((f"enum.{key}", ",".join(values)))
    for kind in ("numeric", "money"):
        for key, rng in (params.get(kind) or {}).items():
            for bound, name in (("min", "minimum"), ("max", "maximum")):
                if rng.get(bound) not in (None, ""):
                    query.append((f"{kind}.{key}.{name}", str(rng[bound])))
    if page > 1:
        query.append(("page", str(page)))
    # ikman returns 404 when the comma separating multiple enum values is percent-encoded.
    return f"{BASE_URL}{path}?{urlencode(query, safe=',')}"


def ad_url(slug):
    return f"{BASE_URL}/en/ad/{slug}"


def parse_listing(data):
    serp = data.get("serp") or {}
    ads_wrap = serp.get("ads") or {}
    if ads_wrap.get("type") != "Success":
        err = (ads_wrap.get("error") or {}).get("message") or ads_wrap.get("type")
        raise IkmanError(f"Search request failed: {err}")
    d = ads_wrap["data"]
    pag = d.get("paginationData") or {}
    total = int(pag.get("total") or 0)
    size = int(pag.get("pageSize") or 25)
    return {
        "ads": d.get("ads") or [],
        "top_ads": d.get("topAds") or [],
        "active_page": int(pag.get("activePage") or 1),
        "total": total,
        "page_size": size,
        "total_pages": -(-total // size) if total else 0,
    }


_REL_UNITS = {
    "second": timedelta(seconds=1),
    "minute": timedelta(minutes=1),
    "hour": timedelta(hours=1),
    "day": timedelta(days=1),
    "week": timedelta(weeks=1),
    "month": timedelta(days=31),
    "year": timedelta(days=366),
}
_REL_RE = re.compile(r"(\d+|an?)\s+(second|minute|hour|day|week|month|year)s?", re.I)


def parse_relative_age(text):
    """Return (min_age, max_age) for strings like '3 hours', 'just now'. None if unparseable."""
    if not text:
        return None
    t = text.strip().lower()
    if t in ("just now", "now"):
        return timedelta(0), timedelta(minutes=2)
    m = _REL_RE.search(t)
    if not m:
        return None
    n = 1 if m.group(1) in ("a", "an") else int(m.group(1))
    unit = _REL_UNITS[m.group(2).lower()]
    return unit * n, unit * (n + 1)


def listing_time_range(ad, now):
    """Earliest/latest possible listing (sort) time of a search result, plus whether it was bumped.

    Listings show either the posting age (`timeStamp`) or, for bumped ads, `timeStamp == 'bump_up'`
    with the bump age in `lastBumpUpDate`. For regular (non-featured) results the posting date is
    never after the listing time.
    """
    bumped = ad.get("timeStamp") == "bump_up"
    age = parse_relative_age(ad.get("lastBumpUpDate") if bumped else ad.get("timeStamp"))
    if age is None:
        return None, None, bumped
    return now - age[1], now - age[0], bumped


def parse_price_value(text):
    if not text:
        return None
    digits = re.sub(r"[^\d]", "", text.split("-")[0])
    return int(digits) if digits else None


def parse_ad_detail(data, dom_phones=None):
    wrap = data.get("adDetail") or {}
    if wrap.get("type") != "Success":
        raise IkmanError(f"Ad page failed: {(wrap.get('error') or {}).get('message') or wrap.get('type')}")
    ad = wrap["data"]["ad"]
    props = ad.get("properties") or []
    contact = ad.get("contactCard") or {}
    phone_entries = contact.get("phoneNumbers") or []
    phones = [p.get("number") for p in phone_entries if p.get("number")]
    for p in dom_phones or []:
        if p and p not in phones:
            phones.append(p)
    money = ad.get("money") or {}
    location = ad.get("location") or {}
    images = [m.get("src") for m in (ad.get("images") or {}).get("meta") or [] if m.get("src")]

    rec = {col: None for col in PROPERTY_COLUMNS.values()}
    for p in props:
        col = PROPERTY_COLUMNS.get(p.get("key"))
        if col:
            rec[col] = p.get("value")
    rec.update({
        "ad_id": ad["id"],
        "slug": ad.get("slug"),
        "url": ad_url(ad.get("slug")),
        "title": ad.get("title"),
        "price": money.get("amount"),
        "price_value": parse_price_value(money.get("amount")),
        "negotiable": money.get("negotiable"),
        "category": (ad.get("category") or {}).get("name"),
        "location": location.get("name"),
        "area": (ad.get("area") or {}).get("name"),
        "description": ad.get("description"),
        "seller_name": contact.get("name"),
        "phone_numbers": ", ".join(phones),
        "phones_verified": ", ".join(
            f"{p.get('number')}:{'yes' if p.get('verified') else 'no'}" for p in phone_entries),
        "shop_name": ((ad.get("shop") or {}).get("name") or "").strip() or None,
        "is_member": int(bool(ad.get("isMember"))),
        "is_verified": int(bool(ad.get("isVerified"))),
        "membership": ad.get("membershipLevel"),
        "posted_at": ad.get("adDate"),
        "properties": json.dumps({p.get("label"): p.get("value") for p in props}, ensure_ascii=False),
        "image_urls": "\n".join(images),
    })
    return rec


def parse_iso(dt_text):
    if not dt_text:
        return None
    try:
        dt = datetime.fromisoformat(dt_text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=SL_TZ)


def search_meta(data):
    """Filter metadata used by the web UI to render search inputs."""
    serp = data.get("serp") or {}
    meta = serp.get("filtersMeta") or {}
    cats = serp.get("categories") or {}
    locs = serp.get("locations") or {}
    try:
        total = parse_listing(data)["total"]
    except IkmanError:
        total = None
    return {
        "categories": [
            {"id": c["id"], "name": c["name"], "slug": c.get("slug"), "parent": c.get("parentId"),
             "count": c.get("count")}
            for c in cats.values()
        ],
        "locations": [
            {"id": l["id"], "name": l["name"], "slug": l.get("slug"), "parent": l.get("parentId"),
             "count": l.get("count")}
            for l in locs.values()
        ],
        "sort": meta.get("sort") or [],
        "poster_types": meta.get("posterType") or [],
        "ad_types": meta.get("adType") or [],
        "dynamic": meta.get("dynamic") or [],
        "total": total,
    }
