"""Logging setup. Every line passes through a formatter that hides secrets."""

import logging
import re
from collections.abc import Iterable

REDACTED = "[redacted]"
AUTHORIZATION = re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?)[^'\"\r\n]+")


class RedactingFormatter(logging.Formatter):
    """Formats a record, then hides each secret value and each Authorization header value.

    It works on the finished text, so a secret inside an argument or a traceback is hidden too.
    """

    def __init__(self, secrets: Iterable[str], fmt: str | None = None) -> None:
        super().__init__(fmt)
        self._secrets = [secret for secret in secrets if secret]

    def format(self, record: logging.LogRecord) -> str:
        text = AUTHORIZATION.sub(rf"\g<1>{REDACTED}", super().format(record))
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        return text


def configure(secrets: Iterable[str], level: int = logging.INFO) -> None:
    """Send every log record to stderr through the redacting formatter."""
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter(secrets, "%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=level, handlers=[handler], force=True)
