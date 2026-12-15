"""Page fetchers. Both return the parsed `window.initialData` object of a page.

* HttpFetcher    - fast; plain HTTPS requests that look like a normal browser session.
* BrowserFetcher - drives a real Edge/Chrome via Playwright, scrolls the page and clicks
                   "Click to show phone number" like a human visitor.
"""
import random
import re

import requests

from .ikman import BASE_URL, IkmanError, extract_initial_data

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")
RETRY_STATUSES = {403, 408, 425, 429, 500, 502, 503, 504}


class NotFound(IkmanError):
    pass


class FetchFailed(IkmanError):
    """Network/blocking problem that persisted after all retries."""


class Stopped(Exception):
    pass


class HttpFetcher:
    def __init__(self, sleep, log, max_retries=5):
        self.sleep = sleep
        self.log = log
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,si;q=0.8",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin",
        })
        self._warmed_up = False

    def _get(self, url, referer=None):
        if not self._warmed_up:
            self._warmed_up = True
            try:
                self.session.get(f"{BASE_URL}/en", timeout=30)
                self.sleep(random.uniform(1.0, 3.0))
            except requests.RequestException:
                pass
        last_err = None
        for attempt in range(1, self.max_retries + 1):
            try:
                headers = {"Referer": referer} if referer else {}
                r = self.session.get(url, headers=headers, timeout=40)
                if r.status_code == 404:
                    raise NotFound(f"404 Not Found: {url}")
                if r.status_code in RETRY_STATUSES:
                    raise IkmanError(f"HTTP {r.status_code}")
                r.raise_for_status()
                return extract_initial_data(r.content.decode("utf-8", errors="replace"))
            except NotFound:
                raise
            except (requests.RequestException, IkmanError, ValueError) as e:
                last_err = e
                if attempt == self.max_retries:
                    break
                wait = min(300, 15 * 2 ** (attempt - 1)) + random.uniform(0, 10)
                self.log("warning", f"Request failed ({e}); retry {attempt}/{self.max_retries - 1} in {wait:.0f}s")
                self.sleep(wait)
        raise FetchFailed(f"Giving up on {url} after retries: {last_err}")

    def fetch_listing(self, url, referer=None):
        return self._get(url, referer)

    def fetch_ad(self, url, referer=None):
        return self._get(url, referer), []

    def close(self):
        self.session.close()


class BrowserFetcher:
    """Real browser session. Must be created and used from a single thread."""

    def __init__(self, sleep, log, headless=True, max_retries=4):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise IkmanError("Browser mode needs Playwright: pip install playwright") from e
        self.sleep = sleep
        self.log = log
        self.max_retries = max_retries
        self._pw = sync_playwright().start()
        self.browser = None
        errors = []
        for channel in ("msedge", "chrome", None):
            try:
                self.browser = self._pw.chromium.launch(channel=channel, headless=headless)
                log("info", f"Browser started ({channel or 'bundled chromium'}, headless={headless})")
                break
            except Exception as e:  # noqa: BLE001 - try next available browser
                errors.append(f"{channel}: {str(e).splitlines()[0]}")
        if not self.browser:
            self._pw.stop()
            raise IkmanError("No browser available. Install Edge/Chrome or run "
                             "'python -m playwright install chromium'. " + "; ".join(errors))
        self.context = self.browser.new_context(
            locale="en-US", timezone_id="Asia/Colombo",
            viewport={"width": random.choice([1366, 1440, 1536, 1920]), "height": random.choice([768, 864, 900, 1080])},
        )
        self.context.route(re.compile(r".*\.(png|jpe?g|gif|webp|svg|woff2?|ttf|mp4)(\?.*)?$"),
                           lambda route: route.abort())
        self.page = self.context.new_page()

    def _human_scroll(self):
        for _ in range(random.randint(2, 5)):
            self.page.mouse.wheel(0, random.randint(250, 700))
            self.sleep(random.uniform(0.3, 1.2))

    def _goto(self, url, referer=None):
        last_err = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.page.goto(url, referer=referer, wait_until="domcontentloaded", timeout=60000)
                if resp is not None and resp.status == 404:
                    raise NotFound(f"404 Not Found: {url}")
                if resp is not None and resp.status in RETRY_STATUSES:
                    raise IkmanError(f"HTTP {resp.status}")
                data = self.page.evaluate("() => window.initialData || null")
                if not data:
                    data = extract_initial_data(self.page.content())
                return data
            except NotFound:
                raise
            except Stopped:
                raise
            except Exception as e:  # noqa: BLE001 - playwright raises many error types
                last_err = e
                if attempt == self.max_retries:
                    break
                wait = min(300, 15 * 2 ** (attempt - 1)) + random.uniform(0, 10)
                self.log("warning", f"Page load failed ({str(e).splitlines()[0]}); retry in {wait:.0f}s")
                self.sleep(wait)
        raise FetchFailed(f"Giving up on {url} after retries: {last_err}")

    def fetch_listing(self, url, referer=None):
        data = self._goto(url, referer)
        self._human_scroll()
        return data

    def fetch_ad(self, url, referer=None):
        data = self._goto(url, referer)
        self._human_scroll()
        phones = []
        try:
            btn = self.page.locator("button.gtm-show-number").first
            if btn.count():
                btn.scroll_into_view_if_needed(timeout=5000)
                self.sleep(random.uniform(0.4, 1.2))
                btn.click(timeout=5000)
                self.page.wait_for_selector("a[href^='tel:']", state="attached", timeout=5000)
                for href in self.page.eval_on_selector_all(
                        "a[href^='tel:']", "els => els.map(e => e.getAttribute('href'))"):
                    num = href.replace("tel:", "").strip()
                    if num and num not in phones:
                        phones.append(num)
        except Stopped:
            raise
        except Exception as e:  # noqa: BLE001 - phone reveal is best effort; JSON data is the fallback
            self.log("debug", f"Could not click phone button: {str(e).splitlines()[0]}")
        return data, phones

    def close(self):
        for closer in (self.context.close, self.browser.close, self._pw.stop):
            try:
                closer()
            except Exception:  # noqa: BLE001
                pass
