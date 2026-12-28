"use strict";

// Only same-origin, authenticated endpoints supply content. Escape data at each HTML boundary.
const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g,
  c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function imageUrl(value) {
  return typeof value === "string" && /^\/api\/(?:image|asset)\/[\w-]+$/.test(value) ? esc(value) : "";
}

const paths = {
  Queue: "M2 7l10-5 10 5-10 5z M2 12l10 5 10-5M2 17l10 5 10-5",
  Calendar: "M3 5h18v16H3z M7 3v4M17 3v4M3 10h18",
  History: "M3 5v5h5 M4 10a9 9 0 1 1 2 9 M12 7v6l4 2",
  Assets: "M2 4h20v16H2z M3 17l5-5 4 4 5-6 5 6 M8 8h.5v.5H8z",
  list: "M2 5h1M8 5h14M2 12h1M8 12h14M2 19h1M8 19h14",
  pause: "M6 5h3v14H6z M15 5h3v14h-3z",
  resume: "M6 3v18l14-9z",
  next: "M9 5l7 7-7 7",
  prev: "M15 5l-7 7 7 7",
  download: "M12 3v12m-5-5 5 5 5-5M3 16v5h18v-5",
  copy: "M8 8h13v13H8z M16 5V3H3v13h2",
  edit: "M3 21l1-6L17 2l5 5L9 20z M14 5l5 5",
  layout: "M3 3h18v18H3z M3 10h18 M10 10v11",
  palette: "M12 3a9 9 0 1 0 0 18c3 0-3-7 4-7h2c5 0 3-11-6-11z M7 12h.5M9 8h.5M14 7h.5M17 10h.5",
  notes: "M3 3h18v18H3z M7 8h10M7 12h7M7 16h4",
  check: "M3 12l6 6L21 6",
  close: "M5 5l14 14M5 19 19 5",
  refresh: "M3 11a9 9 0 0 1 15-6l3 3M21 3v5h-5M21 13a9 9 0 0 1-15 6l-3-3M3 21v-5h5",
};

