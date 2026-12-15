# ikman.lk Vehicle Scraper

A local web tool that searches [ikman.lk](https://ikman.lk) with your filters, opens every matching ad at
a human-like pace, and saves the details, including the seller's phone numbers, to a local SQLite
database. You can export the results to Excel or CSV. If a job is interrupted, it continues from where it stopped.

## Requirements
- Python 3.9 or later. On Windows, tick "Add python.exe to PATH" in the installer.
- Git, to clone the repository.
- Optional, only for the "Real browser" engine: Microsoft Edge or Google Chrome. If neither is installed, run
  `.venv\Scripts\python -m playwright install chromium` on Windows or
  `.venv/bin/python -m playwright install chromium` on macOS/Linux.

## Clone and run

**Windows**
```powershell
git clone https://github.com/<your-user>/<repo>.git
cd <repo>
run.bat
```
You can also double-click `run.bat` in File Explorer.

**macOS / Linux**
```bash
git clone https://github.com/<your-user>/<repo>.git
cd <repo>
chmod +x run.sh   # only needed if the file lost its executable bit
./run.sh
```

The first run creates a `.venv` virtual environment and installs the dependencies, which takes about a minute.
Later runs start straight away. When `requirements.txt` changes after a `git pull`, the launcher installs
the new dependencies automatically. The app opens at http://127.0.0.1:5000. To stop it, press **Ctrl+C**
in the console window.

Launcher options: `run.bat --port 8080`, `--no-browser` (don't open a web page), and `--no-auto-resume`.

Manual alternative, without the launcher:
```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Each user has their own local database, `data/ikman.db`, which is created automatically on the first run.
The database is not committed to Git (see `.gitignore`).

## Using the tool

1. **New scrape job**: Choose the Category, Location (district or city), Keyword, Sort order, Poster
   type (All / Members / Authorized Agent / Non-members), Ad type, Urgent, and Featured members. The tool
   loads the **Refine search** filters live from ikman for the selected category. For cars, these are
   Price, Brand → Model, Year, Condition, Transmission, Fuel, Body, Mileage, and Engine.
   - **Start date / End date** select ads by the date they were posted, in Sri Lanka time. Leave them
     empty to include any date.
   - **Check matching ads** shows how many listings match. **Open this search on ikman.lk** opens the
     same search on the site so you can check it.
2. **Jobs**: Shows live progress, saved, skipped, and failed counts. Use **Pause** and **Resume**, or
   **Re-run** a completed job to collect newer ads. Each job row has Excel and CSV download buttons.
3. **Results**: Lets you browse and search the scraped ads and download them as Excel or CSV for one
   job or all jobs.
4. **Live log**: Shows what the scraper is doing right now.

### Collected fields
Ad name, price (text and number), negotiable, Brand, Model, Trim / Edition, Year, Condition, Transmission,
Body, Fuel, Engine, Mileage, description, location and district, seller name, **all phone numbers**
(with "verified" flags), shop, member and verified flags, posted date, URL, and image URLs. Other
categories, such as motorbikes, have their own properties. These are added to the export as extra columns.

### Scraping engines (Advanced section)
| Engine | How it works |
|---|---|
| **Fast (HTTP)**, the default | Sends browser-like requests in one session, with cookies and referers. Phone numbers come from the ad page's data, so you get the same numbers that "Click to show phone number" reveals. |
| **Real browser** | Runs your installed Edge or Chrome through Playwright. It scrolls the page and clicks **"Click to show phone number"** like a visitor. Tick "Show browser window" to watch it work. If neither Edge nor Chrome is installed, run `python -m playwright install chromium`. |

Both engines wait a random time between pages (3–8 s by default, configurable). Every 18–35 pages they
also take a longer 30–90 s break. Temporary errors such as HTTP 429/403/5xx and network problems are
retried with back-off.

### How resuming works
- Each processed ad (`job_ads` table) and each completed result page is recorded as it happens.
- **Pause**, closing the app, a crash, or a network outage keeps the job's progress. **Resume** reopens
  the last completed result page and skips ads that are already processed. When the app starts, it
  automatically resumes jobs that were still running when it closed. Use `--no-auto-resume` to turn
  this off.
- If an ad is already in the database from an earlier job, the scraper doesn't fetch it again, unless you
  tick "Re-scrape ads already in the database".

### Date range tips
Use **Date: Newest first** with a date range. With this sort order, the scraper stops when the listings
reach ads older than the start date. Bumped ads appear near the top even when they were posted long
ago. The scraper opens them, checks the real posted date, and skips them if they are outside the
range, which shows up as "Skipped". Other sort orders have to scan every result page.

## Files
```
run.bat / run.sh     One-click launchers (Windows / macOS-Linux)
app.py               Flask web server and API
scraper/ikman.py     URL builder and ikman data parsing
scraper/fetchers.py  HTTP and real-browser page fetchers
scraper/runner.py    Background jobs, pacing, and resume logic
scraper/db.py        SQLite storage (data/ikman.db)
scraper/export.py    Excel and CSV export
templates/, static/  Web UI
tests/               Unit tests:  python -m unittest discover -s tests
```

## Where the data is saved
All data is in a single **SQLite** database file, `data/ikman.db`. No database server is needed. It contains these tables:

| Table | Contents |
|---|---|
| `ads` | One row per ad, with all scraped fields. Ads found by several jobs are stored once. |
| `jobs` | Each scrape job, with its filters (as JSON), status, and last completed page. |
| `job_ads` | The ads each job processed, with their status (`saved` / `out_of_range` / `gone` / `failed`). This is what resuming uses. |
| `job_logs` | The live log messages. |

You can open the file with [DB Browser for SQLite](https://sqlitebrowser.org/) or any other SQLite tool,
or use the Excel/CSV download buttons. To keep the data somewhere else, set the environment variable
`IKMAN_DB`, for example `set IKMAN_DB=D:\data\ikman.db` before running. To back up or move your data,
copy `data/ikman.db` while the app is stopped.

## Responsible use
Phone numbers and other seller details are personal data. Use them only in ways that are allowed by
ikman.lk's terms of service and Sri Lanka's Personal Data Protection Act, for example not for spam or
for reselling the data. Keep the delays reasonable so the site isn't overloaded.
