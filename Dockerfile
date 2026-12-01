# Timber as one container: the React site is built, then served by the API from the same origin.
#   docker build -t timber .
#   docker run -p 8000:8000 -e DATABASE_URL=... -e SECRET_KEY=... timber

# 1. Build the React site
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2. The API
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app/backend
COPY backend/requirements.txt backend/constraints.txt ./
RUN pip install -r requirements.txt -c constraints.txt
COPY backend/ ./
COPY --from=web /web/dist /app/frontend/dist
RUN useradd --create-home clearbank && chown -R clearbank /app
USER clearbank
ENV PORT=8000
EXPOSE 8000
# --proxy-headers: behind the host's load balancer, so rate limits see each visitor's address, not the proxy's.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
