r"""
Повна збірка Календаря: exe + інсталятор.

    py -3.13 packaging\build.py          (або подвійний клік по build.bat)
    py -3.13 packaging\build.py --bump patch     1.2.1 -> наступна patch-версія (виправлення) і зібрати
    py -3.13 packaging\build.py --bump minor     нові можливості
    py -3.13 packaging\build.py --set X.Y.Z      задати версію
    py -3.13 packaging\build.py --version-only   лише записати версію у файли, без збирання

Версія — в одному місці: APP_VERSION у db.py. Звідти вона потрапляє у властивості exe
(version_info.txt), в інсталятор (Calendar.iss) і в назву файлу інсталятора.

Кроки: окреме середовище .venv-build -> залежності -> PyInstaller
-> інсталятор Inno Setup (якщо встановлено). Результат: dist\Calendar\ та installer_output\*.exe
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

APP = "Calendar"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VENV = ROOT / ".venv-build"
PY = VENV / "Scripts" / "python.exe"
VERSION_FILE = ROOT / "db.py"
DEPS = ["-r", str(ROOT / "requirements.txt"), "pyinstaller>=6.10", "pytest"]


def run(cmd):
    print(">>", " ".join(map(str, cmd)), flush=True)
    subprocess.run(list(map(str, cmd)), check=True, cwd=ROOT)


def find_iscc():
    for base in (os.environ.get("LOCALAPPDATA", "") + r"\Programs", os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("ProgramFiles", "")):
        for name in ("Inno Setup 7", "Inno Setup 6"):
            p = Path(base) / name / "ISCC.exe"
            if base and p.exists():
                return p
    w = shutil.which("ISCC")
    return Path(w) if w else None


def _read(p: Path, enc: str = "utf-8") -> str:
    return p.read_bytes().decode(enc)          # без перетворення кінців рядків


def _write(p: Path, s: str, enc: str = "utf-8") -> None:
    p.write_bytes(s.encode(enc))


def read_version() -> str:
    m = re.search(r'^APP_VERSION = "(\d+\.\d+\.\d+)"', _read(VERSION_FILE), re.M)
    if not m:
        sys.exit(f"APP_VERSION не знайдено в {VERSION_FILE.name}")
    return m.group(1)


def set_version(v: str) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        sys.exit(f"Неправильна версія: {v} (потрібно X.Y.Z)")
    _write(VERSION_FILE, re.sub(r'^APP_VERSION = "[^"]+"', f'APP_VERSION = "{v}"', _read(VERSION_FILE), count=1, flags=re.M))


def sync_version(v: str) -> None:
    """Підставити версію в інсталятор і властивості exe."""
    a, b, c = (int(x) for x in v.split("."))
    iss = HERE / f"{APP}.iss"
    _write(iss, re.sub(r'#define AppVersion "[^"]+"', f'#define AppVersion "{v}"', _read(iss, "utf-8-sig"), count=1),
           "utf-8-sig")
    vi = HERE / "version_info.txt"
    s = _read(vi)
    s = re.sub(r"filevers=\([^)]*\)", f"filevers=({a}, {b}, {c}, 0)", s)
    s = re.sub(r"prodvers=\([^)]*\)", f"prodvers=({a}, {b}, {c}, 0)", s)
    s = re.sub(r"StringStruct\('(FileVersion|ProductVersion)', '[^']*'\)", lambda m: f"StringStruct('{m.group(1)}', '{v}')", s)
    _write(vi, s)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--bump", choices=("patch", "minor", "major"), help="підняти версію перед збиранням")
    g.add_argument("--set", metavar="X.Y.Z", help="задати версію")
    ap.add_argument("--version-only", action="store_true", help="лише записати версію у файли")
    args = ap.parse_args()
    if args.bump:
        a, b, c = (int(x) for x in read_version().split("."))
        set_version("%d.%d.%d" % {"patch": (a, b, c + 1), "minor": (a, b + 1, 0), "major": (a + 1, 0, 0)}[args.bump])
    elif args.set:
        set_version(args.set)
    version = read_version()
    sync_version(version)
    print("Версія:", version)
    if args.version_only:
        return
    if not PY.exists():
        run([sys.executable, "-m", "venv", VENV])
    run([PY, "-m", "pip", "install", "-q", "--upgrade", "pip"])
    run([PY, "-m", "pip", "install", "-q", *DEPS])
    run([PY, "-m", "pytest", "-q", ROOT / "tests"])  # не збираємо, якщо тести не пройшли
    run([PY, "-m", "PyInstaller", HERE / f"{APP}.spec", "--noconfirm", "--clean",
         "--distpath", ROOT / "dist", "--workpath", ROOT / "build"])
    print("exe:", ROOT / "dist" / APP / f"{APP}.exe")
    iscc = find_iscc()
    if not iscc:
        print("\n[!] Inno Setup не знайдено — інсталятор не створено. https://jrsoftware.org/isdl.php")
        return
    run([iscc, "/Q", HERE / f"{APP}.iss"])
    print("Інсталятор:", *sorted((ROOT / "installer_output").glob("*.exe")), sep="\n  ")


if __name__ == "__main__":
    main()
