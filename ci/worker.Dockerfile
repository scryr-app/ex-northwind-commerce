FROM node:26.15.0-bookworm-slim AS node
FROM python:3.14.6-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 libstdc++6 && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && \
    ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx && \
    npm install -g esbuild@0.25.12 && npm cache clean --force
RUN pip install --no-cache-dir pydantic==2.14.1
COPY manifest/scryr/src/scryr /usr/local/lib/python3.14/site-packages/scryr
COPY trials/smolvm/guest.py /opt/worker.py
RUN python -I -c "import scryr.jobs.plan" && node --version && esbuild --version
