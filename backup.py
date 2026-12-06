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

from db import DB_PATH, BACKUP_DIR, log_event, make_backup as _make, restore_backup_file


def make_backup():
    if not os.path.exists(DB_PATH):
        print("База даних ще не створена — немає чого копіювати. Спочатку запустіть застосунок.")
        return
    dest = _make()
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
    try:
        restore_backup_file(os.path.join(BACKUP_DIR, chosen))
    except ValueError as exc:
        print(f"Не вдалося відновити: {exc}")
        return
    print(f"Готово! База даних відновлена з копії {chosen}.")
    print("Перезапустіть застосунок (start.bat), щоб побачити відновлені дані.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "restore":
        restore_backup()
    else:
        make_backup()
