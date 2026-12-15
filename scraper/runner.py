"""Background scraping jobs with checkpointing so they can resume after interruption."""
import random
import threading
import traceback
from datetime import date, datetime, time

from . import db
from .fetchers import BrowserFetcher, FetchFailed, HttpFetcher, NotFound, Stopped
from .ikman import (BASE_URL, SL_TZ, IkmanError, ad_url, build_search_url, listing_time_range,
                    parse_ad_detail, parse_iso, parse_listing)


def _num(params, key, default):
    try:
        v = params.get(key)
        return default if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return default


def date_bounds(params):
    start = params.get("start_date")
    end = params.get("end_date")
    start_dt = datetime.combine(date.fromisoformat(start), time.min, SL_TZ) if start else None
    end_dt = datetime.combine(date.fromisoformat(end), time.max, SL_TZ) if end else None
    return start_dt, end_dt


class JobRunner(threading.Thread):
    def __init__(self, job_id, manager):
        super().__init__(daemon=True, name=f"job-{job_id}")
        self.job_id = job_id
        self.manager = manager
        self.stop_event = threading.Event()
        self.fetcher = None
        self._requests = 0
        self._next_break = random.randint(18, 35)

    # ------------------------------------------------------------ helpers
    def log(self, level, message):
        if level == "debug":
            return
        print(f"[job {self.job_id}] {level.upper()}: {message}", flush=True)
        db.add_log(self.job_id, level, message)

    def sleep(self, seconds):
        if self.stop_event.wait(max(0.0, seconds)):
            raise Stopped()

    def human_delay(self, params, listing=False):
        """Random pause between page views, with an occasional longer 'coffee break'."""
        self._requests += 1
        if self._requests >= self._next_break:
            self._requests = 0
            self._next_break = random.randint(18, 35)
            wait = random.uniform(_num(params, "break_min", 30), _num(params, "break_max", 90))
            self.log("info", f"Taking a short break for {wait:.0f}s (human-like pacing)")
        else:
            lo, hi = _num(params, "delay_min", 3), _num(params, "delay_max", 8)
            if hi < lo:
                hi = lo
            wait = random.uniform(lo, hi) * (1.3 if listing else 1.0)
        self.sleep(wait)

    # ------------------------------------------------------------ main loop
    def run(self):
        db.update_job(self.job_id, status="running", message="Running")
        try:
            job = db.get_job(self.job_id)
            params = job["params"]
            if params.get("engine") == "browser":
                self.fetcher = BrowserFetcher(self.sleep, self.log, headless=not params.get("show_browser"))
            else:
                self.fetcher = HttpFetcher(self.sleep, self.log)
            self._scrape(job)
        except Stopped:
            db.update_job(self.job_id, status="paused", message="Paused - press Resume to continue")
            self.log("info", "Paused. Progress saved; Resume continues from the same place.")
        except Exception as e:  # noqa: BLE001 - surface any failure to the UI, job stays resumable
            traceback.print_exc()
            db.update_job(self.job_id, status="failed", message=f"Stopped by error: {e}. Press Resume to retry.")
            self.log("error", f"{e}")
        finally:
            if self.fetcher:
                self.fetcher.close()
            self.manager._finished(self.job_id)

    def _finish(self, message):
        db.update_job(self.job_id, status="completed", message=message, finished_at=db.now_str())
        self.log("info", f"Completed: {message}")

    def _scrape(self, job):
        params = job["params"]
        start_dt, end_dt = date_bounds(params)
        sort = params.get("sort") or "date_desc"
        include_top = params.get("include_top_ads", True)
        rescrape = params.get("rescrape_existing", False)
        max_pages = int(_num(params, "max_pages", 0))
        max_ads = int(_num(params, "max_ads", 0))

        done = db.processed_ad_ids(self.job_id)
        saved = db.count_job_ads(self.job_id, "saved")
        # Re-open the last completed page on resume: new ads shift listings down, so this avoids gaps.
        page = max(1, job["last_completed_page"])
        if job["last_completed_page"] or done:
            self.log("info", f"Resuming from page {page} ({saved} ads saved so far, "
                             f"{len(done)} already processed will be skipped)")
        else:
            self.log("info", "Starting new scrape")
        if start_dt and sort != "date_desc":
            self.log("warning", "A date range works best with 'Date: Newest first'; other sort orders "
                                "must scan every result page.")

        referer = f"{BASE_URL}/en"
        while True:
            if max_pages and page > max_pages:
                return self._finish(f"Reached the page limit ({max_pages}). Saved {saved} ads.")
            url = build_search_url(params, page)
            db.update_job(self.job_id, current_page=page)
            self.log("info", f"Search page {page}: {url}")
            listing = parse_listing(self.fetcher.fetch_listing(url, referer))
            if listing["active_page"] != page or not listing["ads"]:
                return self._finish(f"No more result pages. Saved {saved} ads.")
            db.update_job(self.job_id, total_pages=listing["total_pages"], total_listings=listing["total"])

            now = datetime.now(SL_TZ)
            entries = [(a, False) for a in listing["ads"]]
            if include_top:
                entries += [(a, True) for a in listing["top_ads"]]
            regular_in_window = 0

            for ad, is_top in entries:
                featured = is_top or bool(ad.get("isFeaturedAd"))
                ad_id = ad["id"]
                earliest, latest, bumped = listing_time_range(ad, now)
                # Featured/top ads are pinned out of date order, so only regular ads drive early stopping.
                too_old = bool(start_dt and latest is not None and latest < start_dt)
                if not featured and not too_old:
                    regular_in_window += 1
                if ad_id in done:
                    continue
                if not featured and too_old:
                    self._mark(ad_id, page, "out_of_range", "listed before start date", done)
                    continue
                if not featured and end_dt and not bumped and earliest is not None and earliest > end_dt:
                    self._mark(ad_id, page, "out_of_range", "posted after end date", done)
                    continue

                rec = None if rescrape else db.get_ad(ad_id)
                if rec is None:
                    self.human_delay(params)
                    try:
                        data, dom_phones = self.fetcher.fetch_ad(ad_url(ad["slug"]), url)
                        rec = parse_ad_detail(data, dom_phones)
                    except NotFound:
                        self._mark(ad_id, page, "gone", "ad no longer exists", done)
                        continue
                    except FetchFailed:
                        raise
                    except IkmanError as e:
                        self.log("warning", f"Could not read ad {ad.get('title')}: {e}")
                        db.mark_job_ad(self.job_id, ad_id, page, "failed", str(e))
                        continue
                    db.upsert_ad(rec)

                posted = parse_iso(rec.get("posted_at"))
                if posted and ((start_dt and posted < start_dt) or (end_dt and posted > end_dt)):
                    self._mark(ad_id, page, "out_of_range", f"posted {rec.get('posted_at')}", done)
                    continue
                self._mark(ad_id, page, "saved", None, done)
                saved += 1
                self.log("info", f"Saved #{saved}: {rec.get('title')} | {rec.get('price')} | "
                                 f"{rec.get('phone_numbers') or 'no phone'} | posted {rec.get('posted_at')}")
                if max_ads and saved >= max_ads:
                    db.update_job(self.job_id, last_completed_page=page)
                    return self._finish(f"Reached the ad limit ({max_ads}).")

            db.update_job(self.job_id, last_completed_page=page,
                          message=f"Page {page}/{listing['total_pages']} done, {saved} ads saved")
            if sort == "date_desc" and start_dt and regular_in_window == 0:
                return self._finish(f"Reached ads listed before the start date. Saved {saved} ads.")
            if page >= listing["total_pages"]:
                return self._finish(f"Processed all {listing['total_pages']} result pages. Saved {saved} ads.")
            referer = url
            page += 1
            self.human_delay(params, listing=True)

    def _mark(self, ad_id, page, status, note, done):
        db.mark_job_ad(self.job_id, ad_id, page, status, note)
        done.add(ad_id)