function icon(name) {
  return `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}

const tabs = ["Queue", "Calendar", "History", "Assets"];
const statuses = ["planned", "draft", "review", "approved", "blocked", "rejected", "expired",
  "superseded", "publishing", "published", "uncertain", "failed", "retry"];
const readOnly = new Set(["rejected", "failed", "expired", "superseded", "publishing", "published", "uncertain"]);
const labels = new Map(Object.entries({
  review: "In review", approved: "Approved", classic: "Comet Classic", daydream: "Comet Daydream",
  night: "Comet Night", poster: "Matchday poster", single: "Full analysis", stats: "Statistics",
  spotlight: "Player spotlight", front: "Front", duel: "Head-to-head",
  cover: "Album cover", session: "Matchday session", short: "Breaking news", DRY_RUN: "Dry run",
  REVIEW_REQUIRED: "Review required", FULL_AUTO: "Full auto"
}));
const label = value => labels.get(value) ?? String(value ?? "").replaceAll("_", " ").replace(/^\w/, s => s.toUpperCase());
const pill = value => `<span class="pill ${esc(value)}">${esc(label(value))}</span>`;
const title = match => `${match.home.name} v ${match.away.name}`;
const groupTitle = job => job.matches.map(title).join(" · ") || job.id;
const short = key => esc(key?.slice(0, 12) || "—");
const dateFormat = options => new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Bangkok", ...options });
const clock = dateFormat({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const fullDate = dateFormat({ weekday: "short", day: "numeric", month: "short", year: "numeric" });
const time = stamp => stamp ? clock.format(new Date(stamp)) : "TBC";
const day = stamp => stamp ? fullDate.format(new Date(stamp)) : "TBC";
const stamp = value => value ? `${day(value)} · ${time(value)}` : "—";
// HTML date controls are timezone-free. Bangkok is UTC+07 throughout the PL era.
const dateKey = value => value ? new Date(Date.parse(value) + 7 * 3600000).toISOString().slice(0, 10) : "";
const datePlus = (date, days) => new Date(Date.parse(date) + 86400000 * days).toISOString().slice(0, 10);

let state, selected, flashTimer;
let tab = "Queue", statusFilter = "", assetFilter = "", page = 0, calendarDate, days = 7;
let busy = false, pausing = false, pauseRevision = 0;
const current = () => state?.jobs.find(job => job.id === selected);
const dirty = () => $("caption") && ($("caption").value !== current().caption ||
  Array.from(document.querySelectorAll("#options select")).some(select => select.value !== select.dataset.initial));
const discard = () => !dirty() || confirm("Discard your unsaved caption and selection changes?");

function select(name, values, value, description, first = "") {
  const options = first ? [["", first], ...values] : values;
  return `<select name="${esc(name)}" aria-label="${esc(description)}" data-initial="${esc(value)}">
    ${options.map(item => {
      const [key, text] = Array.isArray(item) ? item : [item, label(item)];
      return `<option value="${esc(key)}" ${String(key) === String(value) ? "selected" : ""}>${esc(text)}</option>`;
    }).join("")}
  </select>`;
}

function teamLabel(match, team) {
  const art = state.assets.find(a => a.team_code === team.team_code && a.season === match.season &&
    a.kind === "badge" && (a.status === "verified" || (state.demo && a.status === "sample")));
  const url = imageUrl(art?.url);
  return `<span class="team">${url ? `<img src="${url}" alt="">` : icon("Queue")}${esc(team.name)}</span>`;
}

function queue(jobs) {
  const groups = new Map();
  for (const job of jobs) {
    const date = day(job.kickoff);
    if (!groups.has(date)) groups.set(date, []);
    groups.get(date).push(job);
  }
  return `<section class="panel queue">
    <div class="panel-heading"><h2>${icon("list")}Queue <span>(Upcoming Fixtures)</span></h2>
      ${select("filter", statuses, statusFilter, "Filter by status", "All statuses")}</div>
    <div class="match-list">${Array.from(groups, ([date, group]) => {
      const count = group.reduce((total, j) => total + j.matches.length, 0);
      return `<h3>${icon("Calendar")}${date} <span>${count} ${count === 1 ? "fixture" : "fixtures"}</span></h3>
        ${group.map(job => `<button class="match" data-do="open" data-id="${esc(job.id)}"
          aria-current="${job.id === selected}">
          <span class="teams">${job.matches.map(m => `<span class="pair"><time>${time(m.kickoff_time)}</time>
            <span>${teamLabel(m, m.home)}${teamLabel(m, m.away)}</span></span>`).join("") || short(job.id)}</span>
          <span class="job-status">${pill(job.state)}${job.matches.length > 1 ? "Album" : ""}</span>${icon("next")}
        </button>`).join("")}`;
    }).join("") || `<p class="empty">${statusFilter ? "No jobs with this status." : "No upcoming fixtures yet."}</p>`}</div>
  </section>`;
}

function preview(job) {
  const images = job?.images || [];
  const url = imageUrl(images[page]);
  return `<section class="panel preview" aria-label="Matchday graphics">
    ${images.length > 1 ? `<div class="pager">
      <button data-do="prev" aria-label="Previous image">${icon("prev")}</button>
      <strong>${job.matches.length > 1 && page === 0 ? "Album cover" : "Graphic"} · ${page + 1} / ${images.length}</strong>
      <button data-do="next" aria-label="Next image">${icon("next")}</button>
    </div>` : ""}
    ${url ? `<a href="${url}" target="_blank" rel="noopener" class="poster" title="Open full-size graphic">
      <img src="${url}" alt="${esc(groupTitle(job))} · graphic ${page + 1}"></a>`
      : `<p class="empty">${job ? "No graphic generated for this job." : "Select a match to preview its graphic."}</p>`}
    <div class="row">
      ${url ? `<a class="button" href="${url}" download="comet-matchday-${page + 1}.png">${icon("download")}Download PNG</a>` : ""}
      ${job?.caption ? `<button data-do="copy">${icon("copy")}Copy Caption</button>` : ""}
    </div>
  </section>`;
}

function preferences(job) {
  const o = job.options;
  return `<fieldset id="options">
    <div class="row">
      <label><span>${icon("layout")}Layout</span>${select("layout", state.layouts, o.layout, "Layout")}</label>
      <label><span>${icon("palette")}Theme</span>${select("theme", state.themes, o.theme, "Theme")}</label>
    </div>
    <details id="featured" ${o.layout === "poster" && job.matches.length === 1 ? "open" : ""}>
      <summary>Featured players</summary>
      ${job.matches.map(m => `
        <div class="row">${["home","away"].map(side => {
          const key = `${m.fixture}-${side}`;
          const candidates = (m[side].candidates || []).filter(p => p.availability === "a" && p.team_code === m[side].team_code);
          return `<label>${esc(m[side].name)}${select(key, candidates.map(p => [p.code, p.name]),
            o.players?.[key] ?? "", m[side].name, "Automatic")}</label>`;
        }).join("")}</div>`).join("")}
    </details>
    <details><summary>Insights &amp; caption style</summary>
      <label>Caption style${select("style", ["friendly","storytelling","informative","humorous","short"], o.style, "Style")}</label>
      ${job.matches.map(m => `<div class="choices">
        <b>${esc(title(m))}</b>
        <label>Lead insight${select(`insight-${m.fixture}`, (m.insight_options || []).map(i => [i.id, i.text]),
          o.insights[m.fixture] ?? "", "Lead insight", "Highest ranked")}</label>
        <p class="lead" lang="th"></p>
      </div>`).join("")}
      <small>Regenerate to apply selections and replace the caption. A new version needs fresh approval.</small>
    </details>
  </fieldset>`;
}

function review(job) {
  const issues = (keys, css) => [...new Set(keys)].map(key =>
    `<li class="${css}">${icon("notes")}${esc(label(key))}</li>`).join("");
  const capture = job.checked_official_at ?? job.matches[0]?.official_at;
  const late = job.state === "review" && Date.parse(job.due) <= Date.parse(state.now);
  const blockers = [...new Set(job.error ? [job.error, ...job.blocks] : job.blocks)];
  const notes = issues(blockers, "danger") + issues(job.warnings, "warning");
  return `<h3>${icon("notes")}Review Notes</h3>
    <ul class="checks">
      <li>${icon("Calendar")}Publish · ${stamp(job.due)} ICT</li>
      ${capture ? `<li>${icon("History")}FPL data · ${stamp(capture)} ICT</li>` : ""}
      ${job.caption && !notes ? `<li class="good">${icon("check")}No recorded blockers</li>` : ""}
      ${late ? '<li class="danger">The approval window has closed. Reschedule before approval.</li>' : ""}
      ${job.state === "draft" ? "<li>Approval opens when the final preview is ready.</li>" : ""}
    </ul>
    ${notes ? `<details class="flags" ${job.blocks.length || job.error ? "open" : ""}>
      <summary>${blockers.length} blocking · ${job.warnings.length} warning${job.warnings.length === 1 ? "" : "s"}</summary>
      <ul>${notes}</ul></details>` : ""}`;
}

function schedule(job) {
  return `<details class="schedule"><summary>Reschedule or exclude a fixture</summary>
    <label>Publish at (Bangkok)
      <input type="datetime-local" id="due" value="${dateKey(job.due)}T${time(job.due)}" required>
    </label>
    <button data-do="reschedule">Save time</button>
    ${job.matches.map(m => `<button class="danger" data-do="exclude" data-id="${esc(m.fixture)}">
      Exclude ${esc(title(m))}</button>`).join("")}
  </details>`;
}

function editor(job) {
  const locked = !job || readOnly.has(job.state);
  const editable = !locked && job.version && job.caption;
  const canApprove = editable && !job.blocks.length && job.state === "review" && Date.parse(job.due) > Date.parse(state.now);
  return `<section class="panel editor">
    <div class="panel-heading"><h2>${icon("edit")}Edit &amp; Approve</h2></div>
    ${job ? `<div class="edit-body">
      ${job.caption ? `<label class="caption" for="caption">Caption (สำหรับโพสต์ Facebook) <em>*</em></label>
        <textarea id="caption" lang="th" ${editable ? "" : "readonly"} maxlength="8000">${esc(job.caption)}</textarea>
        <div class="counter"><span id="count"></span> / 8,000</div>
        <div id="save" hidden>
          <p>Remove or reorder approved lines within each match. Keep fixture names, statistics and footer intact.</p>
          <button data-do="edit" class="primary">Validate &amp; save caption</button>
        </div>` : ""}
      ${editable && job.options ? preferences(job) : ""}
      ${review(job)}
      ${job.state === "failed" ? `<button class="primary" data-do="reopen">${icon("refresh")}Reopen for review</button>
        <small>Only for confirmed non-delivery. The next worker run prepares a new review.</small>` :
      locked ? `<p>${pill(job.state)} This version is read-only.</p>` :
        `<button class="primary" data-do="approve" id="approve" data-allowed="${Boolean(canApprove)}"
          ${canApprove ? "" : "disabled"}>${icon("check")}${job.state === "approved" ? "Approved" : "Approve version"}</button>
        <div class="row">
          <button data-do="reject" ${!job.version || job.state === "rejected" ? "disabled" : ""}>${icon("close")}Reject</button>
          <button data-do="regenerate" ${!editable ? "disabled" : ""}>${icon("refresh")}Regenerate</button>
        </div>${schedule(job)}`}
      </div>` : `<p class="empty">Select a match to review it.</p>`}
  </section>`;
}

function overview() {
  const count = (...states) => state.jobs.filter(j => states.includes(j.state)).length;
  const upcoming = state.jobs.filter(j => !readOnly.has(j.state) && Date.parse(j.kickoff) > Date.parse(state.now));
  const stats = [
    ["Upcoming fixtures", upcoming.reduce((n,j) => n + j.matches.length, 0)],
    ["Drafts", count("draft")], ["In review", count("review")], ["Approved", count("approved")],
    ["Published", count("published")], ["Failed / retry", count("failed", "retry")],
    ["Blocked / uncertain", count("blocked", "uncertain")],
    ["Estimated AI cost" + (state.ai_requests == null ? "" : " · " + Number(state.ai_requests) + " requests"), state.ai_cost == null ? "—" : "$" + Number(state.ai_cost).toFixed(4)]
  ];
  return `<dl class="stats panel">${stats.map(([key,value]) => `<div><dt>${key}</dt><dd>${value}</dd></div>`).join("")}</dl>`;
}

function workspace() {
  const jobs = state.jobs.filter(j => !statusFilter || j.state === statusFilter)
    .sort((a,b) => Number(readOnly.has(a.state)) - Number(readOnly.has(b.state)) || Date.parse(a.kickoff) - Date.parse(b.kickoff));
  if (!jobs.some(j => j.id === selected)) {
    // Show the two-portrait composition on first opening the historical sample only.
    const example = state.demo && !selected && jobs.find(j => j.state === "review" &&
      j.matches.length === 1 && ["home", "away"].every(side => {
        const m = j.matches[0];
        const player = m[side].players?.[0];
        return player && state.assets.some(a => a.status === "sample" && a.kind === "portrait" &&
          a.season === m.season && a.team_code === m[side].team_code &&
          a.player_code === player.code && a.position === player.position);
      }));
    selected = (example || jobs.find(j => j.caption && !readOnly.has(j.state)) || jobs[0])?.id;
    page = 0;
  }
  const job = current();
  if (page >= (job?.images.length ?? 0)) page = 0;
  return `<div class="workspace">${queue(jobs)}${preview(job)}${editor(job)}</div>${overview()}`;
}

function calendar() {
  const start = calendarDate || dateKey(state.now);
  return `<section class="panel full">
    <div class="toolbar">
      <h2>${icon("Calendar")}Publishing calendar</h2>
      <div class="controls">
        ${select("range", [[1,"Daily"],[7,"Weekly"]], days, "View")}
        <button data-do="back" aria-label="Previous period">${icon("prev")}</button>
        <input aria-label="Start date" type="date" id="start" value="${start}">
        <button data-do="forward" aria-label="Next period">${icon("next")}</button>
        <button data-do="today">Today</button>
      </div>
    </div>
    <p>Grouped by publish date · Bangkok time · ${esc(label(state.mode))}</p>
    ${Array.from({length: days}, (_, i) => {
      const key = datePlus(start, i);
      const jobs = state.jobs.filter(j => dateKey(j.due) === key).sort((a,b) => Date.parse(a.due) - Date.parse(b.due));
      return `<div class="calendar-day"><h3>${day(key)}</h3>
        <div>${jobs.map(job => `<button class="plan" data-do="open" data-id="${esc(job.id)}">
          <span><time>${time(job.due)}</time>${job.matches.length > 1 ? "Album" : "Single"}</span>
          <span>${job.matches.map(m => `<span>${esc(title(m))}
            <small>Kickoff ${dateKey(m.kickoff_time) === key ? time(m.kickoff_time) : stamp(m.kickoff_time)}</small></span>`).join("")}</span>
          ${pill(job.state)}${icon("next")}</button>`).join("") || "<small>No posts planned</small>"}</div></div>`;
    }).join("")}
  </section>`;
}

function analytics() {
  const {cohorts = [], captures = []} = state.metrics || {};
  return `<section class="panel full">
    <h2>Facebook engagement</h2>
    ${cohorts.map(c => {
      const rate = c.median_interactions_per_1000_viewers;
      return `<p>${c.simulated ? "Simulation · " : ""}${esc(c.page_id)} · ${esc(c.version)} · ${esc(c.poll)} ·
        ${esc(c.eligible)} / ${esc(c.posts)} eligible · Median interactions per 1,000 viewers
        <b>${rate == null ? "unavailable" : Number(rate).toFixed(1)}</b></p>`;
    }).join("")}
    ${captures.map(c => `<details><summary>${c.simulated ? "Simulation · " : ""}${stamp(c.captured_at)} ·
      ${esc(c.target)} · ${esc(c.poll)}</summary>
      <ul>${c.samples.map(s => `<li>${esc(s.field)} · ${esc(s.period)} ${stamp(s.end_time)} ·
        ${esc(s.value ?? s.unavailable ?? "Unavailable")}</li>`).join("")}</ul></details>`).join("") ||
      "<p>No measurements yet. Eligible posts are checked after 24, 72 and 168 hours.</p>"}
  </section>`;
}

function postLink(receipt) {
  if (!receipt) return "";
  if (receipt.simulated) return `<p>Simulation · ${esc(receipt.post_id)}</p>`;
  const id = esc(receipt.post_id);
  return /^https:\/\/(?:www\.)?facebook\.com\/[\w./-]+$/.test(receipt.url)
    ? `<a rel="noopener noreferrer" href="${esc(receipt.url)}" target="_blank">Facebook post ${id}</a>` : id;
}

function history() {
  return `<section class="panel full"><h2>${icon("History")}Publishing history</h2>
    ${state.jobs.map(job => `<article class="record">
      <div><button class="link" data-do="open" data-id="${esc(job.id)}">${esc(groupTitle(job))}</button>
        ${pill(job.state)}${job.published ? `<span>Published ${stamp(job.published)}</span>` : ""}
        ${postLink(job.receipt)}</div>
      ${job.error ? `<p class="danger">${esc(label(job.error))}</p>` : ""}
      <details><summary>Fixture IDs ${esc(job.matches.map(m => m.fixture).join(", "))} ·
        Version ${short(job.version)} ${job.attempts == null ? "" : ` · Attempts ${esc(job.attempts)}`}</summary>
        <p>Job ${esc(job.id)}<br>Content version ${esc(job.version)}</p>
        ${job.matches.map(m => `<p>${esc(title(m))} · GW${esc(m.gw)} · ${stamp(m.kickoff_time)}
          <br>Official snapshot ${esc(m.provenance?.official_id || "—")} · ${stamp(m.official_at)}
          <br>Forecast ${esc(m.run_id || "—")} · ${stamp(m.as_of)}</p>`).join("")}
      </details>
    </article>`).join("") || "<p>No jobs yet.</p>"}</section>
    ${analytics()}
    <section class="panel full"><h2>Event log</h2>
      ${state.events.map(e => `<div class="event">
        <time>${stamp(e.time)}</time><b>${esc(label(e.kind))}</b><span>${short(e.job)}</span>
        <code>${esc(typeof e.detail === "string" ? e.detail : JSON.stringify(e.detail))}</code>
      </div>`).join("") || "<p>No recent events.</p>"}
    </section>`;
}

const kinds = ["portrait", "badge", "shirt", "stadium", "icon", "decoration"];

function poseButton(row, player, club, season, facing) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = `Copy pose prompt · ${facing === "right" ? "home" : "away"}`;
  const description = `${player}, ${club}, ${season}, facing ${facing}`;
  button.setAttribute("aria-label", `${button.textContent} for ${description}`);
  button.addEventListener("click", async () => {
    const prompt = `Draw one original retro 16-bit football sprite of ${player} for ${club}, ${season}. ` +
      "Use the approved reference for likeness and kit colours. Show the upper torso in three-quarter profile " +
      `looking to the viewer's ${facing}, jaw set, shoulders angled forward as if meeting a rival's gaze. ` +
      "Keep the hairstyle and both shoulders inside the canvas. Use a deep navy outline, visible square pixels, " +
      "stepped skin and fabric shadows, and a narrow stadium rim light. Isolate the player on a transparent PNG. " +
      "Leave room around the silhouette for cropping. No other people, lettering, kit numbers, sponsor marks, " +
      "logos, scenery, statistics or watermark.";
    row.querySelector("textarea")?.remove();
    try {
      await navigator.clipboard.writeText(prompt);
      flash(`Pose prompt copied for ${description}.`);
    } catch {
      const field = document.createElement("textarea");
      field.readOnly = true;
      field.setAttribute("aria-label", `Pose prompt for ${description}`);
      field.value = prompt;
      row.append(field);
      field.focus();
      field.select();
      flash("Pose prompt selected. Use your device’s copy command.");
    }
  });
  row.append(button);
}

function coverage() {
  const candidates = new Map();
  for (const job of state.jobs.filter(j => !readOnly.has(j.state))) {
    for (const match of job.matches) {
      for (const team of [match.home, match.away]) {
        for (const p of team.candidates || []) {
          if (team.team_code !== p.team_code) continue;
          const key = `${match.season}-${team.team_code}-${p.code}-${p.position}`;
          if (!candidates.has(key)) candidates.set(key, {match, team, p, directions:new Set()});
          candidates.get(key).directions.add(team === match.home ? "right" : "left");
        }
      }
    }
  }
  const covered = [], missing = [], mismatched = [];
  for (const {match, team, p, directions} of candidates.values()) {
    const portraits = state.assets.filter(a => a.kind === "portrait" && a.player_code === p.code &&
      a.status === "verified" && a.season === match.season);
    const text = `${p.name} (#${p.code}) · ${team.name} (#${team.team_code}) · ${match.season}`;
    const correct = a => a.team_code === team.team_code && a.position === p.position;
    if (portraits.some(correct)) covered.push({text});
    else missing.push({text, player:p.name, club:team.name, season:match.season, directions});
    if (portraits.some(a => !correct(a))) mismatched.push({text});
  }
  const panel = $("coverage");
  const summary = document.createElement("summary");
  summary.textContent = `Verified portraits · ${covered.length} / ${candidates.size} upcoming candidates · ` +
    `${missing.length} missing · ${mismatched.length} club or position conflicts`;
  panel.replaceChildren(summary);
  for (const [header, rows] of [["Missing",missing],["Conflicting assignments",mismatched],["Verified",covered]]) {
    if (!rows.length) continue;
    const title = document.createElement("h3");
    title.textContent = header;
    panel.append(title);
    if (rows === missing) {
      const help = document.createElement("p");
      help.textContent = "Copy an English art prompt for manual use. Home players face right and away players face left. Upload and review the artwork separately.";
      panel.append(help);
    }
    const list = document.createElement("ul");
    for (const item of rows) {
      const row = document.createElement("li");
      row.textContent = item.text;
      for (const facing of item.directions || []) poseButton(row, item.player, item.club, item.season, facing);
      list.append(row);
    }
    panel.append(list);
  }
}

