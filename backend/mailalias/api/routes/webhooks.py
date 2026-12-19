"""Webhook endpoints: list, create (secret shown once), update and delete."""

# 1st party imports
import uuid

# 3rd party imports
from fastapi import APIRouter, Depends, Response, status

# local imports
from mailalias.api.deps import AppSettings, CurrentSubdomain, DbSession, token_scopes
from mailalias.schemas.webhooks import (
    WebhookCreate,
    WebhookCreated,
    WebhookResponse,
    WebhookUpdate,
)
from mailalias.services.webhooks import WebhookService

router = APIRouter(
    prefix="/webhooks",
    tags=["webhooks"],
    dependencies=[Depends(token_scopes("webhooks:read", "webhooks:write"))],
)


@router.get("")
async def list_webhooks(
    user: CurrentSubdomain, db: DbSession, settings: AppSettings
) -> list[WebhookResponse]:
    """List the subdomain's webhook endpoints.

    Args:
        user, db, settings: Request dependencies.
    Returns:
        Endpoints, newest first (no secrets).
    """
    endpoints = await WebhookService(db, settings).list(user)
    return [WebhookResponse.build(endpoint) for endpoint in endpoints]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_webhook(
    body: WebhookCreate, user: CurrentSubdomain, db: DbSession, settings: AppSettings
) -> WebhookCreated:
    """Create an endpoint; the signing secret is in this response only.

    Args:
        body: Name and URL.
        user, db, settings: Request dependencies.
    Returns:
        The endpoint including its secret.
    """
    endpoint, secret = await WebhookService(db, settings).create(user, body.name, body.url)
    await db.commit()
    return WebhookCreated(**WebhookResponse.build(endpoint).model_dump(), secret=secret)


@router.patch("/{endpoint_id}")
async def update_webhook(
    endpoint_id: uuid.UUID,
    body: WebhookUpdate,
    user: CurrentSubdomain,
    db: DbSession,
    settings: AppSettings,
) -> WebhookResponse:
    """Rename an endpoint, point it elsewhere, or switch it on or off.

    Args:
        endpoint_id: Endpoint id.
        body: Fields to change.
        user, db, settings: Request dependencies.
    Returns:
        The updated endpoint.
    """
    endpoint = await WebhookService(db, settings).update(
        user, endpoint_id, name=body.name, url=body.url, enabled=body.enabled
    )
    await db.commit()
    return WebhookResponse.build(endpoint)


@router.delete("/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(
    endpoint_id: uuid.UUID, user: CurrentSubdomain, db: DbSession, settings: AppSettings
) -> Response:
    """Delete an endpoint; its aliases go back to plain forwarding.

    Args:
        endpoint_id: Endpoint id.
        user, db, settings: Request dependencies.
    Returns:
        204 No Content.
    """
    await WebhookService(db, settings).delete(user, endpoint_id)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
