"""Request/response models for webhook endpoints."""

# 1st party imports
import uuid
from datetime import datetime

# 3rd party imports
from pydantic import BaseModel, Field

# local imports
from mailalias.models import WebhookEndpoint


class WebhookCreate(BaseModel):
    """A new endpoint: a label and the URL mail is POSTed to."""

    name: str = Field(min_length=1, max_length=64)
    url: str = Field(min_length=1, max_length=2048)


class WebhookUpdate(BaseModel):
    """Partial update; omitted fields are unchanged."""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    enabled: bool | None = None


class WebhookResponse(BaseModel):
    """An endpoint as listed (the signing secret is never returned again)."""

    id: uuid.UUID
    name: str
    url: str
    enabled: bool
    last_status: int | None
    last_delivery_at: datetime | None
    created_at: datetime

    @classmethod
    def build(cls, endpoint: WebhookEndpoint) -> "WebhookResponse":
        """Build from a row.

        Args:
            endpoint: Endpoint row.
        Returns:
            The response model.
        """
        return cls(
            id=endpoint.id,
            name=endpoint.name,
            url=endpoint.url,
            enabled=endpoint.enabled,
            last_status=endpoint.last_status,
            last_delivery_at=endpoint.last_delivery_at,
            created_at=endpoint.created_at,
        )


class WebhookCreated(WebhookResponse):
    """Returned once at creation: includes the signing secret."""

    secret: str
