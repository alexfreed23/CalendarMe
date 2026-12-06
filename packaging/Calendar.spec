# -*- mode: python ; coding: utf-8 -*-
# Збірка: py -3.13 packaging\build.py
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
a = Analysis(
    [os.path.join(ROOT, "app.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[(os.path.join(ROOT, "templates"), "templates"),
           (os.path.join(ROOT, "static"), "static"),
           (os.path.join(ROOT, "favicon.ico"), ".")],
    hiddenimports=["pystray._win32", "PIL._tkinter_finder"],
    excludes=["numpy", "matplotlib", "PySide6", "PyQt6", "PyQt5", "pandas", "scipy", "IPython", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Calendar",
    icon=os.path.join(ROOT, "favicon.ico"),
    version=os.path.join(SPECPATH, "version_info.txt"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Calendar", upx=False)
