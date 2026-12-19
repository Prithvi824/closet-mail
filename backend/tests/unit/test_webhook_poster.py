"""Tests for the webhook payload and the signed POST (HTTP mocked with respx)."""

# 1st party imports
import hashlib
import json
import uuid
from datetime import UTC, datetime

# 3rd party imports
import httpx
import pytest
import respx
from svix.webhooks import Webhook, WebhookVerificationError

# local imports
from mailalias.config import Settings, get_settings
from mailalias.mail import auth_results
from mailalias.mail.handlers.forward import sender_of
from mailalias.mail.handlers.webhook import (
    MAX_TEXT_CHARS,
    WebhookPoster,
    build_payload,
    delivery_id,
)
from mailalias.mail.types import InboundEnvelope, RetryableError
from mailalias.models import Alias, WebhookEndpoint
from mailalias.services.webhooks import generate_secret
from tests.eml import envelope, load_eml

HOST = "hooks.test"
URL = f"http://{HOST}:8000/otp-inbox"
FIXTURE = "mca_otp_synthetic.eml"
ALIAS_ADDRESS = "acc-3-k7f3q9@verizol.closetcompute.online"
FORWARDER = "client.books@example.com"
OTP_SENTENCE = "The confidential OTP to access your account is 9042."
MESSAGE_ID = "msg_0123456789abcdef0123456789abcdef"


def _settings(hosts: str = HOST) -> Settings:
    """A settings copy with its own webhook allowlist.

    Args:
        hosts: WEBHOOK_ALLOWED_HOSTS value.
    Returns:
        The settings.
    """
    return get_settings().model_copy(update={"webhook_allowed_hosts": hosts})


def _endpoint(url: str = URL) -> WebhookEndpoint:
    """An unsaved endpoint with a fresh secret.

    Args:
        url: Endpoint URL.
    Returns:
        The endpoint.
    """
    return WebhookEndpoint(
        id=uuid.uuid4(), user_id=uuid.uuid4(), name="mca-login", url=url, secret=generate_secret()
    )


def _envelope() -> InboundEnvelope:
    """Envelope of the synthetic OTP mail as a mailbox forwards it.

    Returns:
        The envelope.
    """
    base = envelope(ALIAS_ADDRESS.upper(), FORWARDER)
    return InboundEnvelope(
        **{**base.__dict__, "received_at": datetime(2026, 12, 18, 8, 28, 19, tzinfo=UTC)}
    )


def _payload(score: float | None = 0.4) -> dict[str, object]:
    """Payload built from the synthetic MCA OTP fixture.

    Args:
        score: Spam score.
    Returns:
        The payload.
    """
    env, msg = _envelope(), load_eml(FIXTURE)
    alias = Alias(address=ALIAS_ADDRESS)
    address, _ = sender_of(env, msg)
    return build_payload(env, msg, alias, auth_results.parse(msg), score, address)


def test_payload_matches_the_contract() -> None:
    """Every contract field is present with the documented meaning."""
    payload = _payload()
    text = payload.pop("text")
    assert payload == {
        "type": "mail.received",
        "alias": ALIAS_ADDRESS,
        "received_at": "2026-12-18T08:28:19Z",
        "mail_from": FORWARDER,
        "header_from": "noreply@mca.gov.in",
        "subject": "OTP for Login on MCA portal",
        "message_id": "<synthetic-otp-0001@mca.gov.in>",
        "auth": {
            "spf": "pass",
            "dkim": "pass",
            "dmarc": "pass",
            "from_domain": "mca.gov.in",
            "dkim_domains": ["mca.gov.in", "gmail.com"],
        },
        "spam_score": 0.4,
    }
    assert isinstance(text, str)
    json.dumps(payload)


def test_html_only_mail_yields_the_otp_sentence() -> None:
    """Quoted-printable text/html is decoded and converted, so the OTP sentence reads whole."""
    msg = load_eml(FIXTURE)
    assert msg.get_content_type() == "text/html"
    assert msg["Content-Transfer-Encoding"] == "quoted-printable"
    text = _payload()["text"]
    assert isinstance(text, str)
    assert OTP_SENTENCE in text
    assert "<p>" not in text and "font-family" not in text and "=3D" not in text
    assert text.startswith("Dear User,")


def test_plain_text_is_preferred_and_cut() -> None:
    """A text/plain body is used as is, cut to 32768 characters; a missing score stays null."""
    msg = load_eml("fwd_alternative.eml")
    env = envelope("shop@closetcompute.online")
    plain = msg.get_body(("plain",))
    assert plain is not None
    plain.set_content("x" * (MAX_TEXT_CHARS + 500))
    payload = build_payload(
        env, msg, Alias(address="shop@closetcompute.online"), auth_results.parse(msg), None, "A@B.C"
    )
    assert payload["text"] == "x" * MAX_TEXT_CHARS
    assert payload["spam_score"] is None and payload["header_from"] == "a@b.c"


