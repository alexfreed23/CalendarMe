"""
Шар роботи з локальною базою даних SQLite.

Важливо: файл бази даних і логів свідомо зберігається ПОЗА папкою з кодом
застосунку (у стандартній користувацькій директорії даних). Завдяки цьому
оновлення застосунку — це просто заміна файлів коду новою версією: дані
(плани, люди, журнал) ніколи не губляться і не потребують ручного бекапу
перед оновленням.

Схема бази даних версіонується (MIGRATIONS нижче). При кожному запуску
автоматично накочуються лише ті міграції, яких ще не було застосовано —
безпечно для вже існуючих баз даних користувачів.
"""
import sqlite3
import logging
import logging.handlers
import os
import shutil
import sys
from datetime import datetime
from contextlib import contextmanager

APP_VERSION = "1.2.1"

CODE_DIR = os.path.dirname(os.path.abspath(__file__))
# Ресурси (templates/static) — поруч із кодом або всередині зібраної програми (PyInstaller)
RESOURCE_DIR = getattr(sys, "_MEIPASS", CODE_DIR)


def _user_data_dir() -> str:
    """Стандартна папка для даних користувача — не залежить від того,
    куди розпаковано/переміщено код застосунку. Для тестів — змінна CALENDAR_DATA_DIR."""
    env = os.environ.get("CALENDAR_DATA_DIR")
    if env:
        os.makedirs(env, exist_ok=True)
        return env
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    d = os.path.join(base, "CalendarApp")
    os.makedirs(d, exist_ok=True)
    return d


DATA_DIR = _user_data_dir()
DB_PATH = os.path.join(DATA_DIR, "calendar.db")
LOG_PATH = os.path.join(DATA_DIR, "app.log")
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

# Якщо в користувача лишилась база зі старої версії застосунку (коли вона ще
# зберігалась усередині папки з кодом) — переносимо її автоматично один раз,
# щоб не втратити наявні плани при оновленні до цієї версії.
_legacy_db = os.path.join(CODE_DIR, "data", "calendar.db")
if os.path.exists(_legacy_db) and not os.path.exists(DB_PATH):
    shutil.copy2(_legacy_db, DB_PATH)

