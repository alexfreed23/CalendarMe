"""Тести працюють лише з тимчасовою папкою даних — справжня база в %APPDATA%\\CalendarApp не зачіпається."""
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

_TMP = tempfile.mkdtemp(prefix="calendar_test_")
os.environ["CALENDAR_DATA_DIR"] = _TMP
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def pytest_unconfigure(config):
    for lg in (logging.getLogger(), *[logging.getLogger(n) for n in logging.root.manager.loggerDict]):
        for h in list(getattr(lg, "handlers", [])):
            h.close()
            lg.removeHandler(h)
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def app():
    import db
    import app as appmod
    assert db.DATA_DIR == _TMP, "тести мають працювати на тимчасовій базі"
    db.init_db()
    appmod.app.config["TESTING"] = True
    return appmod.app


@pytest.fixture()
def client(app):
    c = app.test_client()
    c.environ_base["HTTP_X_CALENDAR_APP"] = "1"   # заголовок, який шле інтерфейс застосунку
    c.environ_base["HTTP_HOST"] = "127.0.0.1:5000"
    return c
