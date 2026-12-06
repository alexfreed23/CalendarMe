/* =============================================================================
   Легкий клієнт без фреймворків — щоб не вантажити слабкі машини.
   Вся логіка: рендер видів (рік/місяць/тиждень/день), модалки, drag&drop
   для перенесення планів, налаштування шрифтів/кольорів.
   ============================================================================= */

const WEEKDAYS = ["Пн","Вт","Ср","Чт","Пт","Сб","Нд"];
const MONTHS = ["Січень","Лютий","Березень","Квітень","Травень","Червень",
                "Липень","Серпень","Вересень","Жовтень","Листопад","Грудень"];

const state = {
  view: "month",
  anchor: new Date(),      // поточна дата-якір для будь-якого виду
  people: [],
  editingChecklist: [],    // тимчасовий чекліст у модалці
  editingSeriesId: null,       // id серії, якщо редагується повторювана подія
  editingOccurrenceDate: null, // дата конкретного запису серії, що редагується
  editingIsRecurring: false,
};

/* --------------------------------- API --------------------------------- */
async function api(method, url, body) {
  const opts = { method, headers: { "X-Calendar-App": "1" } };  // без цього сервер відхиляє зміни
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(url, opts);
  if (!res.ok) {
    const err = await res.json().catch(() => ({error: "Помилка запиту"}));
    throw new Error(err.error || "Помилка запиту");
  }
  if (res.status === 204) return null;
  return res.json();
}
const apiGet = (u) => api("GET", u);
const apiPost = (u, b) => api("POST", u, b);
const apiPut = (u, b) => api("PUT", u, b);
const apiDelete = (u) => api("DELETE", u);

