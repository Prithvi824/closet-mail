"""Webhook delivery end to end: processor -> ForwardHandler -> signed POST (mocked with respx)."""

# 1st party imports
import json
from typing import Any

# 3rd party imports
import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from svix.webhooks import Webhook

# local imports
from mailalias.config import get_settings
from mailalias.db import get_redis
from mailalias.mail.handlers.webhook import delivery_id
from mailalias.mail.types import Outcome
from mailalias.models import QuarantineItem
from tests.integration.harness import Harness, default_inbox, mail_logs, make_harness

HOST = "hooks.test"
URL = f"http://{HOST}:8000/otp-inbox"
FIXTURE = "mca_otp_synthetic.eml"
FORWARDER = "client.books@example.com"
OTP_SENTENCE = "The confidential OTP to access your account is 9042."
HANDLED = httpx.Response(200, json={"handled": True})
DECLINED = httpx.Response(200, json={"handled": False})

pytestmark = pytest.mark.usefixtures("dispatched", "allowed_hosts")


@pytest.fixture
def allowed_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn webhook delivery on for the test host.

    Args:
        monkeypatch: Pytest monkeypatch.
    Returns:
        None.
    """
    monkeypatch.setattr(get_settings(), "webhook_allowed_hosts", HOST)


async def _harness(session: AsyncSession) -> Harness:
    """A harness whose alias delivers to the test endpoint.

    Args:
        session: Test session.
    Returns:
        The harness.
    """
    return await make_harness(session, webhook_url=URL)


def _body(route: respx.Route) -> dict[str, Any]:
    """JSON body of the last request a route received.

    Args:
        route: Mocked route.
    Returns:
        The payload.
    """
    return dict(json.loads(route.calls.last.request.content))


@respx.mock
async def test_handled_mail_is_consumed_and_not_forwarded(session: AsyncSession) -> None:
    """handled:true: nothing is forwarded, the log says DELIVERED/webhook, the POST verifies."""
    route = respx.post(URL).mock(return_value=HANDLED)
    h = await _harness(session)
    assert h.endpoint is not None
    lease = h.enqueue(FIXTURE, mail_from=FORWARDER)
    assert await h.processor.run_once() == 1

    assert h.mailer.sent == [] and h.notices.sent == []
    assert h.inbox.acked == [lease] and h.inbox.retried == []
    assert h.inbox.deleted == ["in/lease-0.eml"]
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason, log.provider_id) == (Outcome.DELIVERED, "webhook", None)
    assert log.alias_id == h.alias.id and log.sender_domain == "mca.gov.in"

    request = route.calls.last.request
    Webhook(h.endpoint.secret).verify(request.content.decode(), dict(request.headers))
    assert request.headers["webhook-id"] == delivery_id("in/lease-0.eml")
    payload = _body(route)
    assert payload["type"] == "mail.received"
    assert payload["alias"] == h.alias.address == "shop@closetcompute.online"
    assert (payload["mail_from"], payload["header_from"]) == (FORWARDER, "noreply@mca.gov.in")
    assert payload["subject"] == "OTP for Login on MCA portal"
    assert payload["auth"]["dkim_domains"] == ["mca.gov.in", "gmail.com"]
    assert payload["spam_score"] == 0.0
    assert OTP_SENTENCE in payload["text"]

    await session.refresh(h.endpoint)
    assert h.endpoint.last_status == 200 and h.endpoint.last_delivery_at is not None
    # Consuming mail at the endpoint does not use the forward quota.
    assert await get_redis().keys("q:fwd:*") == [] and await get_redis().keys("q:global:*") == []


@respx.mock
async def test_declined_mail_is_forwarded_as_usual(session: AsyncSession) -> None:
    """handled:false: the owner's inbox gets the normal forward."""
    route = respx.post(URL).mock(return_value=DECLINED)
    h = await _harness(session)
    lease = h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()

    assert route.call_count == 1
    (sent,) = h.mailer.sent
    assert sent.rcpt_to == ["pia@example.com"]
    assert h.inbox.acked == [lease]
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason, log.provider_id) == (Outcome.DELIVERED, None, "fake-1")


@pytest.mark.parametrize("status", [400, 401, 404, 410])
@respx.mock
async def test_rejected_post_is_forwarded(session: AsyncSession, status: int) -> None:
    """A 4xx from the endpoint falls back to forwarding and is recorded on the endpoint."""
    respx.post(URL).mock(return_value=httpx.Response(status, json={"handled": True}))
    h = await _harness(session)
    assert h.endpoint is not None
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()

    assert len(h.mailer.sent) == 1 and h.inbox.retried == []
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason) == (Outcome.DELIVERED, None)
    await session.refresh(h.endpoint)
    assert h.endpoint.last_status == status


@pytest.mark.parametrize("failure", [httpx.Response(503), httpx.ConnectTimeout("timed out")])
@respx.mock
async def test_unavailable_endpoint_schedules_a_retry(
    session: AsyncSession, failure: httpx.Response | Exception
) -> None:
    """5xx or a timeout: no forward, no log, no ack; the queue redelivers in 30 s."""
    if isinstance(failure, httpx.Response):
        respx.post(URL).mock(return_value=failure)
    else:
        respx.post(URL).mock(side_effect=failure)
    h = await _harness(session)
    lease = h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()

    assert h.inbox.retried == [(lease, 30)]
    assert h.inbox.acked == [] and h.inbox.deleted == []
    assert h.mailer.sent == [] and await mail_logs(session, h) == []


