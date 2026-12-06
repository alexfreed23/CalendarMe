#!/bin/bash
# Запуск календаря на macOS/Linux: подвійний клік (якщо дозволено запуск
# скриптів у файловому менеджері) або команда ./start.sh у терміналі.
# Застосунок стартує у фоні (іконка в треї), а це вікно термінала закриється
# автоматично.
cd "$(dirname "$0")"

PYTHON_BIN=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        PYTHON_BIN="$candidate"
        break
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo "Python не знайдено на цьому комп'ютері."
    echo "Встановіть Python 3.10+ з https://www.python.org/downloads/ і запустіть цей файл знову."
    read -p "Натисніть Enter, щоб закрити… "
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "Перше налаштування застосунку, зачекайте хвилину..."
    "$PYTHON_BIN" -m venv .venv
fi

echo "Перевірка та оновлення необхідних компонентів..."
.venv/bin/python -m pip install --disable-pip-version-check -q --upgrade pip
.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt

echo "Календар запускається у фоні — шукайте іконку в треї/рядку меню."
nohup .venv/bin/python app.py >/dev/null 2>&1 &
disown
sleep 1
