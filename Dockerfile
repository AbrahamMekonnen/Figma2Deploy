# One image for the API and the agents; docker-compose picks the command.
FROM python:3.13-slim AS base
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared shared
COPY agents agents
COPY api api
COPY toolchain/package.json toolchain/package-lock.json toolchain/
RUN useradd --create-home --uid 1000 app && mkdir /data && chown -R app /data /app/toolchain
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
USER app

# The validator also needs Node and the packages that generated sites use.
FROM base AS validator
USER root
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm
USER app
RUN cd toolchain && npm ci --ignore-scripts --no-audit --no-fund
CMD ["python", "-m", "agents.validator.main"]

FROM base
CMD ["uvicorn", "api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
