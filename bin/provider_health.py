# ----------------------------------------------------------------------------
#  FILE     provider_health.py
#  PURPOSE  Say whether a provider with a health record is up, before a run.
#  PART OF  retinue
#  CREATED  2026-11-27
# ----------------------------------------------------------------------------
#  WHY      A model server on the operator's machine can be stopped, loading
#           or failed. Starting an OpenCode run against it costs a startup and
#           may fail with an error the failover does not recognise, so the
#           walk asks the server first and skips it with a reason.
#  READ     A provider record may carry `health = {"url": ..., "ready":
#           {key: value}}`. The provider is up when the URL answers 2xx
#           within the timeout and every `ready` key equals its value in the
#           JSON body. A provider without `health` is always up.
#  READ     One probe per URL per process: a delegation walks the same
#           provider several times (resolve, then attempts), and the answer
#           does not change within a run.
#  GOTCHA   The probe is composed with the budget check (`with_health`), so
#           every caller that already passes a `check` gets it unchanged.
# ----------------------------------------------------------------------------

import json
import urllib.error
import urllib.request
from collections.abc import Callable

TIMEOUT_S = 3.0
_MAX_BODY = 64 * 1024

_cache: dict[str, str | None] = {}


def clear_cache() -> None:
    """Forget every probe result; for tests and long-lived callers."""
    _cache.clear()


def health_record(roster: dict, provider: str) -> dict | None:
    """Return the provider's `health` record, or None when it has none."""
    record = ((roster.get("providers") or {}).get(provider) or {}).get("health")
    if isinstance(record, dict) and isinstance(record.get("url"), str):
        return record
    return None


def probe(record: dict, timeout: float = TIMEOUT_S) -> str | None:
    """Probe one health record; None when up, else why it is not."""
    url = record["url"]
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            status = response.status
            body = response.read(_MAX_BODY)
    except urllib.error.HTTPError as exc:
        return f"{url} answered HTTP {exc.code}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return f"{url} did not answer ({reason})"
    if not 200 <= status < 300:
        return f"{url} answered HTTP {status}"
    ready = record.get("ready") or {}
    if not ready:
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return f"{url} did not answer JSON"
    if not isinstance(data, dict):
        return f"{url} did not answer a JSON object"
    for key, want in ready.items():
        if data.get(key) != want:
            return f"{url} reports {key}={data.get(key)!r}, not {want!r}"
    return None


def health_refusal(roster: dict, provider: str) -> str | None:
    """Return why `provider` is down, or None when it is up or has no record."""
    record = health_record(roster, provider)
    if record is None:
        return None
    url = record["url"]
    if url not in _cache:
        _cache[url] = probe(record)
    why = _cache[url]
    return f"{provider} health check failed: {why}" if why else None


def with_health(
    roster: dict, check: Callable[[str, str], str | None]
) -> Callable[[str, str], str | None]:
    """Compose the health probe in front of a `check(provider, model)`."""

    def checked(provider: str, model: str) -> str | None:
        return health_refusal(roster, provider) or check(provider, model)

    return checked


def first_token_s(base_url: str, model: str, timeout: float = 30.0) -> float:
    """Time a one-token completion against an OpenAI-compatible server.

    Raises:
        OSError: the server did not answer, or answered an error.
    """
    import time

    body = json.dumps({
        "model": model,
        "max_tokens": 1,
        "messages": [{"role": "user", "content": "Say ok."}],
    }).encode()  # fmt: skip
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        response.read(_MAX_BODY)
    return time.monotonic() - started
