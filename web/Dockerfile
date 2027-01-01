FROM node:22-bookworm-slim AS frontend
WORKDIR /src/desktop
COPY desktop/package.json desktop/package-lock.json ./
RUN npm ci
COPY desktop/ ./
RUN npm run build:web

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 XDG_CONFIG_HOME=/data
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY vision/ ./vision/
COPY --from=frontend /src/vision/web_assets/ ./vision/web_assets/
RUN pip install --no-cache-dir '.[web]' \
    && groupadd --gid 10001 vision \
    && useradd --uid 10001 --gid vision --create-home vision \
    && mkdir -p /data \
    && chown vision:vision /data
USER vision
VOLUME /data
EXPOSE 8766
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8766/web/session', timeout=4)"
CMD ["vision", "web", "--host", "0.0.0.0", "--port", "8766"]