function assets() {
  return `<section class="panel full">
    <div class="toolbar"><h2>${icon("Assets")}Asset library</h2>
      <div class="controls">${select("kindFilter", kinds, assetFilter, "Filter by kind", "All assets")}
        <button class="primary" data-do="add">Upload PNG</button></div>
    </div><details class="coverage" id="coverage"></details>
    ${state.assets.some(a => a.status === "sample") ? `<p>Samples are for historical demos only.
      For publishing, upload artwork you have rights to use and verify the new version.</p>` : ""}
    <div class="library">${state.assets.filter(a => !assetFilter || a.kind === assetFilter).map(a => {
      const url = imageUrl(a.url);
      return `<article>
        ${url ? `<a href="${url}" target="_blank" rel="noopener"><img loading="lazy" alt="${esc(a.name || a.kind)}" src="${url}"></a>` : ""}
        <div><strong>${esc(a.name || label(a.kind))}</strong> ${pill(a.status)}</div>
        ${a.kind === "portrait" ? `<div>${pill(a.pose || "front")}
          ${a.pose === "duel" ? `<span class="pill">Faces ${esc(a.facing)}</span>` : ""}</div>` : ""}
        <small>${esc(a.season)} · Club ${esc(a.team_code)} · ${esc(a.kind)} · v${esc(a.version)}</small>
        <details><summary>Details</summary>
          <p>${a.player_code ? `Player ${esc(a.player_code)} · ${esc(a.position)} · ` : ""}Kit ${esc(a.kit)}
          <br>Source · ${esc(a.source)}<br>Rights · ${esc(a.rights)}<br>Verified · ${stamp(a.verified_at)}</p>
        </details>
        <div class="controls">
          <button data-do="add" data-id="${esc(a.id)}">${a.status === "sample" ? "New version" : "Replace"}</button>
          ${a.status === "pending" ? `<button data-do="verify" data-id="${esc(a.id)}">Verify</button>` : ""}
          ${["pending","verified"].includes(a.status) ? `<button data-do="retire" class="danger" data-id="${esc(a.id)}">Retire</button>` : ""}
        </div>
      </article>`;
    }).join("") || "<p>No assets in this selection.</p>"}</div>
  </section>`;
}

