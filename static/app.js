const $ = (id) => document.getElementById(id);
const state = { brand: "", model: "", selectedJob: null, logAfter: 0, offset: 0, pageSize: 50, jobs: [], metaSeq: 0 };

async function api(url, opts = {}) {
  const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v) => (v === "" || v == null ? null : Number(v));
const fmtCount = (c) => (c == null || c === "" ? "" : ` (${Number(String(c).replace(/,/g, "")).toLocaleString()})`);

/* ------------------------------------------------------------------ search form */
function collectParams() {
  const p = {
    name: $("f-name").value.trim(),
    category: $("f-category").value || "cars",
    location: $("f-location").value || "sri-lanka",
    query: $("f-query").value.trim(),
    sort: $("f-sort").value || "date_desc",
    poster_type: $("f-poster").value || "all_posters",
    ad_type: $("f-adtype").value,
    urgent: $("f-urgent").checked,
    featured_member: $("f-featured").checked,
    brand: state.brand,
    model: state.model,
    enum: {}, numeric: {}, money: {},
    start_date: $("f-start").value || null,
    end_date: $("f-end").value || null,
    engine: $("f-engine").value,
    show_browser: $("f-showbrowser").checked,
    delay_min: num($("f-dmin").value),
    delay_max: num($("f-dmax").value),
    max_pages: num($("f-maxpages").value) || 0,
    max_ads: num($("f-maxads").value) || 0,
    include_top_ads: $("f-top").checked,
    rescrape_existing: $("f-rescrape").checked,
  };
  document.querySelectorAll("#dynamic-filters input[type=checkbox][data-key]:checked").forEach((el) => {
    (p.enum[el.dataset.key] ||= []).push(el.value);
  });
  document.querySelectorAll("#dynamic-filters input[data-kind]").forEach((el) => {
    if (el.value === "") return;
    ((p[el.dataset.kind] ||= {})[el.dataset.key] ||= {})[el.dataset.bound] = Number(el.value);
  });
  return p;
}

function fillSelect(sel, items, current, fallback) {
  sel.innerHTML = items.map((i) => `<option value="${esc(i.value)}">${esc(i.label)}</option>`).join("");
  const values = items.map((i) => i.value);
  sel.value = values.includes(current) ? current : fallback ?? values[0];
}

function renderCategories(cats) {
  const sel = $("f-category");
  const cur = sel.value || "cars";
  const tops = cats.filter((c) => c.parent === -1);
  sel.innerHTML = tops.map((t) => {
    const kids = cats.filter((c) => c.parent === t.id);
    return `<optgroup label="${esc(t.name)}"><option value="${esc(t.slug)}">All ${esc(t.name)}</option>` +
      kids.map((k) => `<option value="${esc(k.slug)}">${esc(k.name)}${fmtCount(k.count)}</option>`).join("") + "</optgroup>";
  }).join("");
  sel.value = cur;
  if (!sel.value) sel.value = "cars";
}

function renderLocations(locs) {
  const sel = $("f-location");
  const cur = sel.value || "sri-lanka";
  const n = (c) => Number(String(c ?? 0).replace(/,/g, ""));
  const districts = locs.filter((l) => l.parent === -1).sort((a, b) => n(b.count) - n(a.count));
  sel.innerHTML = `<option value="sri-lanka">All of Sri Lanka</option>` + districts.map((d) => {
    const cities = locs.filter((l) => l.parent === d.id).sort((a, b) => n(b.count) - n(a.count));
    return `<optgroup label="${esc(d.name)}"><option value="${esc(d.slug)}">All of ${esc(d.name)}${fmtCount(d.count)}</option>` +
      cities.map((c) => `<option value="${esc(c.slug)}">${esc(c.name)}${fmtCount(c.count)}</option>`).join("") + "</optgroup>";
  }).join("");
  sel.value = cur;
  if (!sel.value) sel.value = "sri-lanka";
}