@respx.mock
async def test_retry_after_outage_delivers_once(session: AsyncSession) -> None:
    """The redelivery after a 5xx posts again with the same webhook-id and is consumed."""
    route = respx.post(URL).mock(side_effect=[httpx.Response(502), HANDLED])
    h = await _harness(session)
    lease = h.enqueue(FIXTURE, mail_from=FORWARDER)
    env = h.inbox.envelopes[0]
    await h.processor.run_once()
    assert h.inbox.retried == [(lease, 30)]

    h.inbox.envelopes.append(env)
    await h.processor.run_once()
    assert route.call_count == 2 and h.inbox.acked == [lease]
    first, second = (call.request.headers["webhook-id"] for call in route.calls)
    assert first == second
    assert h.mailer.sent == []
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason) == (Outcome.DELIVERED, "webhook")


@respx.mock
async def test_redelivery_after_success_is_not_posted_twice(session: AsyncSession) -> None:
    """A message whose ack was lost is not POSTed or forwarded again."""
    route = respx.post(URL).mock(return_value=HANDLED)
    h = await _harness(session)
    lease = h.enqueue(FIXTURE, mail_from=FORWARDER)
    env = h.inbox.envelopes[0]
    await h.processor.run_once()
    assert route.call_count == 1

    h.inbox.envelopes.append(env)
    await h.processor.run_once()
    assert route.call_count == 1
    assert h.mailer.sent == [] and h.inbox.acked == [lease, lease]
    logs = await mail_logs(session, h)
    assert [(log.outcome, log.reason) for log in logs] == [(Outcome.DELIVERED, "webhook")] * 2
    await session.refresh(h.alias)
    assert h.alias.forwarded_count == 1  # the redelivery is not counted again


@respx.mock
async def test_quarantine_band_score_is_posted_not_quarantined(session: AsyncSession) -> None:
    """A score between the quarantine and discard thresholds still reaches the endpoint."""
    route = respx.post(URL).mock(return_value=HANDLED)
    h = await _harness(session)
    h.spam.score = 7.0
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()

    assert route.call_count == 1 and _body(route)["spam_score"] == 7.0
    assert h.store.objects == {} and h.mailer.sent == []
    assert (await session.scalars(select(QuarantineItem))).all() == []
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason, log.spam_score) == (Outcome.DELIVERED, "webhook", 7.0)


@respx.mock
async def test_declined_quarantine_band_mail_is_quarantined(session: AsyncSession) -> None:
    """Once the endpoint declines, the mail is an ordinary forward again: spam is held."""
    route = respx.post(URL).mock(return_value=DECLINED)
    h = await _harness(session)
    h.spam.score = 7.0
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()

    assert route.call_count == 1 and h.mailer.sent == []
    assert len((await session.scalars(select(QuarantineItem))).all()) == 1
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason) == (Outcome.QUARANTINED, "spam")


@respx.mock
async def test_discard_threshold_still_applies(session: AsyncSession) -> None:
    """Mail at the discard threshold is dropped without calling the endpoint."""
    route = respx.post(URL).mock(return_value=HANDLED)
    h = await _harness(session)
    h.spam.score = 15.0
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()

    assert route.call_count == 0 and h.mailer.sent == []
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason) == (Outcome.DISCARDED, "spam")


@pytest.mark.parametrize(
    ("reply", "expected"),
    [(HANDLED, (Outcome.DELIVERED, "webhook")), (DECLINED, (Outcome.DISCARDED, "no_recipient"))],
)
@respx.mock
async def test_alias_without_inbox(
    session: AsyncSession, reply: httpx.Response, expected: tuple[Outcome, str]
) -> None:
    """Without a usable inbox the mail is still posted; only a decline drops it."""
    route = respx.post(URL).mock(return_value=reply)
    h = await _harness(session)
    (await default_inbox(session, h.user)).forward_by_default = False
    await session.commit()
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()

    assert route.call_count == 1 and h.mailer.sent == []
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason) == expected


@respx.mock
async def test_disabled_endpoint_means_plain_forwarding(session: AsyncSession) -> None:
    """A switched-off endpoint is never called; the alias forwards and quarantines as before."""
    route = respx.post(URL).mock(return_value=HANDLED)
    h = await _harness(session)
    assert h.endpoint is not None
    h.endpoint.enabled = False
    await session.commit()
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()
    assert route.call_count == 0 and len(h.mailer.sent) == 1

    h.spam.score = 7.0
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()
    assert route.call_count == 0 and len(h.mailer.sent) == 1
    logs = await mail_logs(session, h)
    assert [log.outcome for log in logs] == [Outcome.DELIVERED, Outcome.QUARANTINED]


@respx.mock
async def test_host_removed_from_allowlist_means_forwarding(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the operator removes the host, the endpoint is not called and mail is forwarded."""
    route = respx.post(URL).mock(return_value=HANDLED)
    h = await _harness(session)
    monkeypatch.setattr(get_settings(), "webhook_allowed_hosts", "")
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()

    assert route.call_count == 0 and len(h.mailer.sent) == 1
    (log,) = await mail_logs(session, h)
    assert (log.outcome, log.reason) == (Outcome.DELIVERED, None)


@respx.mock
async def test_alias_without_endpoint_is_untouched(session: AsyncSession) -> None:
    """An ordinary alias never triggers a POST."""
    route = respx.route().mock(return_value=HANDLED)
    h = await make_harness(session)
    assert h.endpoint is None and h.alias.webhook_endpoint_id is None
    h.enqueue(FIXTURE, mail_from=FORWARDER)
    await h.processor.run_once()
    assert route.call_count == 0 and len(h.mailer.sent) == 1
