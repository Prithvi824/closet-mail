"""Webhook endpoints: CRUD scoped to a subdomain, plus the operator's host allowlist."""

# 1st party imports
import base64
import secrets
import uuid
from urllib.parse import urlsplit

# 3rd party imports
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# local imports
from mailalias.api.errors import NotFound, ValidationFailed
from mailalias.config import Settings
from mailalias.models import User, WebhookEndpoint

SECRET_PREFIX = "whsec_"
SECRET_BYTES = 32
ALLOWED_SCHEMES = frozenset({"http", "https"})


def generate_secret() -> str:
    """A new Standard Webhooks signing secret.

    Returns:
        "whsec_" followed by 32 random bytes in base64.
    """
    return SECRET_PREFIX + base64.b64encode(secrets.token_bytes(SECRET_BYTES)).decode()


def url_host(url: str) -> str | None:
    """The host an endpoint URL points at, when the URL is one we would ever call.

    Args:
        url: Endpoint URL.
    Returns:
        Lowercased host (no port), or None for a bad scheme, userinfo or a missing host.
    """
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in ALLOWED_SCHEMES or parts.username or parts.password:
        return None
    return host.lower() if host else None


def is_allowed_url(url: str, settings: Settings) -> bool:
    """Whether the operator's allowlist lets us POST to this URL right now.

    Args:
        url: Endpoint URL.
        settings: Settings (WEBHOOK_ALLOWED_HOSTS).
    Returns:
        True when the URL is well-formed and its host is on the allowlist.
    """
    host = url_host(url)
    return host is not None and host in settings.webhook_hosts


def check_url(url: str, settings: Settings) -> str:
    """Validate an endpoint URL against the allowlist.

    Args:
        url: Endpoint URL as entered.
        settings: Settings (WEBHOOK_ALLOWED_HOSTS).
    Returns:
        The trimmed URL. Raises ValidationFailed (webhooks_disabled, webhook_host_not_allowed).
    """
    if not settings.webhook_hosts:
        raise ValidationFailed(
            "Webhook delivery is turned off on this server", code="webhooks_disabled"
        )
    url = url.strip()
    if not is_allowed_url(url, settings):
        raise ValidationFailed(
            "The URL must be http(s) and point at a host the operator has allowed",
            code="webhook_host_not_allowed",
        )
    return url


class WebhookService:
    """Webhook endpoint operations scoped to their owner."""

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        """Build the service.

        Args:
            db: Session (the caller commits).
            settings: Settings (host allowlist).
        Returns:
            None.
        """
        self.db = db
        self.settings = settings

    async def list(self, user: User) -> list[WebhookEndpoint]:
        """The user's endpoints, newest first.

        Args:
            user: Owner.
        Returns:
            Endpoints.
        """
        query = (
            select(WebhookEndpoint)
            .where(WebhookEndpoint.user_id == user.id)
            .order_by(WebhookEndpoint.created_at.desc())
        )
        return list(await self.db.scalars(query))

    async def get_owned(self, user: User, endpoint_id: uuid.UUID) -> WebhookEndpoint:
        """Fetch one endpoint owned by the user.

        Args:
            user: Owner.
            endpoint_id: Endpoint id.
        Returns:
            The endpoint. Raises NotFound.
        """
        endpoint = await self.db.get(WebhookEndpoint, endpoint_id)
        if endpoint is None or endpoint.user_id != user.id:
            raise NotFound("Webhook endpoint not found")
        return endpoint

    async def create(self, user: User, name: str, url: str) -> tuple[WebhookEndpoint, str]:
        """Create an endpoint with a fresh signing secret.

        Args:
            user: Owner.
            name: Label.
            url: Where mail is POSTed.
        Returns:
            (endpoint, secret); the secret is not readable again. Raises ValidationFailed.
        """
        secret = generate_secret()
        endpoint = WebhookEndpoint(
            user_id=user.id,
            name=name.strip(),
            url=check_url(url, self.settings),
            secret=secret,
            enabled=True,
        )
        self.db.add(endpoint)
        await self.db.flush()
        return endpoint, secret

    async def update(
        self,
        user: User,
        endpoint_id: uuid.UUID,
        *,
        name: str | None = None,
        url: str | None = None,
        enabled: bool | None = None,
    ) -> WebhookEndpoint:
        """Change an endpoint; None leaves a field untouched.

        Args:
            user: Owner.
            endpoint_id: Endpoint id.
            name, url, enabled: New label, new URL (re-validated), on/off switch.
        Returns:
            The updated endpoint. Raises NotFound or ValidationFailed.
        """
        endpoint = await self.get_owned(user, endpoint_id)
        if name is not None:
            endpoint.name = name.strip()
        if url is not None:
            endpoint.url = check_url(url, self.settings)
        if enabled is not None:
            endpoint.enabled = enabled
        await self.db.flush()
        return endpoint

    async def delete(self, user: User, endpoint_id: uuid.UUID) -> None:
        """Remove an endpoint; aliases that used it go back to plain forwarding.

        Args:
            user: Owner.
            endpoint_id: Endpoint id.
        Returns:
            None. Raises NotFound.
        """
        endpoint = await self.get_owned(user, endpoint_id)
        await self.db.delete(endpoint)
        await self.db.flush()
