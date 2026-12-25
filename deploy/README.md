# SAGE deployment

Live URL: <https://sage.kuyacarlo.dev>

## Topology

- **andromeda** runs the app containers and Postgres:
  - `sage-db` — `docker.io/library/postgres:17-alpine`, named volume `sage_db_data`, network `sage`
  - `sage-web` — `localhost/sage:latest`, built from this repo, published on `0.0.0.0:5463`
  - Env file: `/home/kaoru/sage/sage.env` (mode `600`, generated on host; never committed)
  - Source/build context: `/home/kaoru/sage/src`
  - Quadlet units: `~/.config/containers/systemd/sage/sage-db.container`, `sage-web.container`
- **milkyway** terminates TLS and reverse-proxies `sage.kuyacarlo.dev` to
  `http://100.112.14.246:5463` over NetBird in `/srv/caddy/Caddyfile`.
  DNS `sage.kuyacarlo.dev` already points at milkyway.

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

## Caddy

The explicit `sage.kuyacarlo.dev` block is in `deploy/milkyway/caddy.sage.snippet`.
After editing `/srv/caddy/Caddyfile` on milkyway:

```sh
podman exec caddy caddy reload --config /etc/caddy/Caddyfile
```
