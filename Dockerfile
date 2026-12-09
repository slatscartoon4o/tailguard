# TailGuard — single image serving the API and the built frontend.
#
# Two stages: the frontend is built with Node, then only its dist/ is copied into a slim Python
# runtime. The result runs one process on one port, which is what the deployment expects.

# ---- stage 1: build the frontend ----
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- stage 2: runtime ----
FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PORT=19341 \
    USE_PROXY_POOL=0
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ ./backend/
# The app expects frontend/dist to sit beside backend/ at the repo root.
COPY --from=web /web/dist ./frontend/dist
WORKDIR /app/backend
EXPOSE 19341
CMD ["python", "-m", "app.main"]