/* ------------------------------- Утиліти дат ----------------------------- */
const pad2 = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${pad2(d.getMonth()+1)}-${pad2(d.getDate())}`;
const sameDay = (a,b) => a.getFullYear()===b.getFullYear() && a.getMonth()===b.getMonth() && a.getDate()===b.getDate();
function addDays(d, n){ const r = new Date(d); r.setDate(r.getDate()+n); return r; }
function addMonths(d, n){ const r = new Date(d); r.setDate(1); r.setMonth(r.getMonth()+n); return r; }
function addYears(d, n){ const r = new Date(d); r.setFullYear(r.getFullYear()+n); return r; }
function startOfWeekMon(d){
  const r = new Date(d);
  const day = (r.getDay() + 6) % 7; // 0 = понеділок
  r.setDate(r.getDate() - day);
  return r;
}
function startOfMonth(d){ return new Date(d.getFullYear(), d.getMonth(), 1); }
function endOfMonth(d){ return new Date(d.getFullYear(), d.getMonth()+1, 0); }

/* --------------------------------- Toast --------------------------------- */
let toastTimer = null;
function toast(msg){
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2400);
}

/* ============================== Кольорові схеми =========================== */
const SCHEMES = {
  classic: { name: "Класична", theme: "light", bg: "#F5F4F1", surface: "#FFFFFF", surface2: "#FBFAF8", ink: "#2B2A28", muted: "#87837B", line: "#E5E2DA", accent: "#3B5BDB" },
  ocean:   { name: "Океан",    theme: "light", bg: "#EEF4F7", surface: "#FFFFFF", surface2: "#F5FAFC", ink: "#1E2A32", muted: "#6B8590", line: "#D7E6EC", accent: "#0E7C86" },
  forest:  { name: "Ліс",      theme: "light", bg: "#F2F5EE", surface: "#FFFFFF", surface2: "#F7FAF3", ink: "#26301F", muted: "#7C8A6C", line: "#DFE7D4", accent: "#3F7D32" },
  sunset:  { name: "Захід сонця", theme: "light", bg: "#FBF2EA", surface: "#FFFFFF", surface2: "#FDF7F1", ink: "#34241A", muted: "#9B7A5F", line: "#EFDFCB", accent: "#D9622B" },
  berry:   { name: "Ягідна",   theme: "light", bg: "#F7F1F6", surface: "#FFFFFF", surface2: "#FBF6FA", ink: "#2E1F2B", muted: "#8C7488", line: "#EADFE8", accent: "#A63D7F" },
  graphite:{ name: "Графіт",   theme: "dark",  bg: "#1B1A18", surface: "#252320", surface2: "#2C2A26", ink: "#EDEAE4", muted: "#9C978D", line: "#3A3733", accent: "#5B7CFA" },
  darkocean:{ name: "Нічний океан", theme: "dark", bg: "#101820", surface: "#16212B", surface2: "#1B2833", ink: "#E4EEF2", muted: "#7E97A3", line: "#223140", accent: "#2FB8C6" },
};

// --- Прості утиліти для обчислення похідних кольорів власної схеми ---
function hexToRgb(hex) {
  hex = (hex || "#000000").replace("#", "");
  if (hex.length === 3) hex = hex.split("").map(c => c + c).join("");
  const num = parseInt(hex, 16) || 0;
  return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
}
function rgbToHex({ r, g, b }) {
  return "#" + [r, g, b].map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0")).join("");
}
function mixHex(hexA, hexB, t) {
  const a = hexToRgb(hexA), b = hexToRgb(hexB);
  return rgbToHex({ r: a.r + (b.r - a.r) * t, g: a.g + (b.g - a.g) * t, b: a.b + (b.b - a.b) * t });
}
function luminance(hex) {
  const { r, g, b } = hexToRgb(hex);
  return (0.299 * r + 0.587 * g + 0.114 * b) / 255;
}
function deriveScheme(bg, ink, accent) {
  const light = luminance(bg) > 0.5;
  return {
    theme: light ? "light" : "dark",
    bg, ink, accent,
    surface: light ? mixHex(bg, "#FFFFFF", 0.9) : mixHex(bg, "#FFFFFF", 0.12),
    surface2: light ? mixHex(bg, "#FFFFFF", 0.55) : mixHex(bg, "#FFFFFF", 0.06),
    muted: mixHex(ink, bg, 0.45),
    line: light ? mixHex(bg, ink, 0.14) : mixHex(bg, "#FFFFFF", 0.18),
  };
}

/* ============================== Налаштування ============================= */
const FONT_MAP = { system:"var(--font-system)", serif:"var(--font-serif)", rounded:"var(--font-rounded)", mono:"var(--font-mono)" };
const DEFAULT_SETTINGS = {
  scheme: "classic",
  font: "system",
  scale: 100,
  custom: { bg: "#F5F4F1", ink: "#2B2A28", accent: "#3B5BDB" },
};

function loadSettings(){
  try {
    const s = { ...DEFAULT_SETTINGS, ...JSON.parse(localStorage.getItem("cal_settings") || "{}") };
    s.custom = { ...DEFAULT_SETTINGS.custom, ...(s.custom || {}) };
    return s;
  } catch { return { ...DEFAULT_SETTINGS, custom: { ...DEFAULT_SETTINGS.custom } }; }
}
function applySettings(s){
  const palette = s.scheme === "custom"
    ? deriveScheme(s.custom.bg, s.custom.ink, s.custom.accent)
    : (SCHEMES[s.scheme] || SCHEMES.classic);

  const root = document.documentElement.style;
  root.setProperty("--bg", palette.bg);
  root.setProperty("--surface", palette.surface);
  root.setProperty("--surface-2", palette.surface2);
  root.setProperty("--ink", palette.ink);
  root.setProperty("--muted", palette.muted);
  root.setProperty("--line", palette.line);
  root.setProperty("--accent", palette.accent);
  root.setProperty("--font-main", FONT_MAP[s.font] || FONT_MAP.system);
  root.setProperty("--scale", (s.scale/100).toFixed(2));
  document.documentElement.setAttribute("data-theme", palette.theme);
}
function saveSettings(s){ localStorage.setItem("cal_settings", JSON.stringify(s)); applySettings(s); }

function renderSchemeGrid(activeId){
  const grid = document.getElementById("scheme-grid");
  if (!grid) return;
  grid.replaceChildren();
  const s = loadSettings();

  Object.entries(SCHEMES).forEach(([id, sch]) => {
    grid.appendChild(makeSchemeSwatch(id, sch.name, sch.bg, sch.accent, id === activeId));
  });
  grid.appendChild(makeSchemeSwatch("custom", "Своя", s.custom.bg, s.custom.accent, activeId === "custom"));
}
function makeSchemeSwatch(id, name, bg, accent, active){
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "scheme-swatch" + (active ? " active" : "");
  const dot = document.createElement("span");
  dot.className = "scheme-dot";
  dot.style.background = `linear-gradient(135deg, ${bg} 50%, ${accent} 50%)`;
  const label = document.createElement("span");
  label.textContent = name;
  btn.append(dot, label);
  btn.addEventListener("click", () => {
    const s = loadSettings();
    s.scheme = id;
    saveSettings(s);
    renderSchemeGrid(id);
  });
  return btn;
}

/* ================================ Рендер =================================== */
const container = document.getElementById("view-container");
const periodLabel = document.getElementById("period-label");

async function render(){
  document.querySelectorAll(".view-btn").forEach(b => b.classList.toggle("active", b.dataset.view === state.view));
  if (state.view === "year") await renderYear();
  else if (state.view === "month") await renderMonth();
  else if (state.view === "week") await renderWeek();
  else await renderDay();
  document.getElementById("print-title").textContent = "Календар — " + periodLabel.textContent;
}

/* ---- Рік ---- */
async function renderYear(){
  const year = state.anchor.getFullYear();
  periodLabel.textContent = String(year);
  const start = `${year}-01-01`, end = `${year}-12-31`;
  const events = await apiGet(`/api/events?start=${start}&end=${end}`);
  const datesWithEvents = new Set(events.map(e => e.date));

  const grid = document.createElement("div");
  grid.className = "year-grid";

  for (let m = 0; m < 12; m++){
    const monthStart = new Date(year, m, 1);
    const box = document.createElement("div");
    box.className = "mini-month";
    const h3 = document.createElement("h3");
    h3.textContent = MONTHS[m];
    h3.addEventListener("click", () => { state.anchor = monthStart; state.view = "month"; render(); });
    box.appendChild(h3);

    const wdRow = document.createElement("div");
    wdRow.className = "mini-grid";
    WEEKDAYS.forEach(w => { const c = document.createElement("div"); c.className="mini-weekday"; c.textContent = w[0]; wdRow.appendChild(c); });
    box.appendChild(wdRow);

    const mg = document.createElement("div");
    mg.className = "mini-grid";
    const first = startOfWeekMon(monthStart);
    const today = new Date();
    for (let i = 0; i < 42; i++){
      const d = addDays(first, i);
      const cell = document.createElement("div");
      const outside = d.getMonth() !== m;
      cell.className = "mini-cell" + (outside ? " outside" : "") + (sameDay(d, today) ? " today" : "");
      if (!outside && datesWithEvents.has(iso(d))) cell.classList.add("has-events");
      cell.textContent = d.getDate();
      if (!outside){
        cell.addEventListener("click", () => { state.anchor = d; state.view = "day"; render(); });
      }
      mg.appendChild(cell);
    }
    box.appendChild(mg);
    grid.appendChild(box);
  }
  container.replaceChildren(grid);
}

/* ---- Місяць ---- */
async function renderMonth(){
  const anchor = state.anchor;
  periodLabel.textContent = `${MONTHS[anchor.getMonth()]} ${anchor.getFullYear()}`;
  const first = startOfWeekMon(startOfMonth(anchor));
  const gridStart = first, gridEnd = addDays(first, 41);
  const events = await apiGet(`/api/events?start=${iso(gridStart)}&end=${iso(gridEnd)}`);
  const byDate = {};
  events.forEach(e => { (byDate[e.date] = byDate[e.date] || []).push(e); });

  const grid = document.createElement("div");
  grid.className = "month-grid";
  WEEKDAYS.forEach(w => { const h = document.createElement("div"); h.className="weekday-head"; h.textContent = w; grid.appendChild(h); });

  const today = new Date();
  for (let i = 0; i < 42; i++){
    const d = addDays(first, i);
    const key = iso(d);
    const outside = d.getMonth() !== anchor.getMonth();
    const cell = document.createElement("div");
    cell.className = "day-cell" + (outside ? " outside" : "") + (sameDay(d, today) ? " today" : "");
    cell.dataset.date = key;

    const num = document.createElement("div");
    num.className = "day-num";
    num.textContent = d.getDate();
    cell.appendChild(num);

    const evWrap = document.createElement("div");
    evWrap.className = "day-events";
    const dayEvents = (byDate[key] || []).sort((a,b) => (a.time||"").localeCompare(b.time||""));
    dayEvents.slice(0, 3).forEach(ev => evWrap.appendChild(makeEventChip(ev)));
    if (dayEvents.length > 3){
      const more = document.createElement("div");
      more.className = "more-chip";
      more.textContent = `+${dayEvents.length - 3} ще`;
      evWrap.appendChild(more);
    }
    cell.appendChild(evWrap);

    cell.addEventListener("click", (e) => { if (e.target === cell || e.target === num) openEventModal(null, key); });
    cell.addEventListener("dragover", (e) => { e.preventDefault(); cell.classList.add("drag-over"); });
    cell.addEventListener("dragleave", () => cell.classList.remove("drag-over"));
    cell.addEventListener("drop", async (e) => {
      e.preventDefault();
      cell.classList.remove("drag-over");
      await handleDropOnDate(e, key);
    });

    grid.appendChild(cell);
  }
  container.replaceChildren(grid);
}

async function handleDropOnDate(e, targetDate){
  const eventId = e.dataTransfer.getData("text/event-id");
  const fromDate = e.dataTransfer.getData("text/from-date");
  const isRecurring = e.dataTransfer.getData("text/is-recurring") === "1";
  if (!eventId || fromDate === targetDate) return;
  if (isRecurring){
    await apiPost(`/api/events/${eventId}/occurrence/detach`, { occurrence_date: fromDate, date: targetDate });
    toast("Цей запис перенесено окремо від серії на " + targetDate);
  } else {
    await apiPost(`/api/events/${eventId}/move`, { date: targetDate });
    toast("План перенесено на " + targetDate);
  }
  render();
}

function attachDragData(el, ev){
  el.draggable = true;
  el.addEventListener("dragstart", (e) => {
    e.dataTransfer.setData("text/event-id", ev.id);
    e.dataTransfer.setData("text/from-date", ev.date);
    e.dataTransfer.setData("text/is-recurring", ev.is_recurring ? "1" : "");
  });
}
function makeEventChip(ev){
  const chip = document.createElement("div");
  chip.className = "event-chip" + (ev.completed ? " done" : "");
  chip.style.borderLeftColor = ev.color || "var(--accent)";
  chip.textContent = (ev.time ? ev.time + " " : "") + (ev.is_recurring ? "🔁 " : "") + ev.title;
  attachDragData(chip, ev);
  chip.addEventListener("click", (e) => { e.stopPropagation(); openEventModal(ev.id, null, ev.date); });
  return chip;
}

/* ---- Тиждень ---- */
async function renderWeek(){
  const first = startOfWeekMon(state.anchor);
  const last = addDays(first, 6);
  periodLabel.textContent = `${first.getDate()} ${MONTHS[first.getMonth()]} – ${last.getDate()} ${MONTHS[last.getMonth()]}`;
  const events = await apiGet(`/api/events?start=${iso(first)}&end=${iso(last)}`);
  const byDate = {};
  events.forEach(e => { (byDate[e.date] = byDate[e.date] || []).push(e); });

  const grid = document.createElement("div");
  grid.className = "week-grid";
  const today = new Date();

  for (let i = 0; i < 7; i++){
    const d = addDays(first, i);
    const key = iso(d);
    const col = document.createElement("div");
    col.className = "week-col" + (sameDay(d, today) ? " today" : "");
    col.dataset.date = key;

    const head = document.createElement("div");
    head.className = "week-col-head";
    head.textContent = `${WEEKDAYS[i]}, ${d.getDate()} ${MONTHS[d.getMonth()].slice(0,3)}`;
    head.addEventListener("click", () => { state.anchor = d; state.view = "day"; render(); });
    col.appendChild(head);

    const dayEvents = (byDate[key] || []).sort((a,b) => (a.time||"").localeCompare(b.time||""));
    dayEvents.forEach(ev => {
      const item = document.createElement("div");
      item.className = "week-event" + (ev.completed ? " done" : "");
      item.style.borderLeftColor = ev.color || "var(--accent)";
      item.innerHTML = (ev.time ? `<span class="t">${ev.time}</span>` : "") + (ev.is_recurring ? "🔁 " : "") + escapeHtml(ev.title);
      attachDragData(item, ev);
      item.addEventListener("click", () => openEventModal(ev.id, null, ev.date));
      col.appendChild(item);
    });

    const add = document.createElement("div");
    add.className = "week-add";
    add.textContent = "+ додати";
    add.addEventListener("click", () => openEventModal(null, key));
    col.appendChild(add);

    col.addEventListener("dragover", (e) => e.preventDefault());
    col.addEventListener("drop", async (e) => {
      e.preventDefault();
      await handleDropOnDate(e, key);
    });

    grid.appendChild(col);
  }
  container.replaceChildren(grid);
}

/* ---- День ---- */
async function renderDay(){
  const d = state.anchor;
  const key = iso(d);
  periodLabel.textContent = `${WEEKDAYS[(d.getDay()+6)%7]}, ${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  const events = await apiGet(`/api/events?start=${key}&end=${key}`);
  events.sort((a,b) => (a.time||"").localeCompare(b.time||""));

  const wrap = document.createElement("div");
  wrap.className = "day-view";

  const addBtn = document.createElement("div");
  addBtn.className = "week-add";
  addBtn.textContent = "+ Додати план на цей день";
  addBtn.addEventListener("click", () => openEventModal(null, key));
  wrap.appendChild(addBtn);

  if (events.length === 0){
    const empty = document.createElement("div");
    empty.className = "day-view-empty";
    empty.textContent = "На цей день планів немає.";
    wrap.appendChild(empty);
  }

  events.forEach(ev => {
    const card = document.createElement("div");
    card.className = "day-event-card" + (ev.completed ? " done" : "");
    const top = document.createElement("div");
    top.className = "dev-top";
    top.innerHTML = `<span class="dev-title">${(ev.is_recurring ? "🔁 " : "") + escapeHtml(ev.title)}</span>` + (ev.time ? `<span class="dev-time">${ev.time}</span>` : "");
    card.appendChild(top);

    if (ev.person_id){
      const person = state.people.find(p => p.id === ev.person_id);
      if (person){
        const pEl = document.createElement("div");
        pEl.className = "dev-person";
        pEl.textContent = "👤 " + person.name;
        card.appendChild(pEl);
      }
    }
    if (ev.tags){
      const tagsWrap = document.createElement("div");
      tagsWrap.className = "dev-tags";
      ev.tags.split(",").map(t=>t.trim()).filter(Boolean).forEach(t => {
        const pill = document.createElement("span");
        pill.className = "tag-pill";
        pill.textContent = t;
        tagsWrap.appendChild(pill);
      });
      card.appendChild(tagsWrap);
    }
    if (ev.checklist && ev.checklist.length){
      const done = ev.checklist.filter(i => i.checked).length;
      const cl = document.createElement("div");
      cl.className = "dev-checklist-mini";
      cl.textContent = `☑ ${done}/${ev.checklist.length} пунктів виконано`;
      card.appendChild(cl);
    }
    card.style.borderLeftColor = ev.color || "var(--accent)";
    card.addEventListener("click", () => openEventModal(ev.id, null, ev.date));
    wrap.appendChild(card);
  });

  container.replaceChildren(wrap);
}

