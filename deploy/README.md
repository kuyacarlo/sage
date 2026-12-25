# SAGE deployment

Live URL: <https://sage.kuyacarlo.dev>

## Topology

- **andromeda** runs the app containers and Postgres:
  - `sage-db` — `docker.io/library/postgres:17-alpine`, named volume `sage_db_data`, network `sage`
  - `sage-web` — `localhost/sage:latest`, built from this repo, published only on the
    NetBird address `100.112.14.246:5463` (not LAN/public)
  - Env file: `/home/kaoru/sage/sage.env` (mode `600`, generated on host; never committed)
  - Source/build context: `/home/kaoru/sage/src`
  - Quadlet units: `~/.config/containers/systemd/sage/sage-db.container`, `sage-web.container`
  - Backups: `sage-backup.timer` runs `/home/kaoru/sage/backup.sh` daily at 03:30,
    writes gzipped custom-format dumps to `/home/kaoru/sage/backups`, keeps 14 days
- **milkyway** terminates TLS and reverse-proxies `sage.kuyacarlo.dev` to
  `http://100.112.14.246:5463` over NetBird in `/srv/caddy/Caddyfile`. Caddy
  overwrites `X-Forwarded-For`/`X-Real-IP` with `{remote_host}` so app rate
  limits key on the real client IP.
  DNS `sage.kuyacarlo.dev` already points at milkyway.

## Hardening

- Public write endpoint `POST /api/syllabi` is limited per client IP:
  5 requests/minute and 20/hour (in-process sliding window in `sage/security.py`).
- Request bodies over 256 KB are rejected with 413 before parsing.
- Pydantic caps syllabus text at 200k chars, title at 200, filename at 255, hint at 200.
- Security headers on every response: `X-Content-Type-Options`, `X-Frame-Options`,
  `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security`.
- Web port is bound to the mesh address only; public access goes through Caddy.
- Postgres data lives in the `sage_db_data` volume; daily backup + verified restore.

### Restore drill

```sh
latest=$(ls -1t /home/kaoru/sage/backups/sage-*.dump.gz | head -1)
podman exec sage-db createdb -U sage sage_restore_check
gzip -dc "$latest" | podman exec -i sage-db pg_restore -U sage -d sage_restore_check --no-owner
podman exec sage-db psql -U sage -d sage_restore_check -tAc "select count(*) from courses;"
podman exec sage-db dropdb -U sage sage_restore_check
```

## Update deploy

```sh
# 1. Copy the updated build context to andromeda
tar -cf - pyproject.toml uv.lock Dockerfile .dockerignore sage \
  | ssh andromeda 'tar -C ~/sage/src -xf -'

# 2. Rebuild and restart the web unit
ssh andromeda 'cd ~/sage/src && podman build -t localhost/sage:latest . && systemctl --user restart sage-web.service'

# 3. Verify
curl -fsS https://sage.kuyacarlo.dev/health
```

The database migration (`001_init.sql`) runs automatically on app startup via
`sage/database.py`; data survives rebuilds in the `sage_db_data` volume.

## Upstream cache snapshot

SAGE keeps a read-through cache of kurso documents in Postgres
(`upstream_documents`). Production is seeded from a kurso snapshot (969 docs)
so programs, search, CMO reads, and course extraction keep working if kurso is
down. Seed/refresh it with:

```sh
# snapshot dir: cmo_index.jsonl + downloads/<year>/*.md
podman run --rm --network sage --env-file /home/kaoru/sage/sage.env \
  -v /home/kaoru/sage/snapshot:/snapshot:Z localhost/sage:latest \
  python /app/scripts/cache_kurso_snapshot.py /snapshot
```

The cache is also included in the daily Postgres backup.

## Caddy

The explicit `sage.kuyacarlo.dev` block is in `deploy/milkyway/caddy.sage.snippet`.
After editing `/srv/caddy/Caddyfile` on milkyway:

```sh
podman exec caddy caddy reload --config /etc/caddy/Caddyfile
```
