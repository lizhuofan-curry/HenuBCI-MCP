FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
WORKDIR /srv
ENV PYTHONPATH=/srv/deps PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY deps/ /srv/deps/
COPY service.py /srv/
COPY henubci_mcp/ /srv/henubci_mcp/
COPY business.py chat.py grant_store.py app.py claude.py claude_auth.py oauth_views.py oauth_routes.py tool_catalog.py upstream.py gateway.py __init__.py index.html /srv/mobile/
USER 65532:65532
CMD ["python","-m","uvicorn","mobile.app:factory","--factory","--host","0.0.0.0","--port","8080","--no-access-log","--no-proxy-headers","--limit-concurrency","32","--log-level","warning"]
