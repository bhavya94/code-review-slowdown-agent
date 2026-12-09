import io
import logging

from review_health.logs import RedactingFormatter

TOKEN = "fake-token-for-tests"


def test_log_hides_the_token_and_the_authorization_header() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(RedactingFormatter([TOKEN]))
    log = logging.getLogger("review_health.test_logs")
    log.addHandler(handler)
    log.propagate = False

    log.warning("sync of astral-sh/uv started with token %s", TOKEN)
    log.warning("request headers: %s", {"Authorization": "Bearer fake-header-token-for-tests"})
    try:
        raise RuntimeError(f"GitHub refused {TOKEN}")
    except RuntimeError:
        log.exception("page 3 of astral-sh/uv failed")

    text = stream.getvalue()
    assert TOKEN not in text
    assert "fake-header-token-for-tests" not in text
    assert "sync of astral-sh/uv started" in text
    assert "page 3 of astral-sh/uv failed" in text
