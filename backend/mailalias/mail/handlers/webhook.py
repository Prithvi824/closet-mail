"""Webhook delivery: build the mail.received payload and POST it, signed, to an endpoint.

The request follows Standard Webhooks (webhook-id / webhook-timestamp / webhook-signature).
The receiver answers {"handled": true} to consume the mail; anything else means "forward it".
"""

# 1st party imports
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

# 3rd party imports
import httpx
from svix.webhooks import Webhook

# local imports
from mailalias.config import Settings
from mailalias.mail.transform.pgp import plain_text
from mailalias.mail.types import AuthResults, InboundEnvelope, RetryableError
from mailalias.models import Alias, WebhookEndpoint
from mailalias.services.quarantine import subject_of
from mailalias.services.webhooks import is_allowed_url

logger = logging.getLogger(__name__)

EVENT_TYPE = "mail.received"
MAX_TEXT_CHARS = 32_768
RETRY_DELAY_SECONDS = 30
MESSAGE_ID_PREFIX = "msg_"


@dataclass(frozen=True)
class WebhookReply:
    """What the endpoint decided about one message."""

    handled: bool  # True: consumed; False: forward the mail as usual
    status: int | None = None  # HTTP status, None when no request was made


def delivery_id(r2_key: str) -> str:
    """The webhook-id of a message; the same on every retry so receivers can de-duplicate.

    Args:
        r2_key: Storage key of the raw message.
    Returns:
        "msg_" plus the first 32 hex characters of the key's SHA-256.
    """
    return MESSAGE_ID_PREFIX + hashlib.sha256(r2_key.encode()).hexdigest()[:32]


def _timestamp(moment: datetime) -> str:
    """UTC time in the payload's format.

    Args:
        moment: Aware datetime.
    Returns:
        E.g. "2026-12-18T08:28:19Z".
    """
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_payload(
    env: InboundEnvelope,
    msg: EmailMessage,
    alias: Alias,
    auth: AuthResults,
    score: float | None,
    header_from: str,
) -> dict[str, Any]:
    """The mail.received event for one inbound message.

    Args:
        env, msg: Envelope and parsed message.
        alias, auth: Alias the mail was sent to; trusted SPF/DKIM/DMARC verdicts.
        score, header_from: Rspamd score (None if unchecked); address of the From header.
    Returns:
        The JSON-serialisable payload (text is cut to 32768 characters).
    """
    message_id = msg.get("Message-ID")
    return {
        "type": EVENT_TYPE,
        "alias": alias.address.lower(),
        "received_at": _timestamp(env.received_at),
        "mail_from": env.mail_from,
        "header_from": header_from.lower(),
        "subject": subject_of(msg),
        "message_id": str(message_id).strip() if message_id is not None else None,
        "auth": {
            "spf": auth.spf,
            "dkim": auth.dkim,
            "dmarc": auth.dmarc,
            "from_domain": auth.from_domain,
            "dkim_domains": list(auth.dkim_domains),
        },
        "spam_score": score,
        "text": plain_text(msg)[:MAX_TEXT_CHARS],
    }


class WebhookPoster:
    """Signs and POSTs payloads to webhook endpoints."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        """Build the poster.

        Args:
            settings: Timeout and the host allowlist.
            client: HTTP client to reuse; None opens one per request.
        Returns:
            None.
        """
        self.settings = settings
        self.client = client

    async def _send(self, url: str, body: str, headers: dict[str, str]) -> httpx.Response:
        """POST the signed body without following redirects.

        Args:
            url: Endpoint URL.
            body: Exact JSON text that was signed.
            headers: Signature and content-type headers.
        Returns:
            The response. Raises httpx errors.
        """
        options: dict[str, Any] = {
            "content": body.encode(),
            "headers": headers,
            "timeout": self.settings.webhook_timeout_seconds,
            "follow_redirects": False,
        }
        if self.client is not None:
            return await self.client.post(url, **options)
        async with httpx.AsyncClient() as client:
            return await client.post(url, **options)

    async def post(
        self, endpoint: WebhookEndpoint, payload: dict[str, Any], message_id: str
    ) -> WebhookReply:
        """Deliver one payload and read the endpoint's decision.

        Args:
            endpoint: Destination and signing secret.
            payload: Event from build_payload.
            message_id: webhook-id (see delivery_id).
        Returns:
            WebhookReply. Raises RetryableError on 5xx, timeouts and connection errors.
        """
        log_extra: dict[str, Any] = {"endpoint_id": str(endpoint.id), "webhook_id": message_id}
        # The allowlist may have changed since the endpoint was saved.
        if not is_allowed_url(endpoint.url, self.settings):
            logger.warning(
                "webhook skipped", extra={**log_extra, "reason": "webhook_host_not_allowed"}
            )
            return WebhookReply(False)
        body = json.dumps(payload, separators=(",", ":"))
        now = datetime.now(UTC)
        headers = {
            "Content-Type": "application/json",
            "webhook-id": message_id,
            "webhook-timestamp": str(int(now.timestamp())),
            "webhook-signature": Webhook(endpoint.secret).sign(message_id, now, body),
        }
        try:
            response = await self._send(endpoint.url, body, headers)
        except httpx.InvalidURL:
            logger.warning("webhook skipped", extra={**log_extra, "reason": "webhook_bad_url"})
            return WebhookReply(False)
        except httpx.HTTPError as exc:
            # The error text may hold the URL; the type is enough to diagnose.
            logger.warning(
                "webhook unavailable", extra={**log_extra, "error_type": type(exc).__name__}
            )
            raise RetryableError("webhook unavailable", RETRY_DELAY_SECONDS) from exc
        status = response.status_code
        if status >= 500:
            logger.warning("webhook unavailable", extra={**log_extra, "status": status})
            raise RetryableError("webhook unavailable", RETRY_DELAY_SECONDS)
        if not response.is_success:
            logger.warning(
                "webhook declined",
                extra={**log_extra, "status": status, "reason": "webhook_rejected"},
            )
            return WebhookReply(False, status)
        return WebhookReply(_handled(response), status)


def _handled(response: httpx.Response) -> bool:
    """Whether a 2xx reply consumed the mail.

    Args:
        response: Successful response.
    Returns:
        True only for a JSON object whose "handled" is true.
    """
    try:
        reply = response.json()
    except ValueError:
        return False
    return isinstance(reply, dict) and reply.get("handled") is True