# ---------------------------------------------------------------------------
# Логування. Пишемо у файл з ротацією, щоб журнал не розростався безконтрольно.
# Фіксуємо кожну значущу подію: створення/зміну/видалення планів, перенесення
# дат, роботу зі списком речей, людьми, а також службові події (запуск,
# міграції бази даних).
# ---------------------------------------------------------------------------
logger = logging.getLogger("calendar_app")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.handlers.RotatingFileHandler(
        LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    # Свідомо БЕЗ StreamHandler: усе логування — лише у файл, ніякого
    # виводу в консоль (застосунок працює у фоні, без консольного вікна).


def attach_file_logging(logger_name: str, level: int = logging.WARNING):
    """Підключити сторонній логер (наприклад, Flask/Werkzeug) до того ж
    файлового журналу й вимкнути його типовий вивід у консоль."""
    other = logging.getLogger(logger_name)
    other.handlers = []
    other.setLevel(level)
    other.propagate = False
    for h in logger.handlers:
        other.addHandler(h)


def log_event(action: str, details: str = ""):
    """Записати подію в лог-файл. Свідомо НЕ пишемо це в базу даних і ніде
    не показуємо в інтерфейсі застосунку — весь журнал живе лише у файлі
    app.log в теці даних, як окремий технічний журнал для розробника/адміна."""
    logger.info("%s | %s", action, details)


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Міграції. Кожна — окрема версія з незалежним SQL-скриптом. Не редагувати
# вже опубліковані міграції заднім числом — для нових змін схеми додавати
# НОВУ міграцію з наступним номером у кінець списку.
# ---------------------------------------------------------------------------
MIGRATIONS = [
    (1, "Початкова схема", """
        CREATE TABLE IF NOT EXISTS people (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            contact TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            date TEXT NOT NULL,
            time TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            person_id INTEGER,
            color TEXT DEFAULT '#3B5BDB',
            reminder_at TEXT DEFAULT '',
            completed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (person_id) REFERENCES people(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS checklist_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            checked INTEGER NOT NULL DEFAULT 0,
            position INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_events_date ON events(date);
        CREATE INDEX IF NOT EXISTS idx_checklist_event ON checklist_items(event_id);
    """),
    # Наступні зміни бази даних додавати сюди новими кортежами (3, "...", "..."),
    # і так далі. Вони застосуються автоматично при наступному запуску
    # застосунку — окремо нічого накочувати не треба.
    (2, "Повторювані події", """
        ALTER TABLE events ADD COLUMN recurrence_rule TEXT DEFAULT '';
        ALTER TABLE events ADD COLUMN recurrence_interval INTEGER DEFAULT 1;
        ALTER TABLE events ADD COLUMN recurrence_end_date TEXT DEFAULT '';
        ALTER TABLE events ADD COLUMN recurrence_count INTEGER DEFAULT 0;
        ALTER TABLE events ADD COLUMN recurrence_weekdays TEXT DEFAULT '';
        ALTER TABLE events ADD COLUMN recurrence_exceptions TEXT DEFAULT '';
    """),
    (3, "Журнал показаних нагадувань", """
        CREATE TABLE IF NOT EXISTS reminders_sent (
            event_id INTEGER NOT NULL,
            reminder_at TEXT NOT NULL,
            sent_at TEXT NOT NULL,
            PRIMARY KEY (event_id, reminder_at)
        );
    """),
]


def _current_schema_version(conn) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT version FROM schema_version LIMIT 1").fetchone()
    return row["version"] if row else 0


def migrate():
    """Накотити всі ще не застосовані міграції. Безпечно викликати щоразу
    при запуску застосунку."""
    applied = []
    with get_db() as conn:
        current = _current_schema_version(conn)
        for version, description, sql in sorted(MIGRATIONS, key=lambda m: m[0]):
            if version <= current:
                continue
            conn.executescript(sql)
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
            current = version
            applied.append((version, description))
    # Пишемо в activity_log ПІСЛЯ закриття з'єднання-міграції, щоб уникнути
    # блокування SQLite при записі логу з другого з'єднання під час
    # незавершеної транзакції.
    for version, description in applied:
        log_event("DB_MIGRATION", f"Застосовано версію {version}: {description}")
    if not applied:
        logger.info("Схема бази даних актуальна (версія %s)", _read_schema_version())


def _read_schema_version():
    with get_db() as conn:
        return _current_schema_version(conn)


def init_db():
    migrate()
    log_event("SYSTEM_START", f"Застосунок v{APP_VERSION} запущено. База даних: {DB_PATH}")


# ---------------------------------------------------------------------------
# Резервні копії. Через SQLite backup API — коректна копія навіть під час роботи.
# ---------------------------------------------------------------------------
BACKUP_DIR = os.path.join(DATA_DIR, "backups")


def make_backup(prefix: str = "calendar") -> str:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    dest = os.path.join(BACKUP_DIR, f"{prefix}_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.db")
    src = sqlite3.connect(DB_PATH, timeout=10)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    log_event("DB_BACKUP", f"Створено резервну копію: {dest}")
    return dest


def auto_backup(keep: int = 30):
    """Раз на добу при запуску — копія бази; зберігаємо останні `keep` автокопій."""
    if not os.path.exists(DB_PATH):
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    autos = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("auto_") and f.endswith(".db"))
    if any(f.startswith(f"auto_{today}") for f in autos):
        return
    make_backup("auto")
    autos = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("auto_") and f.endswith(".db"))
    for old in autos[:-keep]:
        try:
            os.remove(os.path.join(BACKUP_DIR, old))   # лише наші автокопії, ручні не чіпаємо
        except OSError:
            pass


def validate_backup(path: str) -> int:
    """Перевіряє, що файл — база календаря. Повертає кількість подій."""
    conn = sqlite3.connect(f"file:{path.replace(os.sep, '/')}?mode=ro", uri=True)
    try:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("файл пошкоджено")
        return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"це не база календаря ({exc})") from None
    finally:
        conn.close()


def restore_backup_file(path: str) -> str:
    """Відновлює базу з копії (перед цим зберігає поточний стан). Повертає шлях запобіжної копії."""
    validate_backup(path)
    safety = make_backup("before_restore")
    src = sqlite3.connect(path)
    try:
        dst = sqlite3.connect(DB_PATH, timeout=10)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    migrate()
    log_event("DB_RESTORE", f"Відновлено з копії: {path}")
    return safety