function upload(a = {}) {
  const input = (name, text, attributes = "") => `<label>${text}<input required name="${name}" ${attributes}
    maxlength="512" value="${esc(a[name])}"></label>`;
  $("upload").innerHTML = `<form id="register">
    <div class="toolbar"><h2 id="upload-title">Upload artwork</h2>
      <button type="button" data-do="cancel" aria-label="Cancel">${icon("close")}</button>
    </div>
    <p>Static PNG up to 8 MB and 8 megapixels. Each upload creates a new version for review.</p>
    <input type="file" required accept="image/png" name="file" aria-label="PNG artwork">
    <div class="row">
      <label>Kind${select("kind", kinds, a.kind || "portrait", "Kind")}</label>
      <label>Kit${select("kit", ["home","away","gk","any"], a.kit || "home", "Kit")}</label>
    </div>
    <div class="row">
      ${input("season", "Season", 'pattern="[0-9]{4}-[0-9]{2}" placeholder="2026-27"')}
      ${input("team_code", "Permanent club code", 'type="number" min="1"')}
    </div>
    <fieldset id="portrait"><div class="row">
      ${input("player_code", "Permanent player code", 'type="number" min="1"')}
      <label>Position${select("position", ["GK","DEF","MID","FWD"], a.position || "", "Position", "Choose")}</label>
    </div><div class="row">
      <label>Pose${select("pose", ["front","duel"], a.pose || "front", "Pose")}</label>
      <label id="portrait-facing">Facing in image${select("facing", ["left","right"], a.facing || "", "Facing in image", "Choose")}</label>
    </div></fieldset>
    ${input("name", "Name")}
    <label>Source<input name="source" maxlength="512" required></label>
    <label>Usage rights<input name="rights" maxlength="512" required></label>
    <button type="submit" class="primary">Upload for review</button>
    <p id="upload-error" role="alert" class="danger"></p>
  </form>`;
  updatePortrait();
  $("upload").showModal();
}

