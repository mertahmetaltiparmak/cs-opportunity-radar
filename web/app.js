const CATEGORY_META = {
  hackathon: { label: "Hackathon", color: "var(--info)" },
  competition: { label: "Yarışma & CTF", color: "var(--purple)" },
  bootcamp_training: { label: "Bootcamp & Eğitim", color: "var(--ok)" },
  fellowship_workshop: { label: "Açık Kaynak", color: "var(--warn)" },
  internship_program: { label: "Staj & Mentorluk", color: "var(--muted)" },
};

const LOCATION_LABELS = {
  online: "Online",
  onsite: "Yüz Yüze",
  hybrid: "Hibrit",
};

const INTEGRATION_LABELS = {
  gemini_llm: "Gemini Flash",
  tavily_search: "Tavily Search",
  serper_search: "Serper Search",
  jina_reader: "Jina Reader",
  kaggle_api: "Kaggle API",
  supabase_sync: "Supabase",
  telegram_bot: "Telegram Bot",
};

const ICONS = {
  bookmark: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>`,
  check: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="20 6 9 17 4 12"/></svg>`,
  arrowUpRight: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><line x1="7" y1="17" x2="17" y2="7"/><polyline points="7 7 17 7 17 17"/></svg>`,
  sun: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32l1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32l1.41-1.41"/></svg>`,
  moon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`,
};

const LOCAL_TRACKING_KEY = "radar_visitor_tracking_v1";

const state = {
  staticMode: false,
  staticItems: [],
  staticMeta: {},
  tracking: "all",
  category: "all",
  location: "all",
  tag: "",
  query: "",
  view: "cards",
  items: [],
  allVisibleItems: [],
  activeDrawerId: null,
  integrations: {},
};

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function getLocalTrackingMap() {
  try {
    return JSON.parse(localStorage.getItem(LOCAL_TRACKING_KEY) || "{}");
  } catch {
    return {};
  }
}

function saveLocalTrackingMap(map) {
  localStorage.setItem(LOCAL_TRACKING_KEY, JSON.stringify(map));
}

function computeDaysLeft(deadlineIso) {
  if (!deadlineIso) return null;
  const parts = String(deadlineIso).split("-").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
  const target = new Date(parts[0], parts[1] - 1, parts[2]);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((target - today) / (1000 * 60 * 60 * 24));
}

function buildSingleIcsBlobUrl(opp) {
  const targetDate = opp.deadline || opp.event_date;
  if (!targetDate) return null;
  const yyyymmdd = String(targetDate).replaceAll("-", "");
  const d = new Date(
    Number(yyyymmdd.slice(0, 4)),
    Number(yyyymmdd.slice(4, 6)) - 1,
    Number(yyyymmdd.slice(6, 8)) + 1
  );
  const nextDay = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}`;
  const esc = (s) =>
    String(s || "")
      .replaceAll("\\", "\\\\")
      .replaceAll("\n", "\\n")
      .replaceAll(";", "\\;")
      .replaceAll(",", "\\,");

  const ics = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//CS Opportunity Radar//TR//EN",
    "BEGIN:VEVENT",
    `UID:opp-${opp.id}@cs-opportunity-radar`,
    `DTSTART;VALUE=DATE:${yyyymmdd}`,
    `DTEND;VALUE=DATE:${nextDay}`,
    `SUMMARY:${esc((opp.deadline ? "[Son Başvuru] " : "[Etkinlik] ") + opp.title)}`,
    `DESCRIPTION:${esc(opp.summary + "\nLink: " + opp.primary_url)}`,
    `URL:${opp.primary_url}`,
    "BEGIN:VALARM",
    "ACTION:DISPLAY",
    "DESCRIPTION:Son başvuru için son 24 saat!",
    "TRIGGER:-P1D",
    "END:VALARM",
    "END:VEVENT",
    "END:VCALENDAR",
  ].join("\r\n");

  return URL.createObjectURL(new Blob([ics], { type: "text/calendar;charset=utf-8" }));
}

