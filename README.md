# Python Reverse Proxy

A Docker Compose lab for a Python reverse proxy. Phase 1 starts with two client
containers, two Python HTTP frontends, their shared Python backend, an OpenSSH
server, and the Python proxy. The HTTP and SSH services are
accessed from within the Compose network.

## Phase 1 · Step 1

```bash
docker compose up --build --wait --wait-timeout 30
docker compose ps
docker compose exec -T client-a curl -fsS http://frontend-a:8000/catalog
docker compose exec -T client-b curl -fsS http://frontend-b:8000/catalog
```

Compose waits for the HTTP health checks. Each frontend check also makes a
request to the shared backend. Both responses include
`Hello from the shared backend` and identify their own frontend. The requests
go directly to the frontends until HTTP forwarding is implemented.

To check the SSH server directly, use the lab key generated into a Docker
volume when the SSH service starts.

```bash
docker compose exec -T client-a ssh -o StrictHostKeyChecking=accept-new \
  -i /lab-ssh/id_ed25519 lab@ssh-backend hostname
```

The expected hostname is `ssh-backend`. Stop the lab with `docker compose down`.

## Phase 1 · Step 2

The proxy reads its bind addresses and ports from `config/config.json` at
startup. The HTTP handler returns a temporary readiness response, and the SSH
listener accepts and closes connections until the TCP relay is implemented.

With the Step 1 lab running, rebuild the proxy and test its HTTP listener.

```bash
docker compose up -d --build proxy
docker compose exec -T client-a curl -fsS --retry 5 --retry-connrefused http://catalog.test:8080/
docker compose logs proxy
```

Expect `Proxy HTTP listener is ready`. The logs show the HTTP and SSH listener
addresses. To test a configuration-only change, edit the HTTP port in
`config/config.json` from `8080` to `8088`, then run:

```bash
docker compose restart proxy
docker compose exec -T client-a curl -fsS --retry 5 --retry-connrefused http://catalog.test:8088/
```

Restore port `8080` and restart the proxy again after the check.
