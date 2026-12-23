# The API and four of the agents share one image. The validator has its own.
FROM python:3.13-slim AS base
WORKDIR /app
COPY requirements.txt requirements-observability.txt requirements-visual.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-observability.txt
COPY shared shared
COPY agents agents
COPY api api
COPY toolchain/package.json toolchain/package-lock.json toolchain/
RUN useradd --create-home --uid 1000 app && mkdir /data && chown -R app /data /app/toolchain
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
USER app

# Builds and tests generated sites, and looks at them in a browser.
FROM base AS validator
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN pip install --no-cache-dir -r requirements-visual.txt && playwright install --with-deps chromium
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm
USER app
RUN cd toolchain && npm ci --ignore-scripts --no-audit --no-fund
CMD ["python", "-m", "agents.validator.main"]

FROM base AS app
CMD ["uvicorn", "api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
