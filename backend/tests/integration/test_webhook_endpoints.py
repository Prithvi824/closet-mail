"""Webhook endpoints: CRUD, the host allowlist, token scopes and attaching one to an alias."""

# 1st party imports
import base64
import uuid
from collections.abc import AsyncIterator

# 3rd party imports
import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

# local imports
from mailalias.config import get_settings
from mailalias.models import User, UserRole, WebhookEndpoint
from mailalias.services.users import UserService
from mailalias.services.webhooks import WebhookService
from tests.integration.harness import sub

BASE = sub("wanda", "")  # this file's subdomain scope
API = f"{BASE}/webhooks"
ALIASES = f"{BASE}/aliases"
PASSWORD = "correct horse battery"
ALLOWED_HOST = "hooks.test"
URL = f"http://{ALLOWED_HOST}:8000/otp-inbox"

pytestmark = pytest.mark.usefixtures("dispatched", "relaxed_rate_limits")


@pytest.fixture
def allowed_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn webhook delivery on for one host.

    Args:
        monkeypatch: Pytest monkeypatch.
    Returns:
        None.
    """
    monkeypatch.setattr(get_settings(), "webhook_allowed_hosts", f" {ALLOWED_HOST.upper()} ,")


@pytest.fixture
async def wanda(client: httpx.AsyncClient, session: AsyncSession, allowed_hosts: None) -> User:
    """Operator "wanda", logged in on `client`, with webhook delivery turned on.

    Args:
        client: HTTP client.
        session: Test session.
        allowed_hosts: Allowlist fixture.
    Returns:
        The user.
    """
    user = await UserService(session).create_user(
        "wanda", "wanda@example.com", PASSWORD, UserRole.ADMIN
    )
    await session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"username": "wanda", "password": PASSWORD}
    )
    assert login.status_code == 200
    return user


@pytest.fixture
async def bare(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """A client without cookies or the CSRF header, like a script would be.

    Args:
        app: Application.
    Returns:
        An async iterator yielding the client.
    """
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        yield client


async def _create(client: httpx.AsyncClient, name: str = "mca-login") -> dict[str, str]:
    """Create an endpoint through the API.

    Args:
        client: Signed-in client.
        name: Endpoint label.
    Returns:
        The creation response body.
    """
    created = await client.post(API, json={"name": name, "url": URL})
    assert created.status_code == 201, created.text
    return dict(created.json())


async def test_create_returns_the_secret_once(
    client: httpx.AsyncClient, session: AsyncSession, wanda: User
) -> None:
    """Creation returns whsec_<32 bytes base64>; list and update never do."""
    created = await _create(client)
    secret = created["secret"]
    assert secret.startswith("whsec_") and len(base64.b64decode(secret[6:])) == 32
    assert created["enabled"] is True and created["last_status"] is None

    (listed,) = (await client.get(API)).json()
    assert "secret" not in listed
    assert (listed["id"], listed["name"], listed["url"]) == (created["id"], "mca-login", URL)
    patched = await client.patch(f"{API}/{created['id']}", json={"name": "renamed"})
    assert patched.status_code == 200 and "secret" not in patched.json()

    row = await session.get(WebhookEndpoint, uuid.UUID(created["id"]))
    assert row is not None and row.secret == secret and row.user_id == wanda.id


async def test_disallowed_urls_are_refused(client: httpx.AsyncClient, wanda: User) -> None:
    """Hosts off the allowlist, other schemes and userinfo all answer 422."""
    bad_urls = (
        "http://elsewhere.test/hook",
        f"ftp://{ALLOWED_HOST}/hook",
        f"http://user:pw@{ALLOWED_HOST}/hook",
        f"http://{ALLOWED_HOST}.evil.test/hook",
        "not a url",
    )
    for url in bad_urls:
        response = await client.post(API, json={"name": "x", "url": url})
        assert response.status_code == 422, url
        assert response.json()["error"]["code"] == "webhook_host_not_allowed", url
    assert (await client.get(API)).json() == []

    created = await _create(client)
    moved = await client.patch(f"{API}/{created['id']}", json={"url": bad_urls[0]})
    assert moved.status_code == 422
    assert moved.json()["error"]["code"] == "webhook_host_not_allowed"


async def test_empty_allowlist_turns_the_feature_off(
    client: httpx.AsyncClient, wanda: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no allowed hosts, every create answers 422 webhooks_disabled."""
    monkeypatch.setattr(get_settings(), "webhook_allowed_hosts", "")
    response = await client.post(API, json={"name": "x", "url": URL})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "webhooks_disabled"


