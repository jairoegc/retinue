# ----------------------------------------------------------------------------
#  FILE     notify_channels.py
#  PURPOSE  The notifier's three channels: ntfy, email and Home Assistant.
#  PART OF  retinue
#  CREATED  2026-12-02
# ----------------------------------------------------------------------------
#  WHY      bin/notify.py decides who gets what (levels, content rule, rate);
#           these adapters only carry one rendered notification to one
#           channel and raise when they could not (self-notify D1).
#  READ     Each adapter is deliver(event, settings, secrets) -> None.
#           `event` is a Rendered (already capped and stripped), `settings`
#           the channel's block from instance.json, `secrets` that
#           channel's section of the secrets file. Stdlib only.
#  GOTCHA   Never put a secret, the message or a server's answer into an
#           exception message the caller could print: the caller prints the
#           exception TYPE only, and these adapters never read a response
#           body. MissingSetting names the key, never its value.
#  GOTCHA   HTTP header values go out as latin-1; a title with other
#           characters is sent RFC 2047 encoded (=?UTF-8?B?...?=), which
#           ntfy decodes.
# ----------------------------------------------------------------------------
"""Channel adapters for bin/notify.py."""

from __future__ import annotations

import base64
import json
import smtplib
import ssl
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage

TIMEOUT = 15  # seconds, per network call
NTFY_PRIORITY = {"info": "3", "action": "4", "alert": "5"}
SMTPS_PORT = 465
SUBMISSION_PORT = 587


class MissingSetting(Exception):
    """A channel lacks a setting or secret it needs (the key, never a value)."""


@dataclass(frozen=True)
class Rendered:
    """One notification as one channel will carry it.

    Attributes:
        level: info, action or alert.
        kind, id, verdict, agent: pointers, already reduced to safe tokens.
        title: the pointer title, or the approved caller title; <= 80 chars.
        body: approved text, or "" (pointers only); <= 300 chars.
        link: the session link, or "".
    """

    level: str
    kind: str
    id: str
    verdict: str
    agent: str
    title: str
    body: str
    link: str


def _need(block: dict, key: str, where: str) -> str:
    value = block.get(key)
    if value in (None, ""):
        raise MissingSetting(f"{where}.{key}")
    return str(value)


def _header(value: str) -> str:
    try:
        value.encode("latin-1")
    except UnicodeEncodeError:
        encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
        return f"=?UTF-8?B?{encoded}?="
    return value


def _post(url: str, data: bytes, headers: dict) -> None:
    # The response body is never read: it could echo the message or worse.
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    # urlopen raises on 4xx and 5xx; opening is the whole check.
    urllib.request.urlopen(request, timeout=TIMEOUT).close()


# --[ ntfy ]--------------------------------------------------------------------


def deliver_ntfy(event: Rendered, settings: dict, secrets: dict) -> None:
    server = _need(settings, "server", "ntfy").rstrip("/")
    topic = _need(settings, "topic", "ntfy").strip("/")
    headers = {
        "Title": _header(event.title),
        "Priority": NTFY_PRIORITY[event.level],
        "Tags": ",".join(t for t in (event.level, event.kind) if t),
        "Content-Type": "text/plain; charset=utf-8",
    }
    if event.link:
        headers["Click"] = event.link
    token = secrets.get("token")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    message = event.body or event.title
    _post(f"{server}/{topic}", message.encode("utf-8"), headers)


# --[ email ]-------------------------------------------------------------------


def deliver_email(event: Rendered, settings: dict, secrets: dict) -> None:
    host = _need(settings, "host", "email")
    port = int(settings.get("port") or SUBMISSION_PORT)
    sender = _need(settings, "from", "email")
    recipient = _need(settings, "to", "email")
    login = str(settings.get("user") or sender)
    password = _need(secrets, "password", "email secret")
    message = EmailMessage()
    message["Subject"] = event.title
    message["From"] = sender
    message["To"] = recipient
    lines = [event.body] if event.body else []
    if event.link:
        lines.append(event.link)
    message.set_content("\n\n".join(lines or [event.title]) + "\n")
    context = ssl.create_default_context()
    if port == SMTPS_PORT:
        client = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context)
    else:
        client = smtplib.SMTP(host, port, timeout=TIMEOUT)
    with client:
        if port != SMTPS_PORT:
            client.ehlo()
            client.starttls(context=context)
        client.ehlo()
        client.login(login, password)
        client.send_message(message, from_addr=sender, to_addrs=[recipient])


# --[ Home Assistant ]----------------------------------------------------------


def deliver_homeassistant(event: Rendered, settings: dict, secrets: dict) -> None:
    # An event, never a command: what happens next is the operator's
    # automation (operator-notifications spec). No body is ever posted.
    base = _need(settings, "base", "homeassistant").rstrip("/")
    webhook = _need(secrets, "webhook_id", "homeassistant secret")
    payload = {
        "level": event.level,
        "kind": event.kind,
        "id": event.id,
        "verdict": event.verdict,
        "agent": event.agent,
        "title": event.title,
        "link": event.link,
    }
    _post(
        f"{base}/api/webhook/{webhook}",
        json.dumps(payload).encode("utf-8"),
        {"Content-Type": "application/json"},
    )


ADAPTERS = {
    "ntfy": deliver_ntfy,
    "email": deliver_email,
    "homeassistant": deliver_homeassistant,
}