function updatePortrait() {
  const form = $("register");
  const portrait = form.elements.kind.value === "portrait";
  $("portrait").disabled = $("portrait").hidden = !portrait;
  form.elements.position.required = portrait;
  const duel = portrait && form.elements.pose.value === "duel";
  $("portrait-facing").hidden = form.elements.facing.disabled = !duel;
  form.elements.facing.required = duel;
}

function controls() {
  $("mode").textContent = [
    state.demo && "Historical demo", label(state.mode), !state.enabled && state.mode !== "DRY_RUN" && "Disabled",
    state.paused && "Paused", state.stop && !state.demo && "Environment stop"
  ].filter(Boolean).join(" · ");
  $("stop").disabled = pausing;
  $("stop").dataset.do = state.paused ? "resume" : "pause";
  $("stop").innerHTML = state.paused ? icon("resume") + "Resume" : icon("pause") + "Emergency Pause";
}

function revealSelection() {
  const active = document.querySelector(".match[aria-current=true]");
  if (!active) return;
  const list = active.parentElement;
  const box = active.getBoundingClientRect();
  const visible = list.getBoundingClientRect();
  if (box.top < visible.top || box.bottom > visible.bottom) {
    const space = Math.max(0, visible.height - box.height);
    list.scrollTop += box.top - visible.top - space / 2;
  }
}