function applyTheme(theme) {
  const next = theme === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("radar_theme", next);
  const btn = document.getElementById("btnThemeToggle");
  if (btn) {
    btn.innerHTML = next === "dark" ? ICONS.sun : ICONS.moon;
    btn.title = next === "dark" ? "Açık tema" : "Koyu tema";
  }
}

function renderDeadlineBadge(opp) {
  if (opp.days_left === null || opp.days_left === undefined) {
    return `<span class="micro-badge"><span class="dot dot-muted"></span>Sürekli</span>`;
  }
  if (opp.days_left <= 3) {
    return `<span class="micro-badge"><span class="dot dot-danger"></span>Son ${opp.days_left} gün</span>`;
  }
  if (opp.days_left <= 10) {
    return `<span class="micro-badge"><span class="dot dot-warn"></span>Son ${opp.days_left} gün</span>`;
  }
  return `<span class="micro-badge"><span class="dot dot-ok"></span>${opp.days_left} gün · ${escapeHtml(opp.deadline)}</span>`;
}

function renderLinkBadge(opp) {
  if (opp.link_status === "verified") {
    return `<span class="micro-badge"><span class="dot dot-ok"></span>HTTP 200</span>`;
  }
  if (opp.link_status === "protected") {
    return `<span class="micro-badge"><span class="dot dot-warn"></span>WAF Korumalı</span>`;
  }
  if (opp.link_status === "dead") {
    return `<span class="micro-badge"><span class="dot dot-danger"></span>404</span>`;
  }
  return `<span class="micro-badge"><span class="dot dot-muted"></span>Bekliyor</span>`;
}

function renderCategoryBar(byCategory) {
  const bar = document.getElementById("categoryBar");
  const legend = document.getElementById("categoryLegend");
  const entries = Object.entries(byCategory || {}).filter(([, count]) => count > 0);
  const total = entries.reduce((sum, [, count]) => sum + count, 0);

  if (!total) {
    bar.innerHTML = "";
    legend.innerHTML = "";
    return;
  }

  bar.innerHTML = entries
    .map(([cat, count]) => {
      const meta = CATEGORY_META[cat] || { label: cat, color: "var(--muted)" };
      const pct = ((count / total) * 100).toFixed(1);
      return `<div class="bar-seg" style="width:${pct}%;background:${meta.color};" title="${escapeHtml(meta.label)}: ${count}"></div>`;
    })
    .join("");

  legend.innerHTML = entries
    .map(([cat, count]) => {
      const meta = CATEGORY_META[cat] || { label: cat, color: "var(--muted)" };
      return `<span class="legend-item"><span class="dot" style="background:${meta.color};"></span>${escapeHtml(meta.label)} (${count})</span>`;
    })
    .join("");
}

function renderTagChips(items) {
  const counts = new Map();
  for (const opp of items) {
    for (const tag of opp.tech_tags || []) {
      counts.set(tag, (counts.get(tag) || 0) + 1);
    }
  }
  const topTags = [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 12)
    .map(([tag]) => tag);

  const container = document.getElementById("tagChips");
  container.innerHTML = "";
  for (const tag of topTags) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `tag-chip ${state.tag === tag ? "active" : ""}`;
    btn.textContent = tag;
    btn.addEventListener("click", () => {
      state.tag = state.tag === tag ? "" : tag;
      loadOpportunities();
    });
    container.appendChild(btn);
  }
}