function renderDynamic(dynamic, keep) {
  const box = $("dynamic-filters");
  box.innerHTML = "";
  for (const f of dynamic) {
    if (f.type === "tree") {
      const brandItems = [{ value: "", label: `Any ${f.label}` }, ...f.values.map((v) => ({ value: v.key, label: `${v.label}${fmtCount(v.count)}` }))];
      const lab = document.createElement("label");
      lab.innerHTML = `${esc(f.label)} <select></select>`;
      const sel = lab.querySelector("select");
      fillSelect(sel, brandItems, state.brand, "");
      sel.onchange = () => { state.brand = sel.value; state.model = ""; loadMeta(); };
      box.appendChild(lab);
      const selected = f.values.find((v) => v.key === state.brand);
      if (selected && selected.children) {
        const mlab = document.createElement("label");
        mlab.innerHTML = `${esc(f.child_label || "Model")} <select></select>`;
        const msel = mlab.querySelector("select");
        fillSelect(msel, [{ value: "", label: `Any ${f.child_label || "model"}` },
          ...selected.children.map((c) => ({ value: c.key, label: `${c.label}${fmtCount(c.count)}` }))], state.model, "");
        msel.onchange = () => { state.model = msel.value; };
        box.appendChild(mlab);
      }
    } else if (f.type === "enum") {
      const div = document.createElement("div");
      div.className = "filter-box";
      const checked = keep.enum[f.key] || [];
      div.innerHTML = `<div class="title">${esc(f.label)}</div><div class="opts">` + f.values.map((v) =>
        `<label class="inline"><input type="checkbox" data-key="${esc(f.key)}" value="${esc(v.key)}" ${checked.includes(v.key) ? "checked" : ""}>
         ${esc(v.label)}${fmtCount(v.count)}</label>`).join("") + "</div>";
      box.appendChild(div);
    } else if (f.type === "numeric" || f.type === "money") {
      const kept = (keep[f.type] || {})[f.key] || {};
      const unit = f.unit ? ` (${f.unit})` : f.type === "money" ? " (Rs)" : "";
      const lab = document.createElement("label");
      lab.innerHTML = `${esc(f.label)}${esc(unit)}<span class="range">
        <input type="number" data-kind="${f.type}" data-key="${esc(f.key)}" data-bound="min" placeholder="min ${f.minimum ?? ""}" value="${kept.min ?? ""}">
        <input type="number" data-kind="${f.type}" data-key="${esc(f.key)}" data-bound="max" placeholder="max ${f.maximum ?? ""}" value="${kept.max ?? ""}"></span>`;
      box.appendChild(lab);
    }
  }
  if (!box.children.length) box.innerHTML = `<span class="muted">No extra filters for this category.</span>`;
}

async function loadMeta({ resetDynamic = false } = {}) {
  const seq = ++state.metaSeq;
  const keep = resetDynamic ? { enum: {}, numeric: {}, money: {} } : collectParams();
  $("meta-loading").classList.remove("hidden");
  $("meta-error").classList.add("hidden");
  try {
    const p = collectParams();
    const meta = await api("/api/meta", { method: "POST", body: JSON.stringify({ category: p.category, location: p.location, brand: p.brand }) });
    if (seq !== state.metaSeq) return;
    renderCategories(meta.categories);
    renderLocations(meta.locations);
    fillSelect($("f-sort"), meta.sort.map((s) => ({ value: s.id, label: s.name })), $("f-sort").value, "date_desc");
    fillSelect($("f-poster"), meta.poster_types.map((s) => ({ value: s.id, label: s.name })), $("f-poster").value, "all_posters");
    fillSelect($("f-adtype"), [{ value: "", label: "Any" }, ...meta.ad_types.map((s) => ({ value: s.value, label: s.label }))], $("f-adtype").value, "");
    renderDynamic(meta.dynamic, keep);
    $("match-count").textContent = meta.total != null ? `${meta.total.toLocaleString()} ads in this category/location` : "";
  } catch (e) {
    $("meta-error").textContent = e.message;
    $("meta-error").classList.remove("hidden");
  } finally {
    if (seq === state.metaSeq) $("meta-loading").classList.add("hidden");
  }
}

async function checkCount() {
  $("match-count").textContent = "checking...";
  try {
    const meta = await api("/api/meta", { method: "POST", body: JSON.stringify(collectParams()) });
    $("match-count").textContent = `${(meta.total ?? 0).toLocaleString()} ads match these filters (before date filter)`;
  } catch (e) { $("match-count").textContent = e.message; }
}

async function createJob(start) {
  const p = collectParams();
  p.start = start;
  try {
    const { id } = await api("/api/jobs", { method: "POST", body: JSON.stringify(p) });
    await refreshJobs();
    selectJob(id);
  } catch (e) { alert(e.message); }
}

