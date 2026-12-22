# Deployment

How to put LedgerPilot on one Linux server for the pilot (plan §12, D-038). Everything runs in Docker Compose from [`deploy/`](../deploy/). Caddy provides HTTPS. Allow about an hour the first time; most of it is waiting for DNS and for Google.

```text
               Internet
                  │ 443 (and 80 → redirect)
             ┌────┴────┐
             │  Caddy  │  automatic Let's Encrypt certificates
             └─┬─────┬─┘
   app.DOMAIN  │     │  api.DOMAIN
        ┌──────┴┐  ┌─┴───┐     ┌────────┐
        │ front │  │ api │──┬──│ redis  │  rate-limit counters
        │ end   │  └──┬──┘  │  └────────┘
        └───────┘     │     │  ┌──────────┐   ┌───────────┐
                   ┌──┴──┐  └──│ postgres │───│ db-backup │ nightly pg_dump, 14 kept
                   │worker│────└──────────┘   └───────────┘
                   └──────┘  jobs, pollers, backups, checks
```

Only Caddy is reachable from outside. Business records stay in each organisation's Google Sheets and Drive. The server holds the platform database: accounts, sessions, encrypted tokens and jobs.

## 1. Server

- **Size:** 2 vCPU, 4 GB RAM, 40 GB disk. Building the frontend needs about 2 GB of memory. Examples: Hetzner CX22, DigitalOcean 4 GB Droplet, Google Compute Engine e2-medium. That is about $5–25 a month.
- **OS:** Ubuntu 24.04 LTS.
- **Region:** close to the pilot customers (e.g. Mumbai or Singapore for India).

On a fresh server, as root:

```bash
adduser deploy && usermod -aG sudo deploy        # then copy your SSH key to ~deploy/.ssh/authorized_keys
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw allow 443/udp && ufw enable
apt-get update && apt-get install -y unattended-upgrades git
curl -fsSL https://get.docker.com | sh           # Docker Engine + Compose plugin
usermod -aG docker deploy
```

Turn off SSH password login (`PasswordAuthentication no` in `/etc/ssh/sshd_config`), then sign in again as `deploy`.

## 2. Domain and DNS

Create two records pointing at the server's public IP. Add AAAA records too if the server has IPv6.

| Name | Type | Value |
|---|---|---|
| `app.DOMAIN` | A | server IPv4 |
| `api.DOMAIN` | A | server IPv4 |

Both must be subdomains of one domain: the sign-in cookie is shared through `COOKIE_DOMAIN=.DOMAIN`. Check that both names resolve with `dig +short app.DOMAIN` before deploying, or Caddy can't get certificates.

## 3. Code and settings

```bash
git clone <your repository URL> ledgerpilot && cd ledgerpilot/deploy
cp .env.example .env                  # DOMAIN, ACME_EMAIL, POSTGRES_PASSWORD
cp backend.env.example backend.env    # secrets and integrations
chmod 600 .env backend.env
```

- `POSTGRES_PASSWORD`: `openssl rand -base64 32 | tr -d '/+=' | cut -c1-32`.
- `SECRET_KEY` and `TOKEN_ENCRYPTION_KEYS`: run `uv run python -m app.cli keys` on your own machine, or on the server after the first build with `docker compose run --rm --no-deps api python -m app.cli keys`. Keep a copy of the encryption key in a password manager: database backups can't be read without it.
- The addresses (`FRONTEND_URL`, `CORS_ORIGINS`, `PUBLIC_API_URL`, `GOOGLE_REDIRECT_URI`, `COOKIE_DOMAIN`), `DATABASE_URL`, `REDIS_URL`, `ENVIRONMENT=production` and `LOG_JSON=true` come from `DOMAIN` in `compose.yml`. Don't set them in `backend.env`.

## 4. Providers (production clients)

Each provider needs the production addresses. Development clients stay separate, with localhost addresses.