function renderCards(items) {
  const grid = document.getElementById("cardsGrid");
  grid.innerHTML = items
    .map((opp) => {
      const catMeta = CATEGORY_META[opp.category] || { label: opp.category };
      const locLabel = LOCATION_LABELS[opp.location_type] || opp.location_type;
      const locText = opp.city ? `${locLabel} · ${opp.city}` : locLabel;
      const tagsHtml = (opp.tech_tags || [])
        .slice(0, 4)
        .map((t) => `<span class="tech-tag">${escapeHtml(t)}</span>`)
        .join("");
      const savedActive = opp.user_status === "saved" ? "active" : "";
      const appliedActive = opp.user_status === "applied" ? "active" : "";

      return `
        <article class="opp-card" data-id="${opp.id}">
          <div class="card-top">
            <span class="micro-badge cat">${escapeHtml(catMeta.label)}</span>
            ${renderDeadlineBadge(opp)}
          </div>
          <h3 class="card-title">${escapeHtml(opp.title)}</h3>
          <div class="card-meta">
            <span>${escapeHtml(opp.organizer)}</span>
            <span>·</span>
            <span>${escapeHtml(locText)}</span>
          </div>
          <p class="card-summary">${escapeHtml(opp.summary)}</p>
          <div class="card-tags">${tagsHtml}</div>
          <div class="card-footer">
            ${renderLinkBadge(opp)}
            <div class="quick-actions">
              <button class="icon-btn ${savedActive}" data-action="toggle-save" data-id="${opp.id}" type="button" title="Kaydet">${ICONS.bookmark}</button>
              <button class="icon-btn ${appliedActive}" data-action="toggle-apply" data-id="${opp.id}" type="button" title="Başvurdum">${ICONS.check}</button>
              <a class="icon-btn" href="${escapeHtml(opp.primary_url)}" target="_blank" rel="noopener" data-stop-drawer="true" title="Siteyi aç">${ICONS.arrowUpRight}</a>
            </div>
          </div>
        </article>
      `;
    })
    .join("");
}