function render() {
  controls();
  $("health").hidden = !state.error;
  $("health").textContent = state.error ? "Last worker run failed · " + label(state.error) + ". Check the event log before approval." : "";
  $("tabs").innerHTML = tabs.map(name => `<button data-do="tab" data-id="${name}"
    aria-current="${name === tab ? "page" : "false"}">${icon(name)}${name}</button>`).join("");
  $("screen").innerHTML = ({Queue: workspace, Calendar: calendar, History: history, Assets: assets})[tab]();
  if (tab === "Assets") coverage();
  revealSelection();
  $("sync").textContent = `All times Bangkok · ${state.demo ? "Demo clock" : "Last refreshed"} · ${stamp(state.now)}`;
  updateEditor();
  if (state.last_tick) $("sync").textContent += " · Worker " + stamp(state.last_tick);
}

function updateEditor() {
  if (!$("caption")) return;
  $("count").textContent = Array.from($("caption").value).length.toLocaleString("en");
  $("save").hidden = $("caption").value === current().caption;
  if ($("approve")) $("approve").disabled = $("approve").dataset.allowed !== "true" || dirty();
  for (const item of document.querySelectorAll(".choices")) {
    const lead = item.querySelector("select[name^=insight-]");
    item.querySelector(".lead").textContent = lead.value ? lead.selectedOptions[0].textContent : "";
  }
}

