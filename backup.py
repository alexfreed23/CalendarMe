"""
Резервне копіювання та відновлення локальної бази даних календаря.

Запуск:
    python backup.py            -> зробити резервну копію
    python backup.py restore    -> обрати й відновити копію зі списку

Копії зберігаються поруч із базою даних, у підпапці "backups", і в базу
не потрапляють — тому їх безпечно тримати довго чи копіювати на флешку/диск.
"""
import os
import shutil
import sys
from datetime import datetime

from db import DB_PATH, DATA_DIR, log_event

BACKUP_DIR = os.path.join(DATA_DIR, "backups")


def make_backup():
    if not os.path.exists(DB_PATH):
        print("База даних ще не створена — немає чого копіювати. Спочатку запустіть застосунок.")
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    dest = os.path.join(BACKUP_DIR, f"calendar_{stamp}.db")
    shutil.copy2(DB_PATH, dest)
    log_event("DB_BACKUP", f"Створено резервну копію: {dest}")
    print(f"Готово! Резервну копію збережено тут:\n{dest}")


def restore_backup():
    if not os.path.isdir(BACKUP_DIR):
        print("Резервних копій ще немає.")
        return
    files = sorted(f for f in os.listdir(BACKUP_DIR) if f.endswith(".db"))
    if not files:
        print("Резервних копій ще немає.")
        return
    print("Доступні резервні копії:")
    for i, f in enumerate(files, 1):
        print(f"  {i}. {f}")
    choice = input("Введіть номер копії для відновлення (або порожньо, щоб скасувати): ").strip()
    if not choice:
        print("Скасовано.")
        return
    try:
        idx = int(choice) - 1
        chosen = files[idx]
    except (ValueError, IndexError):
        print("Невірний номер.")
        return
    if os.path.exists(DB_PATH):
        safety = os.path.join(BACKUP_DIR, f"before_restore_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.db")
        shutil.copy2(DB_PATH, safety)
    shutil.copy2(os.path.join(BACKUP_DIR, chosen), DB_PATH)
    log_event("DB_RESTORE", f"Відновлено з копії: {chosen}")
    print(f"Готово! База даних відновлена з копії {chosen}.")
    print("Перезапустіть застосунок (start.bat), щоб побачити відновлені дані.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "restore":
        restore_backup()
    else:
        make_backup()
