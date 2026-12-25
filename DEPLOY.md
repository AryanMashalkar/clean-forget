# Hosting a demo

**Untested.** No Docker daemon was available where these files were written: only `docker compose config`
has been run on them. The images have never been built or started.

Needs one VM (start with 2 vCPU, 4 GB RAM, 20 GB disk; not measured), Docker with compose, and outbound
internet (Go, npm and Python packages at build time, Meko's models at first start).

```sh
git clone <this repository> && cd clean-forget
printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .env    # letters and digits only
echo 'CF_PUBLIC_URL=https://demo.example.com' >> .env
docker compose up -d --build                       # the first build takes several minutes
docker compose logs app                            # prints the one-time pairing link
docker compose exec app python -m cleanforget.cloudcheck
```

## TLS

The app is published on `127.0.0.1:8099` only. The token travels with every request, so put HTTPS in front
of it, for example with [Caddy](https://caddyserver.com): `caddy reverse-proxy --from demo.example.com --to
127.0.0.1:8099`.

## Token handling

- The pairing link works once. Everyone after that pastes the API token:
  `docker compose exec app sh -c "od -An -tx1 /app/.secrets/api.token | tr -d ' \n'"`
- Give it to judges privately. Never put it, or `.env`, in the repository or a public page.
- To revoke: `docker compose exec app rm /app/.secrets/api.token && docker compose restart app`.
- Meko's own token stays inside the containers; Meko's port is not published.

## What the public mode does (`CF_PUBLIC=1`, set in compose.yaml)

- Stores only the story's own notes about its invented customers, word for word. `POST /subjects`,
  `/search`, `/artifacts`, other notes and every `DELETE` are refused, so a visitor cannot get text of their
  own stored. What they type into "Try to get them back" still passes through the app to Meko, unrecorded. Say "synthetic data only" on wherever you link it.
- Rate limits: 240 requests a minute for one address, and for the expensive ones (new room, erase, campaign,
  searches) 20 a minute for one address and 60 for everyone with the token. Behind a proxy all visitors share
  one address, so these act as totals, and a stranger's requests count against the 240 too. To tell visitors
  apart, put `FORWARDED_ALLOW_IPS=*` in `.env`: safe only while the port stays on `127.0.0.1` behind a proxy
  that overwrites `X-Forwarded-For`, as Caddy does by default.
- Request bodies over 32 kB are refused.

## Limits

- **One room, shared.** Everyone with the token sees the same customers, and anyone can open a new room
  while another is watching. It is a demo for one viewer at a time.
- The limits are in memory in one process. They are not protection against a determined flood.
- Back up nothing: all of it is throwaway. `docker compose down -v` removes every volume.
