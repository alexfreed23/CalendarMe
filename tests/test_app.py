"""API (перевірка даних, захист), розгортання повторень, експорт PDF / Word, резервна копія та відновлення."""
import os

import db


def _new(client, **kw):
    body = {"title": "Подія", "date": "2026-03-10", **kw}
    r = client.post("/api/events", json=body)
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()


def test_post_without_app_header_or_foreign_host_is_forbidden(app):
    c = app.test_client()
    assert c.post("/api/events", json={"title": "x", "date": "2026-01-01"},
                  environ_base={"HTTP_HOST": "127.0.0.1:5000"}).status_code == 403
    assert c.get("/api/events", base_url="http://evil.example").status_code == 403


def test_validation_rejects_bad_fields(client):
    assert client.post("/api/events", json={"title": "", "date": "2026-01-01"}).status_code == 400
    assert client.post("/api/events", json={"title": "x", "date": "10.03.2026"}).status_code == 400
    assert client.post("/api/events", json={"title": "x", "date": "2026-01-01", "time": "25"}).status_code == 400
    assert client.post("/api/events", json={"title": "x", "date": "2026-01-01", "recurrence_rule": "hourly"}).status_code == 400
    assert client.get("/api/events?start=2026-01-01&end=bad").status_code == 400


def test_recurring_event_expanded_in_range(client):
    _new(client, title="Щопонеділка", date="2026-04-06", recurrence_rule="weekly", recurrence_interval=1)
    r = client.get("/api/events?start=2026-04-01&end=2026-04-30").get_json()
    dates = sorted(e["date"] for e in r if e["title"] == "Щопонеділка")
    assert dates == ["2026-04-06", "2026-04-13", "2026-04-20", "2026-04-27"]


def test_export_pdf_and_docx(client):
    _new(client, title="Для друку", date="2026-05-05")
    pdf = client.get("/api/export/pdf?start=2026-05-01&end=2026-05-31")
    assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"
    docx = client.get("/api/export/docx?start=2026-05-01&end=2026-05-31")
    assert docx.status_code == 200 and docx.data[:2] == b"PK"  # docx — zip-архів


def test_backup_and_restore(client):
    ev = _new(client, title="Збережи мене", date="2026-07-01")
    eid = ev.get("id") or ev.get("event", {}).get("id")
    copy = db.make_backup()
    assert os.path.dirname(copy) == db.BACKUP_DIR and db.validate_backup(copy) >= 1
    assert client.delete(f"/api/events/{eid}").status_code == 200
    assert all(e["title"] != "Збережи мене" for e in client.get("/api/events").get_json())
    safety = db.restore_backup_file(copy)
    assert os.path.basename(safety).startswith("before_restore_")
    assert any(e["title"] == "Збережи мене" for e in client.get("/api/events").get_json())


def test_restore_rejects_non_database(tmp_path):
    bad = tmp_path / "not_a_db.db"
    bad.write_bytes(b"hello")
    try:
        db.restore_backup_file(str(bad))
    except ValueError:
        pass
    else:
        raise AssertionError("мала бути помилка")


def test_auto_backup_once_per_day():
    db.auto_backup()
    n = len([f for f in os.listdir(db.BACKUP_DIR) if f.startswith("auto_")])
    db.auto_backup()
    assert len([f for f in os.listdir(db.BACKUP_DIR) if f.startswith("auto_")]) == n == 1
