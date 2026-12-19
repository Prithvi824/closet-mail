# closet-mail

A self-hosted email alias service in the style of addy.io, running on `closetcompute.online`.
It is run by an operator for the people they serve: each person gets a subdomain
(`acme.closetcompute.online`), every site gets its own address, mail is forwarded to their
real inboxes, and they can reply anonymously as the alias.

[![closet-mail demo video](docs/media/closet-mail-demo.jpg)](docs/media/closet-mail-demo.mp4)

## Features

- **Subdomains:** the operator creates one per person, with its own inboxes, aliases, catch-all, limits and daily send share. Suspend or retire it at any time.
- **Aliases:** random word or character aliases, custom aliases, subdomain aliases with optional catch-all, labels, bulk actions.
- **Forwarding:** to every ticked inbox, or to all default inboxes. A banner with one-click "block sender" and "disable alias" links, tracking-pixel removal, per-inbox PGP encryption.
- **Anonymous replies:** reply from your own inbox. The correspondent sees only the alias, and your address is removed from headers and body.
- **Webhook delivery:** an alias can POST its mail, signed, to an HTTP endpoint instead of forwarding it; mail the endpoint declines is forwarded as usual.
- **Protection:** Rspamd spam scoring with an encrypted quarantine, blocklists by address or domain, per-sender blocking.
- **Bounces:** every copy has its own Resend id, so webhooks and DSNs land on the exact inbox. An inbox is disabled after repeated hard bounces.
- **Metrics:** mail received, delivered, held and dropped per subdomain and per day; top sender domains, senders, aliases and inboxes; recent mail with the sender and every inbox it went to.
- **Status:** each subdomain's Cloudflare MX/SPF records, edge flag and inboxes are checked every 15 minutes.
- **Operator console:** only the operator signs in (TOTP and passkeys). Scoped API tokens per subdomain, health and dead-letter retry.
- **Operations:** data retention, health alerts by email, and nightly encrypted database backups to R2.

## How it works

```
Sender → Cloudflare Email Routing → edge Worker (KV check) → R2 + Queue
       → processor (home server, pulls over HTTPS) → Rspamd → transform → Resend SMTP → your inbox
```

- **Edge:** Cloudflare accepts mail only for known addresses, buffers it in R2 and queues a job. Mail waits there while the server is offline.
- **Server:** the processor pulls jobs, applies spam checks, blocking and rewriting, and sends through Resend.
- **Replies:** replies go to opaque `…@rp.closetcompute.online` addresses and come back out as the alias.
- **Dashboard and API:** served through a Cloudflare Tunnel, so the server opens no inbound ports.

## Webhook delivery

An alias can deliver its mail to a webhook endpoint instead of forwarding it. This is for mail a program should read, such as one-time codes.

**Setup**

1. The operator lists the hosts endpoints may point at in `WEBHOOK_ALLOWED_HOSTS` (comma-separated host names, no port, for example `mca-login,hooks.example.com`). Empty, the default, turns the feature off. `WEBHOOK_TIMEOUT_SECONDS` (default 10) bounds each request.
2. Create an endpoint under **Webhooks** in a subdomain (or `POST /api/v1/subdomains/{subdomain}/webhooks` with a token holding `webhooks:write`). The URL must be `http` or `https`, without credentials, on an allowed host. The signing secret (`whsec_…`) is shown once.
3. On an alias, choose the endpoint under **Deliver to webhook instead of forwarding** (API: `webhook_endpoint_id` on alias create or update; send `null` to detach).

**What is sent**

