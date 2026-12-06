"""
Легкий локальний веб-календар.
Flask + SQLite + чистий HTML/CSS/JS без важких фронтенд-фреймворків —
щоб додаток впевнено працював на слабких системах.

Запуск: подвійний клік на start.bat (або start.sh).
Застосунок працює у фоні як іконка в треї — окремого консольного вікна
не лишається. Усі події пишуться у файл журналу (calendar_app/app.log
у теці даних), а не в консоль.
"""
from flask import Flask, jsonify, request, render_template, send_file, abort
from datetime import datetime, date as _date, timedelta
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser

from werkzeug.exceptions import HTTPException

import db as dbmod
from db import get_db, init_db, log_event, attach_file_logging, APP_VERSION, DATA_DIR, RESOURCE_DIR
from export import build_pdf, build_docx
from recurrence import generate_occurrences

APP_ID = "CalendarApp"
app = Flask(__name__, template_folder=os.path.join(RESOURCE_DIR, "templates"),
            static_folder=os.path.join(RESOURCE_DIR, "static"))
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

# Уся робота Flask/Werkzeug (у т.ч. рядки на кшталт "Running on http://...",
# лог кожного запиту, помилки) повинна йти лише у файл журналу — ніякого
# виводу в консоль чи інтерфейс застосунку.
attach_file_logging("werkzeug", level=logging.WARNING)
attach_file_logging(app.logger.name, level=logging.WARNING)


# ---------------------------------------------------------------------------
# Захист локального сервера
# ---------------------------------------------------------------------------
# 1) Host має бути localhost — захист від DNS-rebinding (чужий сайт під своїм доменом).
# 2) Будь-яка зміна даних — лише з власним заголовком X-Calendar-App. Браузер не дозволить
#    іншому сайту надіслати такий заголовок на наш сервер, тож сторонні сторінки, відкриті
#    в браузері, не можуть непомітно створювати чи видаляти події.
_ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


@app.before_request
def _guard():
    host = (request.host or "").rsplit(":", 1)[0].strip("[]")
    if host not in _ALLOWED_HOSTS:
        abort(403)
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("X-Calendar-App") != "1":
        abort(403)


@app.errorhandler(Exception)
def _on_error(exc):
    if isinstance(exc, HTTPException):
        return jsonify({"error": exc.description or exc.name}), exc.code
    dbmod.logger.error("Помилка запиту %s %s:\n%s", request.method, request.path, traceback.format_exc())
    return jsonify({"error": "Внутрішня помилка — подробиці в журналі app.log"}), 500


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^(\d{2}:\d{2})?$")
_DT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?)?$")


def _valid_date(s) -> bool:
    if not isinstance(s, str) or not _DATE_RE.match(s):
        return False
    try:
        _parse_date(s)
        return True
    except ValueError:
        return False


def _json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "Очікувались дані у форматі JSON")
    return data


def _int(v, default, lo=None, hi=None):
    try:
        n = int(v if v not in (None, "") else default)
    except (TypeError, ValueError):
        abort(400, f"Некоректне число: {v!r}")
    if lo is not None and n < lo or hi is not None and n > hi:
        abort(400, f"Число поза межами: {n}")
    return n


def _check_event_fields(data: dict, partial: bool):
    if "date" in data or not partial:
        if not _valid_date(data.get("date")):
            abort(400, "Некоректна дата (очікується РРРР-ММ-ДД)")
    if data.get("recurrence_end_date") and not _valid_date(data["recurrence_end_date"]):
        abort(400, "Некоректна дата завершення повторення")
    if data.get("time") and not _TIME_RE.match(str(data["time"])):
        abort(400, "Некоректний час (очікується ГГ:ХХ)")
    if data.get("reminder_at") and not _DT_RE.match(str(data["reminder_at"])):
        abort(400, "Некоректний час нагадування")
    if data.get("recurrence_rule") not in (None, "", "daily", "weekly", "monthly", "yearly"):
        abort(400, "Невідоме правило повторення")
    if "title" in data and not str(data.get("title") or "").strip():
        abort(400, "Назва не може бути порожньою")