class JobManager:
    def __init__(self):
        self._runners = {}
        self._lock = threading.Lock()

    def is_running(self, job_id):
        with self._lock:
            return job_id in self._runners

    def start(self, job_id):
        with self._lock:
            if job_id in self._runners:
                return False
            runner = JobRunner(job_id, self)
            self._runners[job_id] = runner
        db.update_job(job_id, status="running", message="Starting...")
        runner.start()
        return True

    def pause(self, job_id):
        with self._lock:
            runner = self._runners.get(job_id)
        if runner:
            runner.stop_event.set()
            db.update_job(job_id, status="pausing", message="Pausing after the current request...")
            return True
        job = db.get_job(job_id)
        if job and job["status"] in ("pending", "interrupted", "failed"):
            db.update_job(job_id, status="paused", message="Paused")
        return False

    def _finished(self, job_id):
        with self._lock:
            self._runners.pop(job_id, None)

    def recover(self, auto_resume=True):
        """Jobs left 'running' belong to a previous process that died; mark and optionally resume them."""
        for job_id in db.jobs_with_status("pausing"):
            db.update_job(job_id, status="paused", message="Paused")
        for job_id in db.jobs_with_status("running"):
            db.update_job(job_id, status="interrupted", message="Interrupted (app was closed or crashed)")
            db.add_log(job_id, "warning", "Detected interrupted run.")
            if auto_resume:
                db.add_log(job_id, "info", "Auto-resuming after restart.")
                self.start(job_id)
