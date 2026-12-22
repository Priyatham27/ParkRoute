"""Keep test dispatches and credentials isolated from the local demo."""

import os
import secrets
from tempfile import TemporaryDirectory

_test_directory = TemporaryDirectory(prefix="parkroute-tests-")
os.environ["PARKROUTE_DATABASE"] = "sqlite:///" + _test_directory.name + "/test.db"
os.environ["PARKROUTE_ADMIN_KEY"] = secrets.token_urlsafe(32)


def pytest_sessionfinish(session, exitstatus):
    from .operations import db

    db.dispose()
    _test_directory.cleanup()
