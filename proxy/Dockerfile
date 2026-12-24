FROM python:3.12-slim-bookworm
WORKDIR /app
COPY main.py http_forwarding.py tcp_forwarding.py traffic.py ./
CMD ["python", "-u", "main.py", "/etc/reverse-proxy/config.json"]