function setQuickDates(days) {
  const iso = (d) => d.toLocaleDateString("en-CA");
  if (days < 0) { $("f-start").value = ""; $("f-end").value = ""; return; }
  const end = new Date();
  const start = new Date();
  start.setDate(end.getDate() - days);
  $("f-start").value = iso(start);
  $("f-end").value = iso(end);
}

/* ------------------------------------------------------------------ jobs */
async function jobAction(id, action) {
  try {
    if (action === "delete") {
      if (!confirm(`Delete job #${id}? Scraped ads stay in the database.`)) return;
      await api(`/api/jobs/${id}`, { method: "DELETE" });
      if (state.selectedJob === id) selectJob(null);
    } else {
      await api(`/api/jobs/${id}/${action}`, { method: "POST" });
    }
    refreshJobs();
  } catch (e) { alert(e.message); }
}

async function refreshJobs() {
  try { state.jobs = await api("/api/jobs"); } catch { return; }
  const body = $("jobs-body");
  if (!state.jobs.length) { body.innerHTML = `<tr><td colspan="8" class="muted">No jobs yet</td></tr>`; return; }
  body.innerHTML = state.jobs.map((j) => {
    const c = j.counts || {};
    const running = j.status === "running" || j.status === "pausing";
    const pct = j.total_pages ? Math.min(100, Math.round((100 * j.last_completed_page) / j.total_pages)) : 0;
    const p = j.params;
    const range = p.start_date || p.end_date ? `${p.start_date || "…"} → ${p.end_date || "…"}` : "any date";
    return `<tr class="${state.selectedJob === j.id ? "selected" : ""}">
      <td>${j.id}</td>
      <td><b>${esc(j.name)}</b><div class="msg">${esc(p.engine === "browser" ? "Real browser" : "HTTP")} · ${esc(range)} ·
        <a href="${esc(j.search_url)}" target="_blank">search</a></div></td>
      <td><span class="badge ${esc(j.status)}">${esc(j.status)}</span><div class="msg">${esc(j.message || "")}</div></td>
      <td>page ${j.current_page ?? 0} / ${j.total_pages ?? "?"}<div class="progress"><div style="width:${pct}%"></div></div>
        <div class="msg">${(j.total_listings ?? 0).toLocaleString()} listings</div></td>
      <td>${c.saved || 0}</td>
      <td>${(c.out_of_range || 0) + (c.gone || 0)}</td>
      <td>${c.failed || 0}</td>
      <td><div class="acts">
        ${running ? `<button class="small" onclick="jobAction(${j.id},'pause')" ${j.status === "pausing" ? "disabled" : ""}>Pause</button>`
                  : `<button class="small primary" onclick="jobAction(${j.id},'resume')">${j.status === "pending" ? "Start" : j.status === "completed" ? "Re-run" : "Resume"}</button>`}
        <button class="small" onclick="selectJob(${j.id})">View</button>
        <a class="button small" href="/api/export?format=xlsx&job_id=${j.id}">Excel</a>
        <a class="button small" href="/api/export?format=csv&job_id=${j.id}">CSV</a>
        <button class="small danger" onclick="jobAction(${j.id},'delete')" ${running ? "disabled" : ""}>Delete</button>
      </div></td></tr>`;
  }).join("");
  const sel = $("r-job");
  const cur = sel.value;
  sel.innerHTML = `<option value="">All scraped ads</option>` + state.jobs.map((j) => `<option value="${j.id}">#${j.id} ${esc(j.name)}</option>`).join("");
  sel.value = cur;
}

function selectJob(id) {
  state.selectedJob = id;
  state.logAfter = 0;
  state.offset = 0;
  $("log").textContent = "";
  $("r-job").value = id ?? "";
  const job = state.jobs.find((j) => j.id === id);
  $("log-title").textContent = id ? `(job #${id})` : "(select a job)";
  $("results-title").textContent = id ? `(job #${id}${job ? " " + job.name : ""})` : "(all jobs)";
  refreshJobs();
  loadAds();
  loadLogs();
}