function escapeHtml(s){
  return (s || "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

/* ============================== Модалка плану ============================== */
const evModalBackdrop = document.getElementById("event-modal-backdrop");
const evId = document.getElementById("ev-id");
const evTitle = document.getElementById("ev-title");
const evDate = document.getElementById("ev-date");
const evTime = document.getElementById("ev-time");
const evPerson = document.getElementById("ev-person");
const evColor = document.getElementById("ev-color");
const evTags = document.getElementById("ev-tags");
const evReminder = document.getElementById("ev-reminder");
const evDescription = document.getElementById("ev-description");
const evCompleted = document.getElementById("ev-completed");
const evChecklistEl = document.getElementById("ev-checklist");
const evChecklistInput = document.getElementById("ev-checklist-input");
const evRepeat = document.getElementById("ev-repeat");

function renderChecklistEditor(){
  evChecklistEl.replaceChildren();
  state.editingChecklist.forEach((item, idx) => {
    const li = document.createElement("li");
    if (item.checked) li.classList.add("checked");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !!item.checked;
    cb.addEventListener("change", () => { item.checked = cb.checked; renderChecklistEditor(); });
    const span = document.createElement("span");
    span.textContent = item.text;
    const del = document.createElement("button");
    del.textContent = "✕";
    del.title = "Видалити пункт";
    del.addEventListener("click", () => { state.editingChecklist.splice(idx,1); renderChecklistEditor(); });
    li.append(cb, span, del);
    evChecklistEl.appendChild(li);
  });
}
document.getElementById("ev-checklist-add-btn").addEventListener("click", addChecklistItemFromInput);
evChecklistInput.addEventListener("keydown", (e) => { if (e.key === "Enter"){ e.preventDefault(); addChecklistItemFromInput(); } });
function addChecklistItemFromInput(){
  const text = evChecklistInput.value.trim();
  if (!text) return;
  state.editingChecklist.push({ text, checked:false });
  evChecklistInput.value = "";
  renderChecklistEditor();
}

function populatePersonSelect(){
  evPerson.replaceChildren();
  const empty = document.createElement("option");
  empty.value = ""; empty.textContent = "— не вказано —";
  evPerson.appendChild(empty);
  state.people.forEach(p => {
    const o = document.createElement("option");
    o.value = p.id; o.textContent = p.name;
    evPerson.appendChild(o);
  });
}

/* ---- Повторення: заповнення/зчитування форми ---- */
function getSelectedWeekdays(){
  return Array.from(document.querySelectorAll("#ev-repeat-weekdays button.active")).map(b => Number(b.dataset.day));
}
function fillRepeatFields(ev){
  evRepeat.value = (ev && ev.recurrence_rule) || "";
  document.getElementById("ev-repeat-interval").value = (ev && ev.recurrence_interval) || 1;
  const wds = ev && ev.recurrence_weekdays ? ev.recurrence_weekdays.split(",").filter(x => x !== "").map(Number) : [];
  document.querySelectorAll("#ev-repeat-weekdays button").forEach(b => {
    b.classList.toggle("active", wds.includes(Number(b.dataset.day)));
  });
  const endType = ev && ev.recurrence_count ? "count" : (ev && ev.recurrence_end_date ? "date" : "never");
  document.getElementById("ev-repeat-end-type").value = endType;
  document.getElementById("ev-repeat-end-date").value = (ev && ev.recurrence_end_date) || "";
  document.getElementById("ev-repeat-end-count").value = (ev && ev.recurrence_count) || 10;
  updateRepeatVisibility();
}
function updateRepeatVisibility(){
  const rule = evRepeat.value;
  document.getElementById("ev-repeat-details").style.display = rule ? "flex" : "none";
  document.getElementById("ev-repeat-weekdays-wrap").style.display = rule === "weekly" ? "flex" : "none";
  document.getElementById("ev-repeat-end-wrap").style.display = rule ? "flex" : "none";
  // Нагадування прив'язане до конкретної дати й часу, тому для повторюваних
  // подій наразі недоступне (щоб не показувати оману нагадування "раз").
  document.getElementById("ev-reminder-wrap").style.display = rule ? "none" : "flex";
  document.getElementById("ev-reminder-hint").style.display = rule ? "block" : "none";
  if (rule) evReminder.value = "";
  updateRepeatEndVisibility();
}
function updateRepeatEndVisibility(){
  const t = document.getElementById("ev-repeat-end-type").value;
  document.getElementById("ev-repeat-end-date-wrap").style.display = t === "date" ? "flex" : "none";
  document.getElementById("ev-repeat-end-count-wrap").style.display = t === "count" ? "flex" : "none";
}
evRepeat.addEventListener("change", updateRepeatVisibility);
document.getElementById("ev-repeat-end-type").addEventListener("change", updateRepeatEndVisibility);
document.querySelectorAll("#ev-repeat-weekdays button").forEach(b => {
  b.addEventListener("click", () => b.classList.toggle("active"));
});
function collectRecurrenceFromForm(){
  const rule = evRepeat.value;
  if (!rule) return { recurrence_rule: "", recurrence_interval: 1, recurrence_end_date: "", recurrence_count: 0, recurrence_weekdays: "" };
  const interval = Math.max(1, Number(document.getElementById("ev-repeat-interval").value) || 1);
  const weekdays = rule === "weekly" ? getSelectedWeekdays().join(",") : "";
  const endType = document.getElementById("ev-repeat-end-type").value;
  let end_date = "", count = 0;
  if (endType === "date") end_date = document.getElementById("ev-repeat-end-date").value;
  if (endType === "count") count = Math.max(1, Number(document.getElementById("ev-repeat-end-count").value) || 1);
  return { recurrence_rule: rule, recurrence_interval: interval, recurrence_end_date: end_date, recurrence_count: count, recurrence_weekdays: weekdays };
}

/* ---- Відкриття модалки ---- */
function toggleFooterButtons(isRecurring, isEditing){
  document.getElementById("ev-delete").style.display = (isEditing && !isRecurring) ? "inline-block" : "none";
  document.getElementById("ev-delete-occurrence").style.display = (isEditing && isRecurring) ? "inline-block" : "none";
  document.getElementById("ev-delete-series").style.display = (isEditing && isRecurring) ? "inline-block" : "none";
  document.getElementById("ev-save").style.display = (!isEditing || !isRecurring) ? "inline-block" : "none";
  document.getElementById("ev-save-occurrence").style.display = (isEditing && isRecurring) ? "inline-block" : "none";
  document.getElementById("ev-save-series").style.display = (isEditing && isRecurring) ? "inline-block" : "none";
}

async function openEventModal(id, presetDate, occurrenceDate){
  document.getElementById("event-modal-title").textContent = id ? "Редагувати план" : "Новий план";
  populatePersonSelect();
  if (id){
    const ev = await apiGet(`/api/events/${id}`);
    const isRecurring = !!ev.recurrence_rule;
    state.editingSeriesId = id;
    state.editingOccurrenceDate = occurrenceDate || ev.date;
    state.editingIsRecurring = isRecurring;

    evId.value = ev.id;
    evTitle.value = ev.title;
    evDate.value = isRecurring ? state.editingOccurrenceDate : ev.date;
    evTime.value = ev.time || "";
    evPerson.value = ev.person_id || "";
    evColor.value = ev.color || "#3B5BDB";
    evTags.value = ev.tags || "";
    evReminder.value = ev.reminder_at || "";
    evDescription.value = ev.description || "";
    evCompleted.checked = !!ev.completed;
    state.editingChecklist = (ev.checklist || []).map(i => ({ id:i.id, text:i.text, checked:!!i.checked }));
    fillRepeatFields(ev);
    toggleFooterButtons(isRecurring, true);
  } else {
    state.editingSeriesId = null;
    state.editingOccurrenceDate = null;
    state.editingIsRecurring = false;

    evId.value = "";
    evTitle.value = "";
    evDate.value = presetDate || iso(state.anchor);
    evTime.value = "";
    evPerson.value = "";
    evColor.value = "#3B5BDB";
    evTags.value = "";
    evReminder.value = "";
    evDescription.value = "";
    evCompleted.checked = false;
    state.editingChecklist = [];
    fillRepeatFields(null);
    toggleFooterButtons(false, false);
  }
  renderChecklistEditor();
  evModalBackdrop.classList.add("open");
  evTitle.focus();
}
function closeEventModal(){ evModalBackdrop.classList.remove("open"); }
document.getElementById("event-modal-close").addEventListener("click", closeEventModal);
document.getElementById("ev-cancel").addEventListener("click", closeEventModal);
evModalBackdrop.addEventListener("click", (e) => { if (e.target === evModalBackdrop) closeEventModal(); });

/* ---- Збереження ---- */
function collectBasePayload(){
  return {
    title: evTitle.value.trim(),
    date: evDate.value,
    time: evTime.value || "",
    person_id: evPerson.value ? Number(evPerson.value) : null,
    color: evColor.value,
    tags: evTags.value.trim(),
    reminder_at: evReminder.value || "",
    description: evDescription.value,
    completed: evCompleted.checked,
    checklist: state.editingChecklist,
  };
}

async function saveEvent(mode){
  const payload = collectBasePayload();
  if (!payload.title || !payload.date){ toast("Вкажіть суть плану і дату"); return; }
  try{
    if (mode === "occurrence"){
      await apiPost(`/api/events/${state.editingSeriesId}/occurrence/detach`, {
        occurrence_date: state.editingOccurrenceDate,
        ...payload,
      });
      toast("Цей запис збережено окремо від серії");
    } else if (mode === "series"){
      await apiPut(`/api/events/${state.editingSeriesId}`, { ...payload, ...collectRecurrenceFromForm() });
      toast("Серію оновлено");
    } else if (evId.value){
      await apiPut(`/api/events/${evId.value}`, { ...payload, ...collectRecurrenceFromForm() });
      toast("Збережено");
    } else {
      await apiPost("/api/events", { ...payload, ...collectRecurrenceFromForm() });
      toast("Збережено");
    }
    closeEventModal();
    render();
  } catch(err){ toast(err.message); }
}
document.getElementById("ev-save").addEventListener("click", () => saveEvent("normal"));
document.getElementById("ev-save-occurrence").addEventListener("click", () => saveEvent("occurrence"));
document.getElementById("ev-save-series").addEventListener("click", () => saveEvent("series"));

/* ---- Видалення ---- */
document.getElementById("ev-delete").addEventListener("click", async () => {
  if (!evId.value) return;
  if (!confirm("Видалити цей план назавжди?")) return;
  await apiDelete(`/api/events/${evId.value}`);
  toast("План видалено");
  closeEventModal();
  render();
});
document.getElementById("ev-delete-occurrence").addEventListener("click", async () => {
  if (!confirm("Видалити тільки цей запис повторюваної події?")) return;
  await apiPost(`/api/events/${state.editingSeriesId}/occurrence/skip`, { occurrence_date: state.editingOccurrenceDate });
  toast("Запис видалено");
  closeEventModal();
  render();
});
document.getElementById("ev-delete-series").addEventListener("click", async () => {
  if (!confirm("Видалити ВСЮ серію повторень назавжди? Цю дію не можна скасувати.")) return;
  await apiDelete(`/api/events/${state.editingSeriesId}`);
  toast("Серію видалено");
  closeEventModal();
  render();
});

document.getElementById("btn-new-event").addEventListener("click", () => openEventModal(null, iso(state.anchor)));


/* ============================== Модалка людей ============================== */
const peopleModalBackdrop = document.getElementById("people-modal-backdrop");
async function refreshPeopleList(){
  state.people = await apiGet("/api/people");
  const ul = document.getElementById("people-list");
  ul.replaceChildren();
  state.people.forEach(p => {
    const li = document.createElement("li");
    const span = document.createElement("span");
    span.textContent = p.name + (p.contact ? ` — ${p.contact}` : "");
    const del = document.createElement("button");
    del.textContent = "✕ Видалити";
    del.addEventListener("click", async () => {
      if (!confirm(`Видалити ${p.name} зі списку людей?`)) return;
      await apiDelete(`/api/people/${p.id}`);
      refreshPeopleList();
    });
    li.append(span, del);
    ul.appendChild(li);
  });
}
document.getElementById("btn-people").addEventListener("click", async () => {
  await refreshPeopleList();
  peopleModalBackdrop.classList.add("open");
});
document.getElementById("people-modal-close").addEventListener("click", () => peopleModalBackdrop.classList.remove("open"));
peopleModalBackdrop.addEventListener("click", (e) => { if (e.target === peopleModalBackdrop) peopleModalBackdrop.classList.remove("open"); });
document.getElementById("person-add-btn").addEventListener("click", async () => {
  const name = document.getElementById("person-name").value.trim();
  const contact = document.getElementById("person-contact").value.trim();
  if (!name){ toast("Вкажіть ім'я"); return; }
  await apiPost("/api/people", { name, contact });
  document.getElementById("person-name").value = "";
  document.getElementById("person-contact").value = "";
  refreshPeopleList();
});

/* ============================== Модалка оформлення =========================== */
const settingsModalBackdrop = document.getElementById("settings-modal-backdrop");

function fillSettingsForm(s){
  document.getElementById("set-font").value = s.font;
  document.getElementById("set-scale").value = s.scale;
  document.getElementById("custom-bg").value = s.custom.bg;
  document.getElementById("custom-ink").value = s.custom.ink;
  document.getElementById("custom-accent").value = s.custom.accent;
  renderSchemeGrid(s.scheme);
}

document.getElementById("btn-settings").addEventListener("click", () => {
  fillSettingsForm(loadSettings());
  settingsModalBackdrop.classList.add("open");
});
document.getElementById("settings-modal-close").addEventListener("click", () => settingsModalBackdrop.classList.remove("open"));
settingsModalBackdrop.addEventListener("click", (e) => { if (e.target === settingsModalBackdrop) settingsModalBackdrop.classList.remove("open"); });

document.getElementById("set-close-save").addEventListener("click", () => {
  const s = loadSettings(); // схема вже збережена одразу при виборі свотчу
  s.font = document.getElementById("set-font").value;
  s.scale = Number(document.getElementById("set-scale").value);
  saveSettings(s);
  settingsModalBackdrop.classList.remove("open");
  toast("Оформлення збережено");
});

document.getElementById("set-reset").addEventListener("click", () => {
  const fresh = { ...DEFAULT_SETTINGS, custom: { ...DEFAULT_SETTINGS.custom } };
  saveSettings(fresh);
  fillSettingsForm(fresh);
});

// живий перегляд шрифту/масштабу до натискання "Готово"
["set-font","set-scale"].forEach(id => {
  document.getElementById(id).addEventListener("input", () => {
    applySettings({
      ...loadSettings(),
      font: document.getElementById("set-font").value,
      scale: Number(document.getElementById("set-scale").value),
    });
  });
});

// живий перегляд власної схеми під час підбору кольорів
function readCustomColors(){
  return {
    bg: document.getElementById("custom-bg").value,
    ink: document.getElementById("custom-ink").value,
    accent: document.getElementById("custom-accent").value,
  };
}
["custom-bg","custom-ink","custom-accent"].forEach(id => {
  document.getElementById(id).addEventListener("input", () => {
    applySettings({ ...loadSettings(), scheme: "custom", custom: readCustomColors() });
  });
});
document.getElementById("apply-custom-scheme").addEventListener("click", () => {
  const s = { ...loadSettings(), scheme: "custom", custom: readCustomColors() };
  saveSettings(s);
  renderSchemeGrid("custom");
  toast("Свою схему застосовано");
});

/* ============================== Навігація/перемикання видів ================= */
document.getElementById("view-switch").addEventListener("click", (e) => {
  const btn = e.target.closest(".view-btn");
  if (!btn) return;
  state.view = btn.dataset.view;
  render();
});
document.getElementById("btn-today").addEventListener("click", () => { state.anchor = new Date(); render(); });
document.getElementById("btn-prev").addEventListener("click", () => { step(-1); });
document.getElementById("btn-next").addEventListener("click", () => { step(1); });
function step(dir){
  if (state.view === "year") state.anchor = addYears(state.anchor, dir);
  else if (state.view === "month") state.anchor = addMonths(state.anchor, dir);
  else if (state.view === "week") state.anchor = addDays(state.anchor, dir*7);
  else state.anchor = addDays(state.anchor, dir);
  render();
}

/* ============================== Друк / експорт ============================== */
function currentRangeAndTitle(){
  let start, end, title;
  if (state.view === "year"){
    const y = state.anchor.getFullYear();
    start = `${y}-01-01`; end = `${y}-12-31`;
    title = `Календар — ${y} рік`;
  } else if (state.view === "week"){
    const first = startOfWeekMon(state.anchor);
    const last = addDays(first, 6);
    start = iso(first); end = iso(last);
    title = `Календар — тиждень ${iso(first)} – ${iso(last)}`;
  } else if (state.view === "day"){
    start = end = iso(state.anchor);
    title = `Календар — ${iso(state.anchor)}`;
  } else {
    const first = startOfMonth(state.anchor);
    const last = endOfMonth(state.anchor);
    start = iso(first); end = iso(last);
    title = `Календар — ${MONTHS[state.anchor.getMonth()]} ${state.anchor.getFullYear()}`;
  }
  return { start, end, title };
}

document.getElementById("btn-print").addEventListener("click", () => window.print());

const exportDropdown = document.getElementById("export-dropdown");
document.getElementById("btn-export").addEventListener("click", (e) => {
  e.stopPropagation();
  exportDropdown.classList.toggle("open");
});
document.addEventListener("click", () => exportDropdown.classList.remove("open"));
exportDropdown.addEventListener("click", (e) => e.stopPropagation());
exportDropdown.querySelectorAll("button[data-fmt]").forEach(btn => {
  btn.addEventListener("click", () => {
    const { start, end, title } = currentRangeAndTitle();
    const url = `/api/export/${btn.dataset.fmt}?start=${start}&end=${end}&title=${encodeURIComponent(title)}`;
    window.location.href = url;
    exportDropdown.classList.remove("open");
  });
});

/* ============================== Нагадування (у браузері) ==================== */
// Раз в 30с перевіряємо, чи не настав час нагадування — легка перевірка,
// без фонових служб і зайвого навантаження.
async function checkReminders(){
  try{
    const today = iso(new Date());
    const events = await apiGet(`/api/events?start=${today}&end=${today}`);
    const now = new Date();
    events.forEach(ev => {
      if (!ev.reminder_at || ev.completed) return;
      const key = "reminded_" + ev.id + "_" + ev.reminder_at;
      if (localStorage.getItem(key)) return;
      const t = new Date(ev.reminder_at);
      if (t <= now){
        toast("⏰ Нагадування: " + ev.title);
        localStorage.setItem(key, "1");
      }
    });
  } catch {}
}
setInterval(checkReminders, 30000);

/* ============================== Старт ============================== */
(async function init(){
  applySettings(loadSettings());
  await refreshPeopleList();
  await render();
  checkReminders();
})();
