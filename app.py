"""Web UI for the ikman.lk scraper.  Run:  python app.py   then open http://127.0.0.1:5000"""
import argparse
import threading
import time
import webbrowser
from datetime import datetime

import requests
from flask import Flask, Response, jsonify, render_template, request

from scraper import db, export
from scraper.fetchers import USER_AGENT
from scraper.ikman import IkmanError, build_search_url, extract_initial_data, search_meta
from scraper.runner import JobManager, date_bounds

app = Flask(__name__)
manager = JobManager()
_meta_cache = {}
_META_TTL = 600


def _fetch_meta(params):
    key = build_search_url(params)
    hit = _meta_cache.get(key)
    if hit and time.time() - hit[0] < _META_TTL:
        return hit[1]
    r = requests.get(key, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}, timeout=30)
    r.raise_for_status()
    meta = search_meta(extract_initial_data(r.content.decode("utf-8", errors="replace")))
    meta["url"] = key
    _meta_cache[key] = (time.time(), meta)
    return meta


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/meta")
def api_meta():
    try:
        return jsonify(_fetch_meta(request.get_json(force=True) or {}))
    except (requests.RequestException, IkmanError, ValueError) as e:
        return jsonify({"error": f"Could not load filters from ikman.lk: {e}"}), 502


@app.post("/api/preview-url")
def api_preview_url():
    return jsonify({"url": build_search_url(request.get_json(force=True) or {})})


@app.get("/api/jobs")
def api_jobs():
    jobs = db.list_jobs()
    for j in jobs:
        j["search_url"] = build_search_url(j["params"])
    return jsonify(jobs)


@app.post("/api/jobs")
def api_create_job():
    params = request.get_json(force=True) or {}
    try:
        start_dt, end_dt = date_bounds(params)
    except ValueError:
        return jsonify({"error": "Invalid start/end date"}), 400
    if start_dt and end_dt and start_dt > end_dt:
        return jsonify({"error": "Start date must be before end date"}), 400
    name = (params.pop("name", "") or "").strip() or f"{params.get('category', 'cars')} @ " \
        f"{params.get('location', 'sri-lanka')} {datetime.now():%Y-%m-%d %H:%M}"
    start_now = params.pop("start", True)
    job_id = db.create_job(name, params)
    if start_now:
        manager.start(job_id)
    return jsonify({"id": job_id})


@app.post("/api/jobs/<int:job_id>/<action>")
def api_job_action(job_id, action):
    job = db.get_job(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    if action in ("start", "resume"):
        if job["status"] == "completed":
            # Re-running a completed job re-checks pages for new ads; processed ads are skipped.
            db.update_job(job_id, last_completed_page=0, finished_at=None)
        manager.start(job_id)
    elif action == "pause":
        manager.pause(job_id)
    else:
        return jsonify({"error": "Unknown action"}), 400
    return jsonify({"ok": True})


@app.delete("/api/jobs/<int:job_id>")
def api_delete_job(job_id):
    if manager.is_running(job_id):
        return jsonify({"error": "Pause the job before deleting it"}), 409
    db.delete_job(job_id)
    return jsonify({"ok": True})


@app.get("/api/jobs/<int:job_id>/logs")
def api_logs(job_id):
    return jsonify(db.get_logs(job_id, int(request.args.get("after", 0))))


@app.get("/api/ads")
def api_ads():
    job_id = request.args.get("job_id", type=int)
    limit = min(request.args.get("limit", 50, type=int), 500)
    offset = request.args.get("offset", 0, type=int)
    total, rows = db.query_ads(job_id, request.args.get("q"), limit, offset)
    return jsonify({"total": total, "rows": rows})


@app.get("/api/export")
def api_export():
    job_id = request.args.get("job_id", type=int)
    fmt = request.args.get("format", "xlsx")
    ads = db.iter_ads(job_id, request.args.get("q"))
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    base = f"ikman_job{job_id}_{stamp}" if job_id else f"ikman_all_{stamp}"
    if fmt == "csv":
        return Response(export.to_csv(ads), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={base}.csv"})
    return Response(export.to_xlsx(ads),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={base}.xlsx"})


def main():
    ap = argparse.ArgumentParser(description="ikman.lk scraper web UI")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--no-auto-resume", action="store_true", help="don't resume interrupted jobs on startup")
    ap.add_argument("--no-browser", action="store_true", help="don't open the web page automatically")
    args = ap.parse_args()

    db.init_db()
    manager.recover(auto_resume=not args.no_auto_resume)
    url = f"http://{args.host}:{args.port}"
    print(f"ikman scraper running at {url}  (database: {db.DB_PATH})")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
