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
`Hello from the shared backend` and identify their own frontend. These commands
check each frontend directly.

To check the SSH server directly, use the lab key generated into a Docker
volume when the SSH service starts.

```bash
docker compose exec -T client-a ssh -o StrictHostKeyChecking=accept-new \
  -i /lab-ssh/id_ed25519 lab@ssh-backend hostname
```

The expected hostname is `ssh-backend`. Stop the lab with `docker compose down`.

## Phase 1 · Step 2

The proxy reads its bind addresses and ports from `config/config.json` at
startup.

With the Step 1 lab running, rebuild the proxy and test its HTTP listener.

```bash
docker compose up -d --build proxy
docker compose exec -T client-a curl -fsS --retry 5 --retry-connrefused http://catalog.test:8080/catalog
docker compose logs proxy
```

Expect the Frontend A page. The logs show the HTTP and SSH listener addresses.
To test a configuration-only change, edit the HTTP port in
`config/config.json` from `8080` to `8088`, then run:

```bash
docker compose restart proxy
docker compose exec -T client-a curl -fsS --retry 5 --retry-connrefused http://catalog.test:8088/catalog
```

Restore port `8080` and restart the proxy again after the check.

## Phase 1 · Step 3

The proxy forwards one HTTP request per connection to the configured
destination. Requests with bodies use `Content-Length`. Response bodies
stream according to their length or until the upstream closes its connection.
Chunked transfer encoding and protocol upgrades are outside this milestone.

```bash
docker compose up --build --wait --wait-timeout 30
docker compose exec -T client-a curl -fsS --retry 5 --retry-connrefused http://catalog.test:8080/catalog
docker compose exec -T client-a curl -fsSi --data-binary 'phase 1 body check' http://catalog.test:8080/echo
```

The GET returns the Frontend A page and the shared-backend message. The POST
returns status `201`, `Content-Type: application/octet-stream`,
`Content-Length: 18`, and the exact body `phase 1 body check`.

## Phase 1 · Step 4

Routes in `http_routes` match the request hostname, path prefix, and optional
method. A prefix matches whole path segments. The longest matching prefix wins,
and a method-specific route takes priority over a method-independent route
with the same host and prefix. The proxy ignores the query string when matching
and forwards the original request target, including the query. A request
without a matching route gets `404 Not Found`.

```bash
docker compose up --build --wait --wait-timeout 30
docker compose exec -T client-a curl -fsS --retry 5 --retry-connrefused http://catalog.test:8080/catalog
docker compose exec -T client-a curl -fsS http://preview.test:8080/catalog
docker compose exec -T client-a curl -fsS http://catalog.test:8080/preview
```

The three responses should identify Frontend A, Frontend B, and Frontend B,
respectively. `POST /echo` on `catalog.test` still reaches Frontend A.

```bash
docker compose exec -T client-a curl -fsSi \
  -H 'Connection: X-Test' -H 'X-Test: request' \
  -H 'X-Forwarded-For: 203.0.113.99' http://catalog.test:8080/headers
```

Expect JSON with `host` set to `frontend-a:8000`, `x_forwarded_for` set to the
client container's IP, and `x_test` set to `null`. The response headers omit
`X-Test` and include `Connection: close` for the proxy's own connection.

## Phase 1 · Step 5

A route with an `upstreams` list selects destinations in order, wraps back to
the first, and keeps its position independently of other routes. Routes with a
single `upstream` keep their configured destination.

With `rate_limit` set to `null`, run the balancing test.

```bash
docker compose up --build --wait --wait-timeout 30
for i in 1 2 3 4; do
  docker compose exec -T client-a curl -fsS http://catalog.test:8080/balanced
  printf '\n'
done
```

Expect Frontend A, Frontend B, Frontend A, Frontend B with a freshly started
proxy. If requests already used that pool, the sequence may start at Frontend B
and still alternate.

For the limiter test, set `"rate_limit": {"requests": 3, "window_seconds": 60}`
in `config/config.json`. Restart the proxy and run the requests below in one
block. The first request waits for the listener on an unmatched path, which
doesn't consume the quota.

```bash
docker compose restart proxy
docker compose exec -T client-a curl -sS --retry 5 --retry-connrefused \
  -o /dev/null http://catalog.test:8080/_wait
for i in 1 2 3 4; do
  docker compose exec -T client-a curl -sS -o /dev/null -w '%{http_code}\n' http://catalog.test:8080/catalog
done
docker compose exec -T client-b curl -sS -o /dev/null -w '%{http_code}\n' http://catalog.test:8080/catalog
sleep 60
docker compose exec -T client-a curl -sS -o /dev/null -w '%{http_code}\n' http://catalog.test:8080/catalog
```

Expect `200, 200, 200, 429` from client A, then `200` from client B and `200`
from client A after the window resets. The limiter counts matched requests
across routes by the client's socket IP. Fixed windows are measured from proxy
startup, and a `429` includes the remaining seconds in `Retry-After`.

Restore `"rate_limit": null` and restart the proxy after the test.

## Phase 1 · Step 6

The TCP listener on port `2222` connects each session to `ssh_upstream`,
which points to `ssh-backend:22`. The client and SSH server authenticate
directly through the relay.

```bash
docker compose up --build --wait --wait-timeout 30
docker compose exec -T client-a ssh -o StrictHostKeyChecking=accept-new \
  -i /lab-ssh/id_ed25519 -p 2222 lab@proxy hostname
```

Expect `ssh-backend`. To test concurrency, run the SSH command again without
`hostname` or `-T` and leave the shell open. In a second terminal, run:

```bash
docker compose exec -T client-b curl -fsS http://catalog.test:8080/catalog
```

Expect the Frontend A page while SSH is still open, then type `exit` in the
SSH session.
