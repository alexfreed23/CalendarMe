"""
Легкий локальний веб-календар.
Flask + SQLite + чистий HTML/CSS/JS без важких фронтенд-фреймворків —
щоб додаток впевнено працював на слабких системах.

Запуск: подвійний клік на start.bat (або start.sh).
Застосунок працює у фоні як іконка в треї — окремого консольного вікна
не лишається. Усі події пишуться у файл журналу (calendar_app/app.log
у теці даних), а не в консоль.
"""
from flask import Flask, jsonify, request, render_template, send_file
from datetime import datetime, date as _date
import logging
import os
import socket
import sys
import threading
import webbrowser

from db import get_db, init_db, log_event, attach_file_logging, APP_VERSION, DATA_DIR
from export import build_pdf, build_docx
from recurrence import generate_occurrences

app = Flask(__name__)

# Уся робота Flask/Werkzeug (у т.ч. рядки на кшталт "Running on http://...",
# лог кожного запиту, помилки) повинна йти лише у файл журналу — ніякого
# виводу в консоль чи інтерфейс застосунку.
attach_file_logging("werkzeug", level=logging.WARNING)
attach_file_logging(app.logger.name, level=logging.WARNING)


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
    data = request.get_json(force=True)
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
    data = request.get_json(force=True)
    title = (data.get("title") or "").strip()
    date = (data.get("date") or "").strip()
    if not title or not date:
        return jsonify({"error": "Потрібні щонайменше назва і дата"}), 400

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
                int(data.get("recurrence_interval") or 1),
                data.get("recurrence_end_date", "") or "",
                int(data.get("recurrence_count") or 0),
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
    data = request.get_json(force=True)
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Не знайдено"}), 404

        fields = ["title", "description", "date", "time", "tags", "person_id", "color", "reminder_at",
                  "recurrence_rule", "recurrence_end_date", "recurrence_weekdays"]
        updates = {f: data[f] for f in fields if f in data}
        if "completed" in data:
            updates["completed"] = 1 if data["completed"] else 0
        if "recurrence_interval" in data:
            updates["recurrence_interval"] = int(data["recurrence_interval"] or 1)
        if "recurrence_count" in data:
            updates["recurrence_count"] = int(data["recurrence_count"] or 0)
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
    data = request.get_json(force=True)
    new_date = (data.get("date") or "").strip()
    if not new_date:
        return jsonify({"error": "Потрібна нова дата"}), 400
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
    data = request.get_json(force=True)
    occ_date = (data.get("occurrence_date") or "").strip()
    if not occ_date:
        return jsonify({"error": "Потрібна occurrence_date"}), 400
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
    data = request.get_json(force=True)
    occ_date = (data.get("occurrence_date") or "").strip()
    if not occ_date:
        return jsonify({"error": "Потрібна occurrence_date"}), 400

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
    if not start or not end:
        return jsonify({"error": "Потрібні параметри start і end"}), 400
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
    if not start or not end:
        return jsonify({"error": "Потрібні параметри start і end"}), 400
    events = _events_for_export(start, end)
    buf = build_docx(title, events)
    log_event("EXPORT_DOCX", f"{start}..{end} title={title!r} events={len(events)}")
    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        as_attachment=True,
        download_name=f"calendar_{start}_{end}.docx",
    )


HOST = "127.0.0.1"
PORT = 5000


def _port_busy(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _run_server():
    # threaded=True, один процес, debug=False, без reloader'а — свідомо,
    # щоб не витрачати зайву пам'ять на слабких машинах. Лише localhost.
    app.run(host=HOST, port=PORT, debug=False, threaded=True, use_reloader=False)


def _open_browser(icon=None, item=None):
    webbrowser.open(f"http://{HOST}:{PORT}")
    log_event("TRAY_OPEN", "Відкрито календар у браузері з трею")


def _open_data_folder(icon=None, item=None):
    try:
        if sys.platform.startswith("win"):
            os.startfile(DATA_DIR)  # noqa: S606
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", DATA_DIR])
        else:
            import subprocess
            subprocess.Popen(["xdg-open", DATA_DIR])
    except Exception as exc:
        log_event("TRAY_ERROR", f"Не вдалося відкрити теку даних: {exc}")


def _quit_app(icon, item):
    log_event("SYSTEM_STOP", "Застосунок закрито через трей")
    icon.stop()
    os._exit(0)


def _make_tray_image():
    """Малюємо просту іконку-календар на льоту — без зовнішніх файлів."""
    from PIL import Image, ImageDraw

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


def _run_tray():
    import pystray

    menu = pystray.Menu(
        pystray.MenuItem("Відкрити календар", _open_browser, default=True),
        pystray.MenuItem("Тека з даними", _open_data_folder),
        pystray.MenuItem("Вийти", _quit_app),
    )
    icon = pystray.Icon("calendar_app", _make_tray_image(), "Календар", menu)
    icon.run()


if __name__ == "__main__":
    init_db()

    if _port_busy(HOST, PORT):
        # Застосунок уже запущено (наприклад, повторний подвійний клік по
        # ярлику) — просто відкриваємо ще одну вкладку в уже працюючому
        # сервері замість помилки чи другого процесу/іконки в треї.
        log_event("SYSTEM_START", "Спроба повторного запуску — відкриваю наявний застосунок у браузері")
        webbrowser.open(f"http://{HOST}:{PORT}")
        sys.exit(0)

    log_event("SYSTEM_START", f"Календар v{APP_VERSION} запускається на http://{HOST}:{PORT}")

    server_thread = threading.Thread(target=_run_server, daemon=True)
    server_thread.start()

    threading.Timer(1.2, _open_browser).start()

    # Іконка в треї працює в головному потоці (найнадійніше на macOS/Windows),
    # тримає застосунок живим у фоні після того, як консольне вікно закрилось.
    _run_tray()
