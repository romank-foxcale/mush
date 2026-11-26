# S1 spike: one image with the three agent CLIs, each pinned.
# Debt for WP3: apt packages are not pinned to a snapshot date yet.
FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git ripgrep \
 && rm -rf /var/lib/apt/lists/*

RUN npm install -g --no-fund --no-audit @anthropic-ai/claude-code@2.1.319 @openai/codex@0.163.0 \
 && npm cache clean --force

ARG CURSOR_VERSION=2026.11.22-e9042b2
ARG CURSOR_SHA256=7663b1c5d1b56e095ef8e23bef38d66df6cfd665c4873470214e0e411f0f97b3
RUN curl -fsSL -o /tmp/cursor.tgz "https://downloads.cursor.com/lab/${CURSOR_VERSION}/linux/x64/agent-cli-package.tar.gz" \
 && echo "${CURSOR_SHA256}  /tmp/cursor.tgz" | sha256sum -c - \
 && mkdir -p /opt/cursor-agent && tar --strip-components=1 -xzf /tmp/cursor.tgz -C /opt/cursor-agent \
 && ln -s /opt/cursor-agent/cursor-agent /usr/local/bin/cursor-agent \
 && rm /tmp/cursor.tgz

USER node
WORKDIR /trail