@app.route("/api/health")
def health():
    return jsonify({"app": APP_ID, "version": APP_VERSION})


# ---------------------------------------------------------------------------
# Сторінка
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------------------------
# Люди
# ---------------------------------------------------------------------------
@app.route("/api/people", methods=["GET"])
def list_people():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM people ORDER BY name COLLATE NOCASE").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/people", methods=["POST"])
def create_person():
    data = _json_body()
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Ім'я обов'язкове"}), 400
    contact = (data.get("contact") or "").strip()
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO people (name, contact, created_at) VALUES (?, ?, ?)",
            (name, contact, datetime.now().isoformat(timespec="seconds")),
        )
        person_id = cur.lastrowid
    log_event("PERSON_CREATE", f"id={person_id} name={name}")
    return jsonify({"id": person_id, "name": name, "contact": contact}), 201


@app.route("/api/people/<int:person_id>", methods=["DELETE"])
def delete_person(person_id):
    with get_db() as conn:
        conn.execute("DELETE FROM people WHERE id = ?", (person_id,))
    log_event("PERSON_DELETE", f"id={person_id}")
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Плани / події
# ---------------------------------------------------------------------------
def _row_to_event(row, checklist):
    d = dict(row)
    d["checklist"] = checklist
    return d


def _parse_date(s: str) -> _date:
    y, m, d = map(int, s.split("-"))
    return _date(y, m, d)