/* ------------------------------------------------------------------ results */
async function loadAds() {
  const jobId = $("r-job").value;
  const q = $("r-search").value.trim();
  const qs = new URLSearchParams({ limit: state.pageSize, offset: state.offset });
  if (jobId) qs.set("job_id", jobId);
  if (q) qs.set("q", q);
  const exp = new URLSearchParams();
  if (jobId) exp.set("job_id", jobId);
  if (q) exp.set("q", q);
  $("r-xlsx").href = `/api/export?format=xlsx&${exp}`;
  $("r-csv").href = `/api/export?format=csv&${exp}`;
  let data;
  try { data = await api(`/api/ads?${qs}`); } catch { return; }
  $("r-total").textContent = `${data.total.toLocaleString()} ads`;
  const page = Math.floor(state.offset / state.pageSize) + 1;
  const pages = Math.max(1, Math.ceil(data.total / state.pageSize));
  $("r-page").textContent = `Page ${page} / ${pages}`;
  $("r-prev").disabled = state.offset === 0;
  $("r-next").disabled = state.offset + state.pageSize >= data.total;
  $("ads-body").innerHTML = data.rows.map((a) => `<tr>
    <td>${esc((a.posted_at || "").replace("T", " ").slice(0, 16))}</td>
    <td><a href="${esc(a.url)}" target="_blank">${esc(a.title)}</a></td>
    <td>${esc(a.price)}${a.negotiable ? `<div class="msg">${esc(a.negotiable)}</div>` : ""}</td>
    <td>${esc(a.brand)}</td><td>${esc(a.model)}</td><td>${esc(a.trim_edition)}</td><td>${esc(a.year)}</td>
    <td>${esc(a.condition)}</td><td>${esc(a.transmission)}</td><td>${esc(a.body)}</td><td>${esc(a.fuel)}</td>
    <td>${esc(a.engine)}</td><td>${esc(a.mileage)}</td><td>${esc(a.location)}${a.area ? `, ${esc(a.area)}` : ""}</td>
    <td>${esc(a.seller_name)}</td><td class="phone">${esc(a.phone_numbers).replace(/, /g, "<br>")}</td>
    <td class="desc"><div class="more" onclick="this.classList.toggle('open')" title="click to expand">${esc(a.description)}</div></td>
  </tr>`).join("") || `<tr><td colspan="17" class="muted">No ads yet</td></tr>`;
}

async function loadLogs() {
  const id = state.selectedJob;
  if (!id) return;
  let rows;
  try { rows = await api(`/api/jobs/${id}/logs?after=${state.logAfter}`); } catch { return; }
  if (id !== state.selectedJob || !rows.length) return;
  const pre = $("log");
  const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
  pre.textContent += rows.map((r) => `${r.ts.replace("T", " ")}  ${r.level.toUpperCase().padEnd(7)} ${r.message}`).join("\n") + "\n";
  state.logAfter = rows[rows.length - 1].id;
  if (atBottom) pre.scrollTop = pre.scrollHeight;
}

/* ------------------------------------------------------------------ wiring */
$("f-category").onchange = () => { state.brand = ""; state.model = ""; loadMeta({ resetDynamic: true }); };
$("f-location").onchange = () => loadMeta();
$("btn-count").onclick = checkCount;
$("btn-preview").onclick = async () => {
  const { url } = await api("/api/preview-url", { method: "POST", body: JSON.stringify(collectParams()) });
  window.open(url, "_blank");
};
$("btn-start").onclick = () => createJob(true);
$("btn-create-only").onclick = () => createJob(false);
document.querySelectorAll(".quick button").forEach((b) => (b.onclick = () => setQuickDates(Number(b.dataset.days))));
$("r-job").onchange = () => selectJob($("r-job").value ? Number($("r-job").value) : null);
let searchTimer;
$("r-search").oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { state.offset = 0; loadAds(); }, 350); };
$("r-prev").onclick = () => { state.offset = Math.max(0, state.offset - state.pageSize); loadAds(); };
$("r-next").onclick = () => { state.offset += state.pageSize; loadAds(); };

$("f-category").innerHTML = `<option value="cars">Cars</option>`;
$("f-location").innerHTML = `<option value="sri-lanka">All of Sri Lanka</option>`;
loadMeta();
refreshJobs();
loadAds();
setInterval(refreshJobs, 3000);
setInterval(loadLogs, 2000);
setInterval(() => {
  const job = state.jobs.find((j) => j.id === state.selectedJob);
  if (job && (job.status === "running" || job.status === "pausing")) loadAds();
}, 5000);