function flash(text) {
  clearTimeout(flashTimer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  flashTimer = setTimeout(() => { $("toast").hidden = true; }, 4000);
}

function problem(error) {
  const target = $("upload").open ? $("upload-error") : "notice";
  $(target).textContent = error.message || "Could not complete the request. Refresh and check the job status.";
  $(target).hidden = false;
  $(target).scrollIntoView({block: "nearest"});
}

async function request(path, data) {
  const response = await fetch(path, {
    cache: "no-store", credentials: "same-origin", redirect: "error", signal: AbortSignal.timeout(60000),
    ...(data ? {method: "POST", headers: {"Content-Type": "application/json", "X-Studio":"1"},
      body: JSON.stringify(data)} : {})
  });
  if (response.status === 401) {
    location.reload();
    throw new Error("Sign in again.");
  }
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("No status received. Refresh before retrying.");
  }
  const result = await response.json();
  if (!response.ok || result.error || (data && !result.ok)) {
    throw new Error(result.error ? label(result.error) : "Request failed. Refresh and check the current status.");
  }
  return result;
}

// Pause must remain available during a slow regeneration and preserve any unsaved copy.
async function pause() {
  if (pausing) return;
  pausing = true;
  controls();
  try {
    await request("/api/action", {action:"pause"});
    pauseRevision++;
    state.paused = true;
    flash("Operator pause applied.");
  } catch {
    problem(new Error("Pause could not be confirmed. Check the service or set the environment stop immediately."));
  } finally {
    pausing = false;
    controls();
  }
}

async function sync(action, payload = {}) {
  if (busy) return;
  busy = true;
  $("screen").inert = true;
  $("screen").setAttribute("aria-busy", "true");
  $("notice").hidden = true;
  const listY = document.querySelector(".match-list")?.scrollTop;
  let saved = false;
  try {
    if (action) {
      const job = current();
      const bound = ["edit", "regenerate", "approve", "reject", "reschedule", "exclude", "reopen"].includes(action);
      await request("/api/action", {action, ...(bound ? {job:job.id, version:job.version} : {}), ...payload});
      saved = true;
      if (action === "upload") $("upload").close();
      if (bound) statusFilter = "";
    }
    const revision = pauseRevision;
    state = await request("/api/state");
    if (revision !== pauseRevision) state.paused = true;
    render();
    const list = document.querySelector(".match-list");
    if (list && listY !== undefined) list.scrollTop = listY;
    if (saved) flash(action === "approve" ? "Version approved for the scheduled time." : "Changes saved.");
  } catch (error) {
    problem(saved ? new Error("Changes saved. Refresh to load the new version.") : error);
  } finally {
    $("screen").inert = false;
    $("screen").setAttribute("aria-busy", "false");
    busy = false;
  }
}

function selectedOptions() {
  const values = new Map(Array.from(document.querySelectorAll("#options select"), s => [s.name, s.value]));
  const options = {theme:values.get("theme"), layout:values.get("layout"), style:values.get("style"),
    players:{}, insights:{}};
  for (const m of current().matches) {
    for (const side of ["home","away"]) {
      const key = `${m.fixture}-${side}`;
      if (values.get(key)) options.players[key] = Number(values.get(key));
    }
    const insight = values.get(`insight-${m.fixture}`);
    if (insight) options.insights[m.fixture] = insight;
  }
  return options;
}

