# The Clean Forget web app. Meko is its own image (deploy/meko.Dockerfile); see DEPLOY.md.
FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# The same user id as Meko's: they share the token file and the upload folder.
RUN useradd --uid 10001 --create-home app && mkdir -p /app/.secrets /shared/tmp && chown -R app /app/.secrets /shared
COPY cleanforget/ cleanforget/
COPY --from=web /web/dist web/dist
USER app
CMD ["python", "-m", "cleanforget.web"]
