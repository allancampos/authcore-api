import re
import subprocess
import sys

PROGRAM = """
import logging, logging.config
from uvicorn.config import LOGGING_CONFIG
from app.core.logging import configure_logging

logging.config.dictConfig(LOGGING_CONFIG)  # Uvicorn does this before it loads the app
configure_logging()
logging.getLogger("app.example").warning("from the app")
logging.getLogger("uvicorn.error").info("from the server")
request = ("1.2.3.4", "GET", "/", "1.1", 200)
logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/%s" %d', *request)
"""


def test_app_and_server_share_one_log_format() -> None:
    """In a process of its own, because pytest has already set up logging in this one."""
    result = subprocess.run(  # noqa: S603 (the program is the constant above)
        [sys.executable, "-c", PROGRAM], capture_output=True, text=True, check=True
    )

    time = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}"
    lines = result.stderr.splitlines()
    assert result.stdout == ""
    assert len(lines) == 3  # each message once, not twice
    assert re.fullmatch(f"{time} WARNING app.example: from the app", lines[0])
    assert re.fullmatch(f"{time} INFO uvicorn.error: from the server", lines[1])
    assert re.fullmatch(f'{time} INFO uvicorn.access: 1.2.3.4 - "GET / HTTP/1.1" 200', lines[2])
