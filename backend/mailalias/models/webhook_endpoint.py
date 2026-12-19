"""Webhook endpoints: where an alias's mail is POSTed instead of being forwarded."""

# 1st party imports
import uuid
from datetime import datetime

# 3rd party imports
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

# local imports
from mailalias.models.base import Base, Timestamps, UUIDPrimaryKey
from mailalias.security.crypto import EncryptedString


class WebhookEndpoint(UUIDPrimaryKey, Timestamps, Base):
    """A subdomain's HTTP receiver; `secret` signs each delivery (Standard Webhooks)."""

    __tablename__ = "webhook_endpoints"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(64))
    url: Mapped[str] = mapped_column(String(2048))
    secret: Mapped[str] = mapped_column(EncryptedString())
    enabled: Mapped[bool] = mapped_column(default=True)
    last_status: Mapped[int | None]
    last_delivery_at: Mapped[datetime | None]