function click(action, id) {
  const job = current();
  switch (action) {
    case "pause": return pause();
    case "resume":
      if (discard() && confirm("Release the operator pause for all series? Other publishing controls remain in force.")) return sync(action);
      return;
    case "logout":
      if (discard()) {
        window.removeEventListener("beforeunload", protectDraft);
        $("logout").submit();
      }
      return;
    case "refresh":
      if (discard()) return sync();
      return;
    case "tab":
      if (!discard() || !tabs.includes(id)) return;
      tab = id;
      break;
    case "open":
      if (!discard()) return;
      if (tab !== "Queue") statusFilter = "";
      tab = "Queue";
      selected = id;
      page = 0;
      break;
    case "next":
    case "prev":
      page = (page + job.images.length + (action === "next" ? 1 : -1)) % job.images.length;
      document.querySelector(".preview").outerHTML = preview(job);
      document.querySelector(`[data-do="${action}"]`).focus({preventScroll:true});
      return;
    case "copy":
      if (!navigator.clipboard) {
        $("caption").select();
        return flash("Caption selected. Use your device’s copy command.");
      }
      return navigator.clipboard.writeText($("caption").value).then(() => flash("Caption copied."), () => {
        $("caption").select();
        flash("Caption selected. Use your device’s copy command.");
      });
    case "approve":
      if (!dirty() && confirm(`Approve ${groupTitle(job)} for ${stamp(job.due)} ICT?${state.demo || state.mode === "DRY_RUN" ? " Live publishing is off." : ""}`))
        return sync(action);
      return;
    case "edit":
      if (Array.from(document.querySelectorAll("#options select")).some(s => s.value !== s.dataset.initial) &&
          !confirm("Save the caption and discard unsaved layout and player selections?")) return;
      return sync(action, {caption:$("caption").value});
    case "regenerate":
      if (confirm("Rebuild graphics and caption? This replaces manual edits and clears approval."))
        return sync(action, {options:selectedOptions()});
      return;
    case "reject":
      if (confirm("Reject this post and exclude all its fixtures from the queue?")) return sync(action);
      return;
    case "reopen":
      if (job?.state === "failed" && confirm("Confirm this post was never delivered. Reopen for review on the next worker run? If the publish time has passed, reschedule before approval.")) return sync(action);
      return;
    case "exclude":
      if (confirm(`Exclude fixture ${id} and supersede this version? Other fixtures will be regrouped.`))
        return sync(action, {fixture:Number(id)});
      return;
    case "reschedule":
      if ($("due").reportValidity() && discard() && confirm("Change the publish time and clear approval?"))
        return sync(action, {due:new Date($("due").value + "+07:00").toISOString()});
      return;
    case "back":
    case "forward":
      calendarDate = datePlus(calendarDate || dateKey(state.now), action === "back" ? -days : days);
      break;
    case "today":
      calendarDate = dateKey(state.now);
      break;
    case "add":
      return upload(state.assets.find(a => a.id === id));
    case "cancel":
      return $("upload").close();
    case "verify":
      if (confirm("Confirm the season, club, identity, kit and rights for live use?")) return sync(action, {asset:id});
      return;
    case "retire":
      if (confirm("Retire this asset version from future use?")) return sync(action, {asset:id});
      return;
    default: return;
  }
  const listY = document.querySelector(".match-list")?.scrollTop;
  render();
  if (action === "open") {
    if (listY !== undefined) document.querySelector(".match-list").scrollTop = listY;
    if (matchMedia("(max-width: 760px)").matches) document.querySelector(".preview").scrollIntoView();
  }
}

document.addEventListener("click", event => {
  const target = event.target.closest("button[data-do]");
  if (!target || (busy && target.dataset.do !== "pause")) return;
  $("notice").hidden = true;
  click(target.dataset.do, target.dataset.id);
});

document.addEventListener("input", event => {
  if (event.target.id === "caption" || event.target.closest("#options")) updateEditor();
});

document.addEventListener("change", event => {
  const field = event.target;
  if (busy) return;
  if (field.closest("#options")) {
    if (field.name === "layout" && field.value === "poster" && current().matches.length === 1) $("featured").open = true;
    return updateEditor();
  }
  if (field.id === "start") calendarDate = field.value || dateKey(state.now);
  else if (field.name === "range") days = Number(field.value);
  else if (field.name === "filter") {
    if (!discard()) {
      field.value = statusFilter;
      return;
    }
    statusFilter = field.value;
  } else if (field.name === "kindFilter") assetFilter = field.value;
  else if (field.name === "kind" || field.name === "pose") return updatePortrait();
  else return;
  render();
});

$("upload").addEventListener("submit", event => {
  event.preventDefault();
  if (busy) return;
  const data = new FormData(event.target);
  const file = data.get("file");
  if (!file.size || file.size > 8000000 || file.type !== "image/png") {
    return problem(new Error("Select a PNG up to 8 MB."));
  }
  const reader = new FileReader();
  reader.onerror = () => problem(new Error("Cannot read file."));
  reader.onload = () => {
    if (!$("upload").open || event.target !== $("register")) return;
    data.delete("file");
    sync("upload", {...Object.fromEntries(data), team_code:Number(data.get("team_code")),
      player_code:data.has("player_code") ? Number(data.get("player_code")) : null,
      position:data.get("position") || "", png:reader.result.split(",")[1]});
  };
  reader.readAsDataURL(file);
});

function protectDraft(event) {
  if (dirty()) event.preventDefault();
}
window.addEventListener("beforeunload", protectDraft);
window.addEventListener("resize", revealSelection);
window.addEventListener("pageshow", event => {
  if (event.persisted) location.reload();
});
sync();