async def test_update_and_delete(client: httpx.AsyncClient, wanda: User) -> None:
    """PATCH changes name, URL and enabled; DELETE removes it and detaches its aliases."""
    created = await _create(client)
    path = f"{API}/{created['id']}"
    new_url = f"https://{ALLOWED_HOST}/v2"
    patched = await client.patch(path, json={"url": new_url, "enabled": False})
    assert patched.status_code == 200
    assert (patched.json()["url"], patched.json()["enabled"]) == (new_url, False)
    assert patched.json()["name"] == "mca-login"

    alias = await client.post(
        ALIASES, json={"local_part": "otp", "webhook_endpoint_id": created["id"]}
    )
    assert alias.status_code == 201 and alias.json()["webhook_endpoint_id"] == created["id"]

    assert (await client.delete(path)).status_code == 204
    assert (await client.get(API)).json() == []
    assert (await client.delete(path)).status_code == 404
    assert (await client.patch(path, json={"name": "gone"})).status_code == 404


async def test_alias_attach_and_detach(client: httpx.AsyncClient, wanda: User) -> None:
    """PATCH attaches an endpoint, leaves it alone when omitted, and detaches on explicit null."""
    endpoint = await _create(client)
    alias = (await client.post(ALIASES, json={"local_part": "otp"})).json()
    assert alias["webhook_endpoint_id"] is None
    path = f"{ALIASES}/{alias['id']}"

    attached = await client.patch(path, json={"webhook_endpoint_id": endpoint["id"]})
    assert attached.status_code == 200
    assert attached.json()["webhook_endpoint_id"] == endpoint["id"]

    untouched = await client.patch(path, json={"description": "MCA OTP inbox"})
    assert untouched.json()["webhook_endpoint_id"] == endpoint["id"]
    assert (await client.get(path)).json()["webhook_endpoint_id"] == endpoint["id"]

    detached = await client.patch(path, json={"webhook_endpoint_id": None})
    assert detached.status_code == 200 and detached.json()["webhook_endpoint_id"] is None


async def test_another_users_endpoint_cannot_be_attached(
    client: httpx.AsyncClient, session: AsyncSession, wanda: User
) -> None:
    """An endpoint of a different subdomain answers 404 on alias create and update."""
    other = await UserService(session).create_user("other", "other@example.com", PASSWORD)
    foreign, _ = await WebhookService(session, get_settings()).create(other, "theirs", URL)
    await session.commit()

    created = await client.post(
        ALIASES, json={"local_part": "steal", "webhook_endpoint_id": str(foreign.id)}
    )
    assert created.status_code == 404

    alias = (await client.post(ALIASES, json={"local_part": "mine"})).json()
    patched = await client.patch(
        f"{ALIASES}/{alias['id']}", json={"webhook_endpoint_id": str(foreign.id)}
    )
    assert patched.status_code == 404
    assert (await client.get(f"{ALIASES}/{alias['id']}")).json()["webhook_endpoint_id"] is None
    # The other subdomain's endpoint is not reachable through this one's routes either.
    assert (await client.delete(f"{API}/{foreign.id}")).status_code == 404
    assert (await client.patch(f"{API}/{foreign.id}", json={"name": "x"})).status_code == 404


async def test_token_scopes(
    client: httpx.AsyncClient, bare: httpx.AsyncClient, wanda: User
) -> None:
    """webhooks:read lists, webhooks:write creates, and other scopes are refused."""

    async def token(scopes: list[str]) -> dict[str, str]:
        """Issue a token and return its bearer header.

        Args:
            scopes: Token scopes.
        Returns:
            Headers.
        """
        made = await client.post(f"{BASE}/tokens", json={"name": "script", "scopes": scopes})
        assert made.status_code == 201, made.text
        return {"Authorization": f"Bearer {made.json()['token']}"}

    reader = await token(["webhooks:read"])
    writer = await token(["webhooks:write"])
    aliases_only = await token(["aliases:read", "aliases:write"])
    body = {"name": "by-token", "url": URL}

    assert (await bare.get(API, headers=reader)).status_code == 200
    assert (await bare.post(API, json=body, headers=reader)).status_code == 403
    assert (await bare.get(API, headers=aliases_only)).status_code == 403
    assert (await bare.get(API, headers=writer)).status_code == 403
    created = await bare.post(API, json=body, headers=writer)
    assert created.status_code == 201 and created.json()["secret"].startswith("whsec_")
    everything = await token(
        [
            "aliases:read",
            "aliases:write",
            "recipients:read",
            "contacts:write",
            "webhooks:read",
            "webhooks:write",
        ]
    )
    assert (await bare.get(API, headers=everything)).status_code == 200
