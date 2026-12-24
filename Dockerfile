# RoomVision AI: one container runs the API and serves the web app.
# Works on Render, Koyeb, Hugging Face Spaces (Docker) or any host that runs containers.

# 1) build the web app
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
# same address as the API, so VITE_API_URL stays empty
RUN npm run build

# 2) the API
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    RV_DATA_DIR=/app/data RV_WEB_DIST=/app/web/dist
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=web /web/dist /app/web/dist
RUN mkdir -p /app/data && useradd -m app && chown -R app /app/data
USER app
# hosts give the port in $PORT (Render, Koyeb); Hugging Face uses 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips='*'"]
