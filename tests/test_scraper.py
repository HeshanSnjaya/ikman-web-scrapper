import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

from scraper import db, ikman, runner
from scraper.fetchers import FetchFailed


def ad_detail(ad_id, posted, phones=("0771234567",)):
    return {"adDetail": {"type": "Success", "data": {"ad": {
        "id": ad_id, "slug": f"slug-{ad_id}", "title": f"Toyota Yaris {ad_id}",
        "description": "Nice car", "adDate": posted.isoformat(),
        "money": {"amount": "Rs 7,500,000", "negotiable": "Negotiable"},
        "location": {"name": "Piliyandala"}, "area": {"name": "Colombo"}, "category": {"name": "Cars"},
        "contactCard": {"name": "Seller", "phoneNumbers": [{"number": p, "verified": True} for p in phones]},
        "properties": [
            {"label": "Brand", "value": "Toyota", "key": "brand"},
            {"label": "Model", "value": "Yaris", "key": "model"},
            {"label": "Trim / Edition", "value": "X Grade Vitz", "key": "edition"},
            {"label": "Year", "value": "2023", "key": "model_year"},
            {"label": "Mileage", "value": "12,400 km", "key": "mileage"},
        ],
    }}}}


def listing(ads, page, total_pages):
    return {"serp": {"ads": {"type": "Success", "data": {
        "ads": ads, "topAds": [],
        "paginationData": {"total": total_pages * 25, "pageSize": 25, "activePage": page}}}}}


class IkmanParsingTests(unittest.TestCase):
    def test_build_search_url_with_filters(self):
        url = ikman.build_search_url({
            "category": "cars", "location": "colombo", "brand": "toyota", "model": "toyota-yaris",
            "sort": "price_asc", "poster_type": "only_members", "query": "vitz",
            "enum": {"condition": ["used", "reconditioned"], "fuel_type": []},
            "numeric": {"model_year": {"min": 2018, "max": None}}, "money": {"price": {"max": 9000000}},
        }, page=3)
        self.assertTrue(url.startswith("https://ikman.lk/en/ads/colombo/cars/toyota/yaris?sort=price&order=asc"))
        for part in ("posterType=only_members", "query=vitz", "enum.condition=used,reconditioned",
                     "numeric.model_year.minimum=2018", "money.price.maximum=9000000", "page=3"):
            self.assertIn(part, url)
        self.assertNotIn("fuel_type", url)
        self.assertNotIn("model_year.maximum", url)

    def test_relative_age_and_listing_time(self):
        self.assertEqual(ikman.parse_relative_age("3 hours"), (timedelta(hours=3), timedelta(hours=4)))
        self.assertEqual(ikman.parse_relative_age("a day")[0], timedelta(days=1))
        self.assertIsNone(ikman.parse_relative_age("bump_up"))
        now = datetime(2026, 12, 16, 12, 0, tzinfo=ikman.SL_TZ)
        earliest, latest, bumped = ikman.listing_time_range({"timeStamp": "bump_up", "lastBumpUpDate": "2 days"}, now)
        self.assertTrue(bumped)
        self.assertEqual((earliest, latest), (now - timedelta(days=3), now - timedelta(days=2)))

    def test_parse_ad_detail_merges_clicked_phone_numbers(self):
        posted = datetime(2026, 12, 15, 10, 0, tzinfo=ikman.SL_TZ)
        rec = ikman.parse_ad_detail(ad_detail("a1", posted), dom_phones=["0771234567", "0719999999"])
        self.assertEqual(rec["phone_numbers"], "0771234567, 0719999999")
        self.assertEqual((rec["brand"], rec["model"], rec["trim_edition"], rec["year"], rec["mileage"]),
                         ("Toyota", "Yaris", "X Grade Vitz", "2023", "12,400 km"))
        self.assertEqual(rec["price_value"], 7500000)


class FakeFetcher:
    """Serves a fixed set of listing pages; can fail on the N-th ad page to simulate an interruption."""

    def __init__(self, pages, details, fail_on_ad=None):
        self.pages, self.details, self.fail_on_ad = pages, details, fail_on_ad
        self.ad_fetches, self.listing_fetches = [], []

    def fetch_listing(self, url, referer=None):
        page = int(url.split("page=")[1]) if "page=" in url else 1
        self.listing_fetches.append(page)
        return listing(self.pages[page - 1], page, len(self.pages))

    def fetch_ad(self, url, referer=None):
        ad_id = url.rsplit("slug-", 1)[1]
        if self.fail_on_ad == ad_id:
            raise FetchFailed("network down")
        self.ad_fetches.append(ad_id)
        return self.details[ad_id], []

    def close(self):
        pass


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = mock.patch.object(db, "DB_PATH", os.path.join(self.tmp.name, "t.db"))
        self.db_patch.start()
        db.init_db()
        now = datetime.now(ikman.SL_TZ)
        recent = [{"id": f"r{i}", "slug": f"slug-r{i}", "title": f"r{i}", "timeStamp": "1 hour",
                   "lastBumpUpDate": "just now"} for i in range(4)]
        old = [{"id": f"o{i}", "slug": f"slug-o{i}", "title": f"o{i}", "timeStamp": "5 days",
                "lastBumpUpDate": "just now"} for i in range(3)]
        # A bumped ad: recent listing time but posted long ago -> must be fetched, then excluded by date.
        bumped = {"id": "b0", "slug": "slug-b0", "title": "b0", "timeStamp": "bump_up", "lastBumpUpDate": "2 hours"}
        self.pages = [recent[:2] + [bumped], recent[2:], old, old]
        self.details = {a["id"]: ad_detail(a["id"], now - timedelta(hours=1)) for a in recent}
        self.details["b0"] = ad_detail("b0", now - timedelta(days=9))
        self.params = {"sort": "date_desc", "start_date": (now - timedelta(days=1)).date().isoformat(),
                       "end_date": now.date().isoformat(), "delay_min": 0, "delay_max": 0,
                       "break_min": 0, "break_max": 0}

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def run_job(self, job_id, fetcher):
        with mock.patch.object(runner, "HttpFetcher", lambda *a, **k: fetcher):
            runner.JobRunner(job_id, runner.JobManager()).run()
        return db.get_job(job_id)

    def test_date_range_stops_early_and_resumes_after_failure(self):
        job_id = db.create_job("t", self.params)

        first = FakeFetcher(self.pages, self.details, fail_on_ad="r2")
        job = self.run_job(job_id, first)
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["last_completed_page"], 1)
        self.assertEqual(first.ad_fetches, ["r0", "r1", "b0"])

        second = FakeFetcher(self.pages, self.details)
        job = self.run_job(job_id, second)
        self.assertEqual(job["status"], "completed")
        # Resumed at the last completed page, skipped already processed ads and stopped at the old page.
        self.assertEqual(second.listing_fetches, [1, 2, 3])
        self.assertEqual(second.ad_fetches, ["r2", "r3"])
        _, rows = db.query_ads(job_id)
        self.assertEqual(sorted(r["ad_id"] for r in rows), ["r0", "r1", "r2", "r3"])
        self.assertEqual(db.count_job_ads(job_id, "out_of_range"), 4)  # b0 + three old ads


if __name__ == "__main__":
    unittest.main()