A `POST` with `Content-Type: application/json`, signed as [Standard Webhooks](https://www.standardwebhooks.com/):

| Header | Value |
|---|---|
| `webhook-id` | `msg_` + the first 32 hex characters of the SHA-256 of the message's storage key. The same on every retry, so use it to de-duplicate. |
| `webhook-timestamp` | Unix seconds. |
| `webhook-signature` | `v1,<base64 HMAC-SHA256>` over `{id}.{timestamp}.{body}`, keyed with the base64-decoded secret (without `whsec_`). |

```json
{
  "type": "mail.received",
  "alias": "acc-3-k7f3q9@acme.closetcompute.online",
  "received_at": "2026-12-18T08:28:19Z",
  "mail_from": "bounce@forwarder.example",
  "header_from": "noreply@sender.example",
  "subject": "Your one-time code",
  "message_id": "<...@sender.example>",
  "auth": {"spf": "fail", "dkim": "pass", "dmarc": "pass", "from_domain": "sender.example",
           "dkim_domains": ["sender.example", "gmail.com"]},
  "spam_score": 0.4,
  "text": "Your code is 1234. ..."
}
```

- `alias` and `header_from` (the address in the `From:` header) are lowercase; `mail_from` is the envelope sender.
- `auth` holds Cloudflare's SPF, DKIM and DMARC verdicts. `dkim_domains` lists the signing domain of every DKIM signature that passed. The receiver decides what to trust: closet-mail does not hold this mail back for failing DMARC before the POST.
- `spam_score` is the Rspamd score, or `null` when the scanner was unavailable.
- `text` is the text/plain body, or the HTML body converted to text, cut to 32768 characters. Attachments are not sent.

**How the reply is treated**

| Reply | Result |
|---|---|
| 2xx with JSON `{"handled": true}` | Consumed: nothing is forwarded. Logged as delivered with reason `webhook`. |
| Any other 2xx (including `{"handled": false}`) | Forwarded normally. |
| 5xx, timeout or connection error | Retried: the message goes back to the queue for 30 s and is then POSTed again with the same `webhook-id`. |
| Any other status (3xx, 4xx) | Forwarded normally, logged as `webhook_rejected`. Redirects are not followed. |

Other rules:

- Blocklists and the spam discard threshold (`SPAM_DISCARD_SCORE`) apply before the POST. Quarantine does not: mail in the quarantine band is still POSTed, and is quarantined only if the endpoint declines it.
- A consumed message does not count against the forwarding limits and needs no inbox. A declined message with no usable inbox is dropped (`no_recipient`).
- A consumed message is never POSTed twice, even if the queue redelivers it.
- A disabled or deleted endpoint, or one whose host is no longer in `WEBHOOK_ALLOWED_HOSTS`, is skipped: its aliases forward normally.
- The endpoint list shows the status code and time of the last delivery.

## Layout

| Path | Contents |
|---|---|
| `backend/` | Python 3.12 package `mailalias`: FastAPI API, mail processor, Celery worker (uv-managed) |
| `edge/` | `edge-inbound` Cloudflare Email Worker (TypeScript, wrangler) |
| `web/` | Dashboard SPA (Vite, React 19, TypeScript, TanStack Query, shadcn/ui) |
| `landing/` | Public landing page for the apex domain (Astro, Tailwind, Motion, Magic UI), deployed to Cloudflare Pages |
| `deploy/` | Dockerfiles, production and dev compose files, Caddyfile, Rspamd config, deploy scripts |
| `docs/runbook.md` | Deploy, webhooks, backups and restore, monitoring |
| `SECURITY.md` | How to report a vulnerability |

## Development

Prerequisites: uv, Node 22+, Docker.

```sh
cp deploy/.env.example deploy/.env   # then fill in real values (chmod 600)
make dev-up                          # Postgres :5433, Redis :6380, Rspamd :11333
cd backend && uv sync && uv run pytest
cd backend && uv run uvicorn mailalias.api.app:create_app --factory --reload   # API on :8000
cd edge && npm ci && npm test
cd web && npm ci && npm run dev      # proxies the API on :8000
cd landing && npm ci && npm run dev  # landing page on :4321
```

The encryption, hash and signing keys have no defaults. For local work put dev values in `backend/.env`; generate a Fernet key with `uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`. Don't run the processor or worker against the production queue from a dev machine.

| Task | Command |
|---|---|
| All tests | `make test` |
| Lint | `make lint` |
| Type-check | `make typecheck` |
| Migrate dev DB | `make migrate` |
| Regenerate web API types | `make api-types` |

## Deployment

CI publishes the production images to GHCR on every push to `main`. The server only pulls images: no source code is copied there. The landing page is a static site that CI publishes to Cloudflare Pages. See [`docs/runbook.md`](docs/runbook.md).

## Security

See [SECURITY.md](SECURITY.md) to report a vulnerability privately.

## License

[GNU Affero General Public License v3.0](LICENSE). If you run a modified version as a network service, you must offer its source to the service's users.

`backend/mailalias/data/wordlist.txt` is the EFF Short Wordlist, licensed CC BY 3.0 (Electronic Frontier Foundation).