def test_delivery_id_is_stable() -> None:
    """webhook-id derives from the storage key alone."""
    key = "in/2026/12/18/abc.eml"
    assert delivery_id(key) == "msg_" + hashlib.sha256(key.encode()).hexdigest()[:32]
    assert delivery_id(key) == delivery_id(key) != delivery_id(key + "x")
    assert len(delivery_id(key)) == 36


@respx.mock
async def test_post_is_signed_per_standard_webhooks() -> None:
    """The receiver can verify the body with the secret; a different secret fails."""
    route = respx.post(URL).mock(return_value=httpx.Response(200, json={"handled": True}))
    endpoint, payload = _endpoint(), _payload()
    reply = await WebhookPoster(_settings()).post(endpoint, payload, MESSAGE_ID)
    assert (reply.handled, reply.status) == (True, 200)

    request = route.calls.last.request
    body = request.content.decode()
    assert body == json.dumps(payload, separators=(",", ":"))
    assert request.headers["content-type"] == "application/json"
    assert request.headers["webhook-id"] == MESSAGE_ID
    assert request.headers["webhook-signature"].startswith("v1,")
    assert abs(int(request.headers["webhook-timestamp"]) - datetime.now(UTC).timestamp()) < 60
    Webhook(endpoint.secret).verify(body, dict(request.headers))
    with pytest.raises(WebhookVerificationError):
        Webhook(generate_secret()).verify(body, dict(request.headers))
    with pytest.raises(WebhookVerificationError):
        Webhook(endpoint.secret).verify(body + " ", dict(request.headers))


@pytest.mark.parametrize(
    ("response", "handled"),
    [
        (httpx.Response(200, json={"handled": True}), True),
        (httpx.Response(202, json={"handled": True}), True),
        (httpx.Response(200, json={"handled": False}), False),
        (httpx.Response(200, json={"handled": "yes"}), False),
        (httpx.Response(200, json={}), False),
        (httpx.Response(200, json=["handled"]), False),
        (httpx.Response(200, text="OK"), False),
        (httpx.Response(204), False),
        (httpx.Response(302, headers={"Location": "http://elsewhere.test/"}), False),
        (httpx.Response(400, json={"handled": True}), False),
        (httpx.Response(401), False),
        (httpx.Response(404), False),
        (httpx.Response(429), False),
    ],
)
@respx.mock
async def test_replies_that_do_not_retry(response: httpx.Response, handled: bool) -> None:
    """2xx with handled=true consumes; other 2xx, 3xx and 4xx mean "forward it"."""
    route = respx.post(URL).mock(return_value=response)
    reply = await WebhookPoster(_settings()).post(_endpoint(), _payload(), MESSAGE_ID)
    assert reply.handled is handled
    assert reply.status == response.status_code
    assert route.call_count == 1


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(500),
        httpx.Response(503, json={"handled": True}),
        httpx.ConnectTimeout("timed out"),
        httpx.ReadTimeout("timed out"),
        httpx.ConnectError("refused"),
        httpx.RemoteProtocolError("dropped"),
    ],
)
@respx.mock
async def test_server_errors_and_network_failures_retry(
    failure: httpx.Response | Exception,
) -> None:
    """5xx, timeouts and connection errors ask the queue to redeliver in 30 s."""
    if isinstance(failure, httpx.Response):
        respx.post(URL).mock(return_value=failure)
    else:
        respx.post(URL).mock(side_effect=failure)
    with pytest.raises(RetryableError) as raised:
        await WebhookPoster(_settings()).post(_endpoint(), _payload(), MESSAGE_ID)
    assert str(raised.value) == "webhook unavailable"
    assert raised.value.delay_seconds == 30


@pytest.mark.parametrize(
    ("hosts", "url"),
    [
        ("", URL),
        ("other.test", URL),
        (HOST, "http://elsewhere.test/hook"),
        (HOST, f"ftp://{HOST}/hook"),
        (HOST, f"http://user:pw@{HOST}/hook"),
    ],
)
@respx.mock
async def test_host_is_rechecked_before_every_post(hosts: str, url: str) -> None:
    """An endpoint whose host is no longer allowed is not called and the mail is forwarded."""
    route = respx.route().mock(return_value=httpx.Response(200, json={"handled": True}))
    reply = await WebhookPoster(_settings(hosts)).post(_endpoint(url), _payload(), MESSAGE_ID)
    assert (reply.handled, reply.status) == (False, None)
    assert route.call_count == 0


@respx.mock
async def test_injected_client_and_timeout_are_used() -> None:
    """A supplied client is reused, with the configured timeout and no redirect following."""
    route = respx.post(URL).mock(return_value=httpx.Response(200, json={"handled": True}))
    settings = _settings().model_copy(update={"webhook_timeout_seconds": 3.5})
    async with httpx.AsyncClient() as client:
        reply = await WebhookPoster(settings, client).post(_endpoint(), _payload(), MESSAGE_ID)
        assert not client.is_closed
    assert reply.handled
    timeout = route.calls.last.request.extensions["timeout"]
    assert set(timeout.values()) == {3.5}
