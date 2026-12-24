# Python Reverse Proxy

A Docker Compose lab for a Python reverse proxy. Phase 1 starts with two client
containers, two Python HTTP frontends, their shared Python backend, an OpenSSH
server, and a container reserved for the proxy. The HTTP and SSH services are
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
go directly to the frontends until the proxy listener is implemented.

To check the SSH server directly, use the lab key generated into a Docker
volume when the SSH service starts.

```bash
docker compose exec -T client-a ssh -o StrictHostKeyChecking=accept-new \
  -i /lab-ssh/id_ed25519 lab@ssh-backend hostname
```

The expected hostname is `ssh-backend`. Stop the lab with `docker compose down`.