function renderTable(items) {
  const tbody = document.getElementById("tableBody");
  tbody.innerHTML = items
    .map((opp) => {
      const catMeta = CATEGORY_META[opp.category] || { label: opp.category };
      const locLabel = LOCATION_LABELS[opp.location_type] || opp.location_type;
      const savedActive = opp.user_status === "saved" ? "active" : "";
      const appliedActive = opp.user_status === "applied" ? "active" : "";

      return `
        <tr data-id="${opp.id}">
          <td>
            <div class="table-title">${escapeHtml(opp.title)}</div>
            <div class="table-sub">${escapeHtml(opp.organizer)}</div>
          </td>
          <td><span class="micro-badge cat">${escapeHtml(catMeta.label)}</span></td>
          <td>${renderDeadlineBadge(opp)}</td>
          <td>${escapeHtml(opp.city ? `${locLabel} (${opp.city})` : locLabel)}</td>
          <td>${renderLinkBadge(opp)}</td>
          <td style="text-align:right;">
            <div class="quick-actions">
              <button class="icon-btn ${savedActive}" data-action="toggle-save" data-id="${opp.id}" type="button" title="Kaydet">${ICONS.bookmark}</button>
              <button class="icon-btn ${appliedActive}" data-action="toggle-apply" data-id="${opp.id}" type="button" title="Başvurdum">${ICONS.check}</button>
              <a class="icon-btn" href="${escapeHtml(opp.primary_url)}" target="_blank" rel="noopener" data-stop-drawer="true" title="Siteyi aç">${ICONS.arrowUpRight}</a>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

function renderCurrentView() {
  const grid = document.getElementById("cardsGrid");
  const tableWrap = document.getElementById("tableWrap");
  const empty = document.getElementById("emptyState");

  if (!state.items.length) {
    grid.hidden = true;
    tableWrap.hidden = true;
    empty.hidden = false;
    return;
  }

  empty.hidden = true;
  if (state.view === "table") {
    grid.hidden = true;
    tableWrap.hidden = false;
    renderTable(state.items);
  } else {
    tableWrap.hidden = true;
    grid.hidden = false;
    renderCards(state.items);
  }
}

function openDrawer(oppId) {
  const opp = state.items.find((x) => x.id === oppId);
  if (!opp) return;
  state.activeDrawerId = oppId;

  const catMeta = CATEGORY_META[opp.category] || { label: opp.category };
  const locLabel = LOCATION_LABELS[opp.location_type] || opp.location_type;
  const locText = opp.city ? `${locLabel} · ${opp.city}` : locLabel;

  document.getElementById("drawerBadges").innerHTML = `
    <span class="micro-badge cat">${escapeHtml(catMeta.label)}</span>
    ${renderDeadlineBadge(opp)}
    ${renderLinkBadge(opp)}
  `;

  const sourcesHtml = (opp.source_urls || [])
    .map((u) => `<li><a href="${escapeHtml(u)}" target="_blank" rel="noopener">${escapeHtml(u)}</a></li>`)
    .join("");
  const tagsHtml = (opp.tech_tags || [])
    .map((t) => `<span class="tech-tag">${escapeHtml(t)}</span>`)
    .join("");

  const trackingOptions = [
    ["none", "Takip Yok"],
    ["saved", "Kaydettim"],
    ["applied", "Başvurdum"],
    ["hidden", "Gizle"],
  ]
    .map(
      ([val, label]) =>
        `<button type="button" class="btn ${opp.user_status === val ? "btn-primary" : "btn-outline"}" data-drawer-status="${val}">${label}</button>`
    )
    .join("");

  const gcalHtml = opp.google_calendar_url
    ? `<a class="btn btn-outline" href="${escapeHtml(opp.google_calendar_url)}" target="_blank" rel="noopener">Google Takvim</a>`
    : "";

  const icsHref = state.staticMode
    ? buildSingleIcsBlobUrl(opp) || "./data/calendar.ics"
    : `./api/opportunities/${opp.id}/calendar.ics`;

  document.getElementById("drawerBody").innerHTML = `
    <h2 class="drawer-title">${escapeHtml(opp.title)}</h2>
    <div class="card-meta">
      <span>${escapeHtml(opp.organizer)}</span>
      <span>·</span>
      <span>${escapeHtml(locText)}</span>
    </div>
    <p style="margin:0;font-size:13.5px;">${escapeHtml(opp.summary)}</p>
    ${opp.prize_or_benefit ? `<div class="drawer-box"><strong>Ödül / Fayda:</strong> ${escapeHtml(opp.prize_or_benefit)}</div>` : ""}
    <div class="card-tags">${tagsHtml}</div>

    <div class="drawer-actions">
      <a class="btn btn-primary" href="${escapeHtml(opp.primary_url)}" target="_blank" rel="noopener">Başvuru Sayfası ${ICONS.arrowUpRight}</a>
      ${gcalHtml}
      <a class="btn btn-outline" href="${escapeHtml(icsHref)}" download="firsat-${opp.id}.ics">.ics İndir</a>
    </div>

    <div class="drawer-box">
      <strong>Kişisel Başvuru Durumu ${state.staticMode ? "(Tarayıcıda Saklanır)" : ""}</strong>
      <div class="tracking-pills">${trackingOptions}</div>
      <textarea id="drawerNoteInput" class="note-area" placeholder="Takım arkadaşı, proje fikri veya mülakat notu ekle...">${escapeHtml(opp.user_note || "")}</textarea>
      <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;">
        <span id="drawerSaveMsg" style="font-size:12px;color:var(--ok);"></span>
        <button id="btnSaveNote" class="btn btn-outline" type="button">Notu Kaydet</button>
      </div>
    </div>

    <div class="drawer-box">
      <strong>Doğrulanmış Kaynaklar (${(opp.source_urls || []).length})</strong>
      ${opp.last_checked_at ? `<div style="font-size:11.5px;color:var(--muted);margin-top:2px;">Son kontrol: ${escapeHtml(opp.last_checked_at.slice(0, 16).replace("T", " "))}</div>` : ""}
      <ul class="source-list">${sourcesHtml}</ul>
    </div>
  `;

  document.getElementById("drawerBackdrop").hidden = false;
  const drawer = document.getElementById("detailDrawer");
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
}

function closeDrawer() {
  state.activeDrawerId = null;
  document.getElementById("drawerBackdrop").hidden = true;
  const drawer = document.getElementById("detailDrawer");
  drawer.classList.remove("open");
  drawer.setAttribute("aria-hidden", "true");
}

function getHydratedStaticItems() {
  const localMap = getLocalTrackingMap();
  return state.staticItems
    .map((item) => {
      const saved = localMap[String(item.id)] || {};
      const daysLeft = computeDaysLeft(item.deadline);
      return {
        ...item,
        days_left: daysLeft,
        user_status: saved.user_status || "none",
        user_note: saved.user_note || "",
      };
    })
    .filter((item) => item.days_left === null || item.days_left >= 0);
}

async function updateTracking(oppId, payload) {
  if (state.staticMode) {
    const map = getLocalTrackingMap();
    const key = String(oppId);
    const current = map[key] || { user_status: "none", user_note: "" };
    map[key] = {
      user_status: payload.user_status !== undefined ? payload.user_status : current.user_status,
      user_note: payload.user_note !== undefined ? payload.user_note : current.user_note,
    };
    saveLocalTrackingMap(map);
    await Promise.all([loadStats(), loadOpportunities()]);
    if (state.activeDrawerId === oppId) {
      const refreshed = state.items.find((x) => x.id === oppId);
      if (refreshed) openDrawer(oppId);
      else closeDrawer();
    }
    return map[key];
  }

  const res = await fetch(`./api/opportunities/${oppId}/tracking`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) return null;
  const data = await res.json();
  await Promise.all([loadStats(), loadOpportunities()]);
  if (state.activeDrawerId === oppId) {
    const refreshed = state.items.find((x) => x.id === oppId);
    if (refreshed) openDrawer(oppId);
    else closeDrawer();
  }
  return data.item;
}

function applyStatsToDom(stats) {
  document.getElementById("statActive").textContent = stats.active_count ?? 0;
  document.getElementById("statVerified").textContent = stats.verified_links_count ?? 0;
  document.getElementById("statSaved").textContent = stats.saved_count ?? 0;
  document.getElementById("statApplied").textContent = stats.applied_count ?? 0;

  document.getElementById("countAll").textContent = stats.active_count ?? 0;
  document.getElementById("countSaved").textContent = stats.saved_count ?? 0;
  document.getElementById("countApplied").textContent = stats.applied_count ?? 0;
  document.getElementById("countHidden").textContent = stats.hidden_count ?? 0;
  document.getElementById("todayLabel").textContent = state.staticMode
    ? `GitHub Pages · ${stats.today_istanbul}`
    : `TSİ · ${stats.today_istanbul}`;

  renderCategoryBar(stats.by_category);

  const grid = document.getElementById("modalIntegrationGrid");
  grid.innerHTML = Object.entries(INTEGRATION_LABELS)
    .map(([key, label]) => {
      const on = Boolean(state.integrations[key]);
      return `
        <div class="int-card">
          <span>${escapeHtml(label)}</span>
          <span class="micro-badge"><span class="dot ${on ? "dot-ok" : "dot-muted"}"></span>${on ? "Aktif" : "Pasif"}</span>
        </div>
      `;
    })
    .join("");
}

async function loadStats() {
  if (state.staticMode) {
    const hydrated = getHydratedStaticItems();
    const byCat = {};
    let verified = 0;
    let saved = 0;
    let applied = 0;
    let hidden = 0;
    let visible = 0;

    for (const item of hydrated) {
      if (item.user_status === "saved") saved++;
      else if (item.user_status === "applied") applied++;
      else if (item.user_status === "hidden") hidden++;

      if (item.user_status !== "hidden") {
        visible++;
        byCat[item.category] = (byCat[item.category] || 0) + 1;
        if (item.link_status === "verified" || item.link_status === "protected") verified++;
      }
    }

    applyStatsToDom({
      active_count: visible,
      verified_links_count: verified,
      saved_count: saved,
      applied_count: applied,
      hidden_count: hidden,
      by_category: byCat,
      today_istanbul: state.staticMeta.today_istanbul || new Date().toISOString().slice(0, 10),
    });
    return;
  }

  const res = await fetch("./api/stats");
  const stats = await res.json();
  state.integrations = stats.integrations || {};
  applyStatsToDom(stats);
}

async function loadOpportunities() {
  let items = [];
  if (state.staticMode) {
    const hydrated = getHydratedStaticItems();
    items = hydrated.filter((item) => {
      if (["saved", "applied", "hidden"].includes(state.tracking)) {
        if (item.user_status !== state.tracking) return false;
      } else {
        if (item.user_status === "hidden") return false;
      }
      if (state.tracking === "urgent") {
        if (item.days_left === null || item.days_left > 7) return false;
      }
      if (state.category !== "all" && item.category !== state.category) return false;
      if (state.location !== "all" && item.location_type !== state.location) return false;
      if (state.tag && !(item.tech_tags || []).some((t) => t.toLowerCase() === state.tag.toLowerCase())) {
        return false;
      }
      if (state.query.trim()) {
        const q = state.query.trim().toLowerCase();
        const hit =
          item.title.toLowerCase().includes(q) ||
          item.summary.toLowerCase().includes(q) ||
          item.organizer.toLowerCase().includes(q) ||
          (item.user_note || "").toLowerCase().includes(q) ||
          (item.tech_tags || []).some((t) => t.toLowerCase().includes(q));
        if (!hit) return false;
      }
      return true;
    });
  } else {
    const params = new URLSearchParams();
    if (state.tracking && state.tracking !== "all") params.set("tracking", state.tracking);
    if (state.category !== "all") params.set("category", state.category);
    if (state.location !== "all") params.set("location", state.location);
    if (state.tag) params.set("tag", state.tag);
    if (state.query.trim()) params.set("q", state.query.trim());

    const res = await fetch(`./api/opportunities?${params.toString()}`);
    const data = await res.json();
    items = data.items || [];
  }

  state.items = items;
  if (state.tracking === "all" && state.category === "all" && state.location === "all" && !state.tag && !state.query.trim()) {
    state.allVisibleItems = items;
    const urgentCount = items.filter((i) => i.days_left !== null && i.days_left <= 7).length;
    document.getElementById("countUrgent").textContent = urgentCount;
  }

  renderTagChips(state.allVisibleItems.length ? state.allVisibleItems : items);
  renderCurrentView();
}

function showBanner(text) {
  const banner = document.getElementById("statusBanner");
  banner.hidden = false;
  banner.textContent = text;
}

async function triggerLiveScan() {
  const btn = document.getElementById("btnLiveScan");
  btn.disabled = true;
  showBanner("Canlı kaynaklar HTTP 404 kalkanıyla taranıyor...");
  try {
    const res = await fetch("./api/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ demo: false }),
    });
    const report = await res.json();
    showBanner(
      `Canlı tarama tamamlandı: ${report.discovered} aday incelendi · ${report.inserted} yeni fırsat eklendi · ` +
      `${report.dead_links_filtered} kırık/404 link engellendi · ${report.duplicates_merged} mükerrer birleştirildi.`
    );
    await Promise.all([loadStats(), loadOpportunities()]);
  } catch (err) {
    showBanner(`Tarama sırasında hata oluştu: ${err}`);
  } finally {
    btn.disabled = false;
  }
}

async function triggerLinkVerification() {
  const btn = document.getElementById("btnVerifyLinks");
  btn.disabled = true;
  showBanner("Kayıtlı tüm linkler canlı HTTP kontrolünden geçiriliyor...");
  try {
    const res = await fetch("./api/verify-links", { method: "POST" });
    const summary = await res.json();
    showBanner(
      `Link doğrulaması tamamlandı: ${summary.checked} kontrol edildi · ` +
      `${summary.verified} aktif (HTTP 200) · ${summary.protected} WAF korumalı · ${summary.archived_dead} ölü/404 arşivlendi.`
    );
    await Promise.all([loadStats(), loadOpportunities()]);
  } catch (err) {
    showBanner(`Link doğrulama hatası: ${err}`);
  } finally {
    btn.disabled = false;
  }
}

// Event bindings
document.getElementById("trackingNav").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".nav-item");
  if (!btn) return;
  document.querySelectorAll("#trackingNav .nav-item").forEach((el) => el.classList.remove("active"));
  btn.classList.add("active");
  state.tracking = btn.dataset.tracking || "all";
  loadOpportunities();
});

document.getElementById("categoryNav").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".nav-item");
  if (!btn) return;
  document.querySelectorAll("#categoryNav .nav-item").forEach((el) => el.classList.remove("active"));
  btn.classList.add("active");
  state.category = btn.dataset.category || "all";
  loadOpportunities();
});

document.getElementById("locationSelect").addEventListener("change", (ev) => {
  state.location = ev.target.value;
  loadOpportunities();
});

let searchTimer = null;
document.getElementById("searchInput").addEventListener("input", (ev) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.query = ev.target.value;
    loadOpportunities();
  }, 160);
});

document.querySelector(".segmented").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".seg-btn");
  if (!btn) return;
  document.querySelectorAll(".seg-btn").forEach((el) => el.classList.remove("active"));
  btn.classList.add("active");
  state.view = btn.dataset.view || "cards";
  renderCurrentView();
});

document.querySelector(".content-area").addEventListener("click", async (ev) => {
  if (ev.target.closest("[data-stop-drawer]")) return;

  const actionBtn = ev.target.closest("[data-action]");
  if (actionBtn) {
    ev.stopPropagation();
    const id = Number(actionBtn.dataset.id);
    const opp = state.items.find((x) => x.id === id);
    if (!opp) return;
    const action = actionBtn.dataset.action;
    if (action === "toggle-save") {
      await updateTracking(id, { user_status: opp.user_status === "saved" ? "none" : "saved" });
    } else if (action === "toggle-apply") {
      await updateTracking(id, { user_status: opp.user_status === "applied" ? "none" : "applied" });
    }
    return;
  }

  const cardOrRow = ev.target.closest("[data-id]");
  if (cardOrRow) {
    openDrawer(Number(cardOrRow.dataset.id));
  }
});

document.getElementById("drawerBody").addEventListener("click", async (ev) => {
  const statusBtn = ev.target.closest("[data-drawer-status]");
  if (statusBtn && state.activeDrawerId) {
    await updateTracking(state.activeDrawerId, { user_status: statusBtn.dataset.drawerStatus });
    return;
  }
  if (ev.target.id === "btnSaveNote" && state.activeDrawerId) {
    const noteVal = document.getElementById("drawerNoteInput").value;
    await updateTracking(state.activeDrawerId, { user_note: noteVal });
    const msg = document.getElementById("drawerSaveMsg");
    if (msg) msg.textContent = "Not kaydedildi";
  }
});

document.getElementById("btnCloseDrawer").addEventListener("click", closeDrawer);
document.getElementById("drawerBackdrop").addEventListener("click", closeDrawer);

document.getElementById("btnApiGuide").addEventListener("click", () => {
  document.getElementById("apiModalBackdrop").hidden = false;
});
document.getElementById("btnCloseApiModal").addEventListener("click", () => {
  document.getElementById("apiModalBackdrop").hidden = true;
});
document.getElementById("apiModalBackdrop").addEventListener("click", (ev) => {
  if (ev.target.id === "apiModalBackdrop") {
    document.getElementById("apiModalBackdrop").hidden = true;
  }
});

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape") {
    closeDrawer();
    document.getElementById("apiModalBackdrop").hidden = true;
  }
});

document.getElementById("btnLiveScan").addEventListener("click", triggerLiveScan);
document.getElementById("btnVerifyLinks").addEventListener("click", triggerLinkVerification);
document.getElementById("btnThemeToggle").addEventListener("click", () => {
  const current = document.documentElement.getAttribute("data-theme") || "light";
  applyTheme(current === "light" ? "dark" : "light");
});

(async function init() {
  applyTheme(localStorage.getItem("radar_theme") || "light");

  try {
    const probe = await fetch("./api/stats");
    const ctype = probe.headers.get("content-type") || "";
    if (probe.ok && ctype.includes("application/json")) {
      const stats = await probe.json();
      state.staticMode = false;
      state.integrations = stats.integrations || {};
      applyStatsToDom(stats);
      await loadOpportunities();
      return;
    }
  } catch {
    // Fall through to GitHub Pages static mode
  }

  state.staticMode = true;
  document.getElementById("btnLiveScan").hidden = true;
  document.getElementById("btnVerifyLinks").hidden = true;
  document.getElementById("linkDownloadAllIcs").setAttribute("href", "./data/calendar.ics");

  try {
    const [oppRes, statsRes] = await Promise.all([
      fetch("./data/opportunities.json"),
      fetch("./data/stats.json"),
    ]);
    const oppData = await oppRes.json();
    state.staticItems = oppData.items || [];
    state.staticMeta = statsRes.ok ? await statsRes.json() : {};
  } catch {
    state.staticItems = [];
    state.staticMeta = {};
  }

  await Promise.all([loadStats(), loadOpportunities()]);
})();