def _checklist_for(conn, event_id):
    rows = conn.execute(
        "SELECT * FROM checklist_items WHERE event_id = ? ORDER BY position, id",
        (event_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _expand_events_in_range(start, end):
    """Повертає всі події в діапазоні [start, end]: звичайні записи як є, а
    повторювані серії — розгорнутими в конкретні дати-екземпляри згідно з
    правилом повторення, з урахуванням дат, виключених для цієї серії
    (recurrence_exceptions — записи, "відв'язані" в окремі події)."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE (recurrence_rule = '' OR recurrence_rule IS NULL) "
            "AND date BETWEEN ? AND ? ORDER BY date, time",
            (start, end),
        ).fetchall()
        result = [_row_to_event(r, _checklist_for(conn, r["id"])) for r in rows]

        series_rows = conn.execute(
            "SELECT * FROM events WHERE recurrence_rule != '' AND recurrence_rule IS NOT NULL "
            "AND date <= ? AND (recurrence_end_date = '' OR recurrence_end_date IS NULL OR recurrence_end_date >= ?)",
            (end, start),
        ).fetchall()

        range_start = _parse_date(start)
        range_end = _parse_date(end)
        for srow in series_rows:
            series = dict(srow)
            exceptions = {x for x in (series.get("recurrence_exceptions") or "").split(",") if x}
            weekdays = [int(x) for x in (series.get("recurrence_weekdays") or "").split(",") if x != ""]
            anchor = _parse_date(series["date"])
            end_date = _parse_date(series["recurrence_end_date"]) if series.get("recurrence_end_date") else None
            count = series.get("recurrence_count") or 0

            occ_dates = generate_occurrences(
                anchor, series["recurrence_rule"], series.get("recurrence_interval") or 1,
                end_date, count, weekdays, range_start, range_end,
            )
            series_checklist = _checklist_for(conn, series["id"])
            for d in occ_dates:
                d_iso = d.isoformat()
                if d_iso in exceptions:
                    continue
                occ = dict(series)
                occ["date"] = d_iso
                occ["is_recurring"] = True
                occ["checklist"] = series_checklist
                result.append(occ)

    result.sort(key=lambda e: (e["date"], e.get("time") or ""))
    return result


@app.route("/api/events", methods=["GET"])
def list_events():
    start = request.args.get("start")
    end = request.args.get("end")
    if start and end:
        if not (_valid_date(start) and _valid_date(end)):
            abort(400, "Некоректний діапазон дат")
        return jsonify(_expand_events_in_range(start, end))
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM events ORDER BY date, time").fetchall()
        result = [_row_to_event(r, _checklist_for(conn, r["id"])) for r in rows]
    return jsonify(result)


@app.route("/api/events/<int:event_id>", methods=["GET"])
def get_event(event_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if not row:
            return jsonify({"error": "Не знайдено"}), 404
        return jsonify(_row_to_event(row, _checklist_for(conn, event_id)))


@app.route("/api/events", methods=["POST"])
def create_event():
    data = _json_body()
    title = (data.get("title") or "").strip()
    date = (data.get("date") or "").strip()
    if not title or not date:
        return jsonify({"error": "Потрібні щонайменше назва і дата"}), 400
    _check_event_fields(data, partial=False)
    interval = _int(data.get("recurrence_interval"), 1, 1, 999)
    rcount = _int(data.get("recurrence_count"), 0, 0, 10000)

    now = datetime.now().isoformat(timespec="seconds")
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO events
               (title, description, date, time, tags, person_id, color,
                reminder_at, completed, recurrence_rule, recurrence_interval,
                recurrence_end_date, recurrence_count, recurrence_weekdays,
                recurrence_exceptions, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, '', ?, ?)""",
            (
                title,
                data.get("description", ""),
                date,
                data.get("time", ""),
                data.get("tags", ""),
                data.get("person_id") or None,
                data.get("color", "#3B5BDB"),
                data.get("reminder_at", ""),
                data.get("recurrence_rule", "") or "",
                interval,
                data.get("recurrence_end_date", "") or "",
                rcount,
                data.get("recurrence_weekdays", "") or "",
                now,
                now,
            ),
        )
        event_id = cur.lastrowid
        for i, item in enumerate(data.get("checklist", [])):
            text = (item.get("text") if isinstance(item, dict) else item) or ""
            checked = 1 if isinstance(item, dict) and item.get("checked") else 0
            text = text.strip()
            if text:
                conn.execute(
                    "INSERT INTO checklist_items (event_id, text, checked, position) VALUES (?, ?, ?, ?)",
                    (event_id, text, checked, i),
                )
        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        result = _row_to_event(row, _checklist_for(conn, event_id))
    log_event("EVENT_CREATE", f"id={event_id} title={title!r} date={date} recurring={bool(data.get('recurrence_rule'))}")
    return jsonify(result), 201


@app.route("/api/events/<int:event_id>", methods=["PUT"])
def update_event(event_id):
    data = _json_body()
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Не знайдено"}), 404
        _check_event_fields(data, partial=True)

        fields = ["title", "description", "date", "time", "tags", "person_id", "color", "reminder_at",
                  "recurrence_rule", "recurrence_end_date", "recurrence_weekdays"]
        updates = {f: data[f] for f in fields if f in data}
        if "completed" in data:
            updates["completed"] = 1 if data["completed"] else 0
        if "recurrence_interval" in data:
            updates["recurrence_interval"] = _int(data["recurrence_interval"], 1, 1, 999)
        if "recurrence_count" in data:
            updates["recurrence_count"] = _int(data["recurrence_count"], 0, 0, 10000)
        moved = "date" in updates and updates["date"] != existing["date"]

        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            values = list(updates.values()) + [datetime.now().isoformat(timespec="seconds"), event_id]
            conn.execute(f"UPDATE events SET {set_clause}, updated_at = ? WHERE id = ?", values)

        if "checklist" in data:
            conn.execute("DELETE FROM checklist_items WHERE event_id = ?", (event_id,))
            for i, item in enumerate(data["checklist"]):
                text = (item.get("text") if isinstance(item, dict) else item) or ""
                checked = 1 if isinstance(item, dict) and item.get("checked") else 0
                text = text.strip()
                if text:
                    conn.execute(
                        "INSERT INTO checklist_items (event_id, text, checked, position) VALUES (?, ?, ?, ?)",
                        (event_id, text, checked, i),
                    )

        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        result = _row_to_event(row, _checklist_for(conn, event_id))

    if moved:
        log_event("EVENT_MOVE", f"id={event_id} {existing['date']} -> {updates['date']}")
    else:
        log_event("EVENT_UPDATE", f"id={event_id} title={result['title']!r}")
    return jsonify(result)


@app.route("/api/events/<int:event_id>/move", methods=["POST"])
def move_event(event_id):
    data = _json_body()
    new_date = (data.get("date") or "").strip()
    if not _valid_date(new_date):
        return jsonify({"error": "Потрібна коректна нова дата"}), 400
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Не знайдено"}), 404
        conn.execute(
            "UPDATE events SET date = ?, updated_at = ? WHERE id = ?",
            (new_date, datetime.now().isoformat(timespec="seconds"), event_id),
        )
    log_event("EVENT_MOVE", f"id={event_id} {existing['date']} -> {new_date}")
    return jsonify({"ok": True})


@app.route("/api/events/<int:event_id>/complete", methods=["POST"])
def toggle_complete(event_id):
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Не знайдено"}), 404
        new_val = 0 if existing["completed"] else 1
        conn.execute(
            "UPDATE events SET completed = ?, updated_at = ? WHERE id = ?",
            (new_val, datetime.now().isoformat(timespec="seconds"), event_id),
        )
    log_event("EVENT_COMPLETE_TOGGLE", f"id={event_id} completed={bool(new_val)}")
    return jsonify({"ok": True, "completed": bool(new_val)})


@app.route("/api/events/<int:event_id>", methods=["DELETE"])
def delete_event(event_id):
    with get_db() as conn:
        row = conn.execute("SELECT title FROM events WHERE id = ?", (event_id,)).fetchone()
        conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
    log_event("EVENT_DELETE", f"id={event_id} title={row['title'] if row else '?'!r}")
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Окремі екземпляри повторюваної події
# ---------------------------------------------------------------------------
@app.route("/api/events/<int:event_id>/occurrence/skip", methods=["POST"])
def skip_occurrence(event_id):
    """Видалити тільки один конкретний запис серії, не чіпаючи решту."""
    data = _json_body()
    occ_date = (data.get("occurrence_date") or "").strip()
    if not _valid_date(occ_date):
        return jsonify({"error": "Потрібна коректна occurrence_date"}), 400
    with get_db() as conn:
        row = conn.execute("SELECT recurrence_exceptions FROM events WHERE id = ?", (event_id,)).fetchone()
        if not row:
            return jsonify({"error": "Не знайдено"}), 404
        existing = {x for x in (row["recurrence_exceptions"] or "").split(",") if x}
        existing.add(occ_date)
        conn.execute(
            "UPDATE events SET recurrence_exceptions = ?, updated_at = ? WHERE id = ?",
            (",".join(sorted(existing)), datetime.now().isoformat(timespec="seconds"), event_id),
        )
    log_event("EVENT_OCCURRENCE_SKIP", f"series_id={event_id} date={occ_date}")
    return jsonify({"ok": True})


@app.route("/api/events/<int:event_id>/occurrence/detach", methods=["POST"])
def detach_occurrence(event_id):
    """"Відв'язати" один конкретний запис серії в окрему звичайну подію —
    використовується для перенесення (drag&drop), позначення виконаним чи
    редагування деталей лише одного дня повторюваної події. Оригінальна дата
    виключається із серії (recurrence_exceptions), а нова подія успадковує
    поля серії, які явно не передані в запиті."""
    data = _json_body()
    occ_date = (data.get("occurrence_date") or "").strip()
    if not _valid_date(occ_date):
        return jsonify({"error": "Потрібна коректна occurrence_date"}), 400

    with get_db() as conn:
        srow = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if not srow:
            return jsonify({"error": "Не знайдено"}), 404
        series = dict(srow)

        existing = {x for x in (series.get("recurrence_exceptions") or "").split(",") if x}
        existing.add(occ_date)
        conn.execute(
            "UPDATE events SET recurrence_exceptions = ?, updated_at = ? WHERE id = ?",
            (",".join(sorted(existing)), datetime.now().isoformat(timespec="seconds"), event_id),
        )

        new_date = data.get("date") or occ_date
        now = datetime.now().isoformat(timespec="seconds")
        cur = conn.execute(
            """INSERT INTO events
               (title, description, date, time, tags, person_id, color,
                reminder_at, completed, recurrence_rule, recurrence_interval,
                recurrence_end_date, recurrence_count, recurrence_weekdays,
                recurrence_exceptions, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', 1, '', 0, '', '', ?, ?)""",
            (
                data.get("title", series["title"]),
                data.get("description", series["description"]),
                new_date,
                data.get("time", series["time"]),
                data.get("tags", series["tags"]),
                data.get("person_id", series["person_id"]),
                data.get("color", series["color"]),
                data.get("reminder_at", series["reminder_at"]),
                1 if data.get("completed") else 0,
                now, now,
            ),
        )
        new_id = cur.lastrowid

        checklist_source = data.get("checklist")
        if checklist_source is None:
            checklist_source = _checklist_for(conn, event_id)
        for i, item in enumerate(checklist_source):
            text = (item.get("text") if isinstance(item, dict) else item) or ""
            checked = 1 if isinstance(item, dict) and item.get("checked") else 0
            text = text.strip()
            if text:
                conn.execute(
                    "INSERT INTO checklist_items (event_id, text, checked, position) VALUES (?, ?, ?, ?)",
                    (new_id, text, checked, i),
                )

        row = conn.execute("SELECT * FROM events WHERE id = ?", (new_id,)).fetchone()
        result = _row_to_event(row, _checklist_for(conn, new_id))

    log_event("EVENT_OCCURRENCE_DETACH", f"series_id={event_id} occurrence={occ_date} new_id={new_id} new_date={new_date}")
    return jsonify(result), 201


# ---------------------------------------------------------------------------
# Пункти списку речей/підзадач (можна викреслювати окремо від плану)
# ---------------------------------------------------------------------------
@app.route("/api/checklist/<int:item_id>/toggle", methods=["POST"])
def toggle_checklist_item(item_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM checklist_items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return jsonify({"error": "Не знайдено"}), 404
        new_val = 0 if row["checked"] else 1
        conn.execute("UPDATE checklist_items SET checked = ? WHERE id = ?", (new_val, item_id))
    log_event("CHECKLIST_TOGGLE", f"item_id={item_id} checked={bool(new_val)}")
    return jsonify({"ok": True, "checked": bool(new_val)})


@app.route("/api/checklist/<int:item_id>", methods=["DELETE"])
def delete_checklist_item(item_id):
    with get_db() as conn:
        conn.execute("DELETE FROM checklist_items WHERE id = ?", (item_id,))
    log_event("CHECKLIST_DELETE", f"item_id={item_id}")
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Друк / експорт у PDF та Word
# ---------------------------------------------------------------------------
def _events_for_export(start, end):
    events = _expand_events_in_range(start, end)
    person_ids = {e["person_id"] for e in events if e.get("person_id")}
    names = {}
    if person_ids:
        with get_db() as conn:
            placeholders = ",".join("?" * len(person_ids))
            rows = conn.execute(
                f"SELECT id, name FROM people WHERE id IN ({placeholders})", tuple(person_ids)
            ).fetchall()
            names = {r["id"]: r["name"] for r in rows}
    for e in events:
        e["person_name"] = names.get(e.get("person_id"))
    return events


@app.route("/api/export/pdf", methods=["GET"])
def export_pdf():
    start = request.args.get("start")
    end = request.args.get("end")
    title = request.args.get("title") or "Календар"
    if not (_valid_date(start) and _valid_date(end)):
        return jsonify({"error": "Потрібні коректні параметри start і end"}), 400
    events = _events_for_export(start, end)
    buf = build_pdf(title, events)
    log_event("EXPORT_PDF", f"{start}..{end} title={title!r} events={len(events)}")
    return send_file(
        buf, mimetype="application/pdf", as_attachment=True,
        download_name=f"calendar_{start}_{end}.pdf",
    )


@app.route("/api/export/docx", methods=["GET"])
def export_docx():
    start = request.args.get("start")
    end = request.args.get("end")
    title = request.args.get("title") or "Календар"
    if not (_valid_date(start) and _valid_date(end)):
        return jsonify({"error": "Потрібні коректні параметри start і end"}), 400
    events = _events_for_export(start, end)
    buf = build_docx(title, events)
    log_event("EXPORT_DOCX", f"{start}..{end} title={title!r} events={len(events)}")
    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        as_attachment=True,
        download_name=f"calendar_{start}_{end}.docx",
    )


# ---------------------------------------------------------------------------
# Сервер, одна копія, порт
# ---------------------------------------------------------------------------
HOST = "127.0.0.1"
PREFERRED_PORT = 5000
SERVER_FILE = os.path.join(DATA_DIR, "server.json")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
FROZEN = getattr(sys, "frozen", False)

_server = None
_icon = None
_port = PREFERRED_PORT


def _url():
    return f"http://{HOST}:{_port}"


def _is_our_server(port: int) -> bool:
    """Чи працює на цьому порту саме календар (а не інша програма)."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8")).get("app") == APP_ID
    except Exception:
        return False


def _running_instance_port():
    ports = []
    try:
        with open(SERVER_FILE, encoding="utf-8") as f:
            ports.append(int(json.load(f)["port"]))
    except Exception:
        pass
    ports.append(PREFERRED_PORT)
    for p in dict.fromkeys(ports):
        if _is_our_server(p):
            return p
    return None


def _make_server():
    """Порт 5000, а якщо його зайняла інша програма — 51730…51739 (або будь-який вільний)."""
    from werkzeug.serving import make_server
    # сталі запасні порти: налаштування інтерфейсу в браузері прив'язані до адреси й не губляться
    for port in (PREFERRED_PORT, *range(51730, 51740), 0):
        if port and not _port_free(port):
            continue
        try:
            return make_server(HOST, port, app, threaded=True)
        except (OSError, SystemExit):     # werkzeug при зайнятому порту викликає sys.exit
            continue
    raise RuntimeError("Не вдалося запустити локальний сервер")


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


# ---------------------------------------------------------------------------
# Вікно календаря: окреме вікно-застосунок Edge/Chrome (без вкладок і адресного рядка),
# якщо такого браузера немає — звичайний браузер за замовчуванням.
# ---------------------------------------------------------------------------
def _app_browser():
    cands = []
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    for c in cands:
        if os.path.exists(c):
            return c
    return shutil.which("msedge") or shutil.which("chrome")


def _open_browser(icon=None, item=None):
    url = _url()
    exe = _app_browser() if sys.platform.startswith("win") else None
    try:
        if exe:
            subprocess.Popen([exe, f"--app={url}", "--window-size=1280,860"], close_fds=True)
        else:
            webbrowser.open(url)
    except Exception:
        webbrowser.open(url)
    log_event("TRAY_OPEN", "Відкрито календар")


def _open_data_folder(icon=None, item=None):
    try:
        if sys.platform.startswith("win"):
            os.startfile(DATA_DIR)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", DATA_DIR])
        else:
            subprocess.Popen(["xdg-open", DATA_DIR])
    except Exception as exc:
        log_event("TRAY_ERROR", f"Не вдалося відкрити теку даних: {exc}")


def _notify(title, text):
    try:
        if _icon is not None:
            _icon.notify(text, title)
    except Exception as exc:
        log_event("TRAY_ERROR", f"Сповіщення не показано: {exc}")


def _backup_now(icon=None, item=None):
    try:
        path = dbmod.make_backup()
        _notify("Календар", f"Резервну копію збережено:\n{os.path.basename(path)}")
    except Exception as exc:
        _notify("Календар — помилка", f"Не вдалося створити копію: {exc}")


def _restore(icon=None, item=None):
    """Вибір файлу копії й відновлення (з підтвердженням і запобіжною копією поточних даних)."""
    import tkinter as tk
    from tkinter import filedialog, messagebox
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        path = filedialog.askopenfilename(parent=root, title="Оберіть резервну копію календаря",
                                          initialdir=dbmod.BACKUP_DIR if os.path.isdir(dbmod.BACKUP_DIR) else DATA_DIR,
                                          filetypes=[("Копії календаря", "*.db"), ("Усі файли", "*.*")])
        if not path:
            return
        try:
            n = dbmod.validate_backup(path)
        except ValueError as exc:
            messagebox.showerror("Календар", f"Файл не підходить: {exc}", parent=root)
            return
        if not messagebox.askyesno("Відновити дані?",
                                   f"Замінити поточні дані копією «{os.path.basename(path)}» (подій: {n})?\n\n"
                                   "Поточний стан буде збережено як окрему копію before_restore_….",
                                   parent=root):
            return
        dbmod.restore_backup_file(path)
        messagebox.showinfo("Календар", "Дані відновлено. Оновіть сторінку календаря (F5).", parent=root)
    except Exception as exc:
        dbmod.logger.error("Відновлення:\n%s", traceback.format_exc())
        messagebox.showerror("Календар", f"Не вдалося відновити: {exc}", parent=root)
    finally:
        root.destroy()


# ---------------------------------------------------------------------------
# Автозапуск з Windows
# ---------------------------------------------------------------------------
def _autostart_command():
    if FROZEN:
        return f'"{sys.executable}" --tray'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw if os.path.exists(pyw) else sys.executable}" "{os.path.abspath(__file__)}" --tray'


def _autostart_enabled(item=None) -> bool:
    if not sys.platform.startswith("win"):
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_ID)
            return True
    except OSError:
        return False


def _set_autostart(enabled: bool):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, _autostart_command())
        else:
            try:
                winreg.DeleteValue(k, APP_ID)
            except FileNotFoundError:
                pass


def _toggle_autostart(icon=None, item=None):
    try:
        _set_autostart(not _autostart_enabled())
        log_event("AUTOSTART", f"enabled={_autostart_enabled()}")
    except OSError as exc:
        _notify("Календар — помилка", f"Автозапуск: {exc}")


# ---------------------------------------------------------------------------
# Нагадування — працюють і без відкритого вікна календаря (сповіщення Windows з трею)
# ---------------------------------------------------------------------------
def due_reminders(now: datetime):
    """Нагадування, час яких настав (за останню добу) і які ще не показано."""
    now_s = now.strftime("%Y-%m-%dT%H:%M:%S")
    since = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    with get_db() as conn:
        rows = conn.execute(
            "SELECT e.id, e.title, e.date, e.time, e.reminder_at FROM events e "
            "WHERE e.reminder_at != '' AND e.reminder_at IS NOT NULL AND e.completed = 0 "
            "AND e.reminder_at <= ? AND e.reminder_at >= ? "
            "AND NOT EXISTS (SELECT 1 FROM reminders_sent r WHERE r.event_id = e.id AND r.reminder_at = e.reminder_at)",
            (now_s, since)).fetchall()
    return [dict(r) for r in rows]


def mark_reminded(ev):
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO reminders_sent (event_id, reminder_at, sent_at) VALUES (?, ?, ?)",
                     (ev["id"], ev["reminder_at"], datetime.now().isoformat(timespec="seconds")))


def _reminder_loop(stop: threading.Event):
    while not stop.wait(20):
        try:
            for ev in due_reminders(datetime.now()):
                when = f"{ev['date']} {ev['time']}".strip()
                _notify("⏰ Нагадування", f"{ev['title']}\n{when}")
                mark_reminded(ev)
                log_event("REMINDER", f"id={ev['id']} at={ev['reminder_at']}")
        except Exception:
            dbmod.logger.error("Нагадування:\n%s", traceback.format_exc())


# ---------------------------------------------------------------------------
# Трей
# ---------------------------------------------------------------------------
def _make_tray_image():
    """Іконка з файлу програми; якщо його немає — малюємо календарик."""
    from PIL import Image, ImageDraw
    ico = os.path.join(RESOURCE_DIR, "favicon.ico")
    try:
        if os.path.exists(ico):
            return Image.open(ico).convert("RGBA")
    except Exception:
        pass
    size = 64
    accent = (59, 91, 219, 255)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([6, 12, size - 6, size - 6], radius=8, fill=(255, 255, 255, 255), outline=accent, width=3)
    d.rectangle([6, 12, size - 6, 24], fill=accent)
    d.rectangle([18, 4, 23, 17], fill=accent)
    d.rectangle([size - 23, 4, size - 18, 17], fill=accent)
    d.ellipse([size // 2 - 5, size // 2 + 2, size // 2 + 5, size // 2 + 12], fill=accent)
    return img


def _quit_app(icon=None, item=None):
    log_event("SYSTEM_STOP", "Застосунок закрито через трей")
    if _server is not None:
        threading.Thread(target=_server.shutdown, daemon=True).start()
    try:
        os.remove(SERVER_FILE)
    except OSError:
        pass
    if icon is not None:
        icon.stop()


def _run_tray():
    global _icon
    import pystray
    menu = pystray.Menu(
        pystray.MenuItem("Відкрити календар", _open_browser, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Зробити резервну копію", _backup_now),
        pystray.MenuItem("Відновити з копії…", lambda i, it: threading.Thread(target=_restore, daemon=True).start()),
        pystray.MenuItem("Тека з даними", _open_data_folder),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Запускати разом з Windows", _toggle_autostart, checked=_autostart_enabled,
                         visible=sys.platform.startswith("win")),
        pystray.MenuItem(f"Календар v{APP_VERSION}", None, enabled=False),
        pystray.MenuItem("Вийти", _quit_app),
    )
    _icon = pystray.Icon(APP_ID, _make_tray_image(), "Календар", menu)
    _icon.run()


def main():
    global _server, _port
    tray_only = "--tray" in sys.argv
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CalendarApp.Local")
        except Exception:
            pass

    running = _running_instance_port()
    if running:
        # Повторний запуск (ярлик, меню Пуск) — просто відкриваємо вже запущений календар
        _port = running
        log_event("SYSTEM_START", "Повторний запуск — відкриваю наявний календар")
        if not tray_only:
            _open_browser()
        return

    init_db()
    try:
        dbmod.auto_backup()
    except Exception:
        dbmod.logger.error("Автокопія:\n%s", traceback.format_exc())

    _server = _make_server()
    _port = _server.server_port
    with open(SERVER_FILE, "w", encoding="utf-8") as f:
        json.dump({"port": _port, "pid": os.getpid()}, f)
    log_event("SYSTEM_START", f"Календар v{APP_VERSION} запускається на {_url()}")

    threading.Thread(target=_server.serve_forever, daemon=True, name="http").start()
    stop = threading.Event()
    threading.Thread(target=_reminder_loop, args=(stop,), daemon=True, name="reminders").start()
    if not tray_only:
        threading.Timer(0.8, _open_browser).start()
    try:
        _run_tray()
    finally:
        stop.set()
        if _server is not None:
            try:
                _server.shutdown()
            except Exception:
                pass


if __name__ == "__main__":
    main()