| Provider | Where | What to set |
|---|---|---|
| **Google** (required) | Google Cloud console → APIs & Services → Credentials → a new **Web** OAuth client | Redirect URI `https://api.DOMAIN/api/v1/auth/google/callback` (sign-in, Drive and Gmail all use it). Put its ID and secret in `backend.env`. |
| Google consent screen | OAuth consent screen | App name, support e-mail, home page `https://app.DOMAIN`, privacy policy URL, authorised domain `DOMAIN`. **Publish** the app (out of "Testing"), or only listed test users can sign in. The scopes (`openid`, `email`, `profile`, `drive.file`) are non-sensitive, so no verification is needed. **Gmail** (`gmail.readonly`) is a restricted scope: keep `GMAIL_ENABLED=false` until Google's verification and security assessment (CASA) are done. |
| Anthropic | platform.claude.com → API keys | A production key in `ANTHROPIC_API_KEY`, and a monthly spend limit. |
| Sentry (recommended) | sentry.io → a Python project | `SENTRY_DSN` |
| Slack (optional) | [setup/slack.md](setup/slack.md) | Redirect `https://api.DOMAIN/api/v1/integrations/slack/callback`, Events `…/api/v1/webhooks/slack/events`, Interactivity `…/api/v1/webhooks/slack/interactions` |
| WhatsApp (optional) | [setup/whatsapp.md](setup/whatsapp.md) | Webhook `https://api.DOMAIN/api/v1/webhooks/whatsapp` |
| Xero (optional) | [setup/xero.md](setup/xero.md) | Redirect `https://api.DOMAIN/api/v1/integrations/xero/callback` |

## 5. Deploy

```bash
./deploy.sh
```

It builds both images and starts Postgres, Redis and the backup service. It backs up the database if one exists, runs the migrations, and starts everything. It then waits until `https://api.DOMAIN/api/v1/health/ready` answers. Then open `https://app.DOMAIN`, sign in with Google, create the organisation and connect Drive. The [launch checklist](launch.md) has the rest.

Useful commands (from `deploy/`):

| Task | Command |
|---|---|
| Status | `docker compose ps` |
| Logs | `docker compose logs -f --tail=100 api worker` |
| Pilot numbers | `docker compose exec api python -m app.cli pilot-report` |
| Feedback | `docker compose exec api python -m app.cli feedback` |
| More workers | `docker compose up -d --scale worker=2` |
| Shell in the database | `docker compose exec postgres psql -U ledgerpilot` |

## 6. Updates and rollback

```bash
./deploy.sh --pull        # git pull, back up the database, migrate, restart
```

Migrations are additive, so the previous version runs on the newer schema. To roll back, `git checkout <previous commit>` and `./deploy.sh`. Restore the database ([operations.md](operations.md#back-up-and-restore-the-platform-database)) only if a migration damaged data. The dump taken just before the migration is the newest one in the list.

The API and worker restart in a few seconds, and requests during that time fail. Deploy outside business hours during the pilot.

## 7. Monitoring

- **Uptime:** an external monitor (e.g. UptimeRobot, Better Stack) every minute on `https://api.DOMAIN/api/v1/health` and `https://api.DOMAIN/api/v1/health/jobs` (503 = background work is stuck), plus `https://app.DOMAIN/login`. Alerts by e-mail or phone.
- **Errors:** Sentry, when `SENTRY_DSN` is set.
- **Logs:** JSON on stdout. Docker keeps 10 × 20 MB per container. To keep them longer, ship them with a log agent (e.g. Better Stack, Grafana Alloy). Search by `request_id`.
- **Disk:** alert at 80 %. Docker images are pruned after a week by `deploy.sh`.
- **Certificates:** Caddy renews them on its own. `ACME_EMAIL` gets a notice if renewal keeps failing.

## 8. Backups

| What | How | Where |
|---|---|---|
| Platform database | `db-backup` service: nightly at 02:30 UTC, 14 kept, plus one before every migration | Docker volume `ledgerpilot_db-backups` |
| Off the server | Copy that volume daily to object storage (e.g. `rclone sync` from `/var/lib/docker/volumes/ledgerpilot_db-backups/_data` to Backblaze B2 or S3, from cron) | Your bucket |
| Whole server | The provider's weekly snapshots | Provider |
| Spreadsheets | Weekly Drive copies per organisation (in the app) | Each owner's Drive |
| Encryption key | A password manager, **not** next to the database backups | — |

Do a test restore once before the pilot: `deploy/scripts/restore-db.sh` lists the dumps, and `deploy/scripts/restore-db.sh <file>` restores one.

## Scaling beyond one server

Rate limits are already shared through Redis, the write lock through Postgres, and the job queue through Postgres. So the same images run on several servers behind a load balancer, with a managed Postgres and Redis. Set `FORWARDED_ALLOW_IPS` to the load balancer's range. Google Sheets quotas come first: see [production-readiness.md](production-readiness.md#known-limits-for-the-pilot).
