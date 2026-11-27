# The mush agent image: the pinned agent CLIs on a pinned base (plan WP3, M20). Built by mush; the tag is a hash
# of this folder, so a change here builds a new image.
FROM docker.io/library/node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

# apt from a fixed Debian snapshot, so a rebuild installs the same packages.
ARG SNAPSHOT=20261120T000000Z
RUN rm -f /etc/apt/sources.list.d/debian.sources \
 && printf '%s\n' \
    "deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/${SNAPSHOT} bookworm main" \
    "deb [check-valid-until=no] http://snapshot.debian.org/archive/debian-security/${SNAPSHOT} bookworm-security main" \
    > /etc/apt/sources.list \
 && apt-get -o Acquire::Retries=5 update \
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

# uv for the install phase: it updates a Python lockfile after a writer changed pyproject.toml (plan D19).
ARG UV_VERSION=0.13.1
ARG UV_SHA256=eadd9d27c134ab5ac1ffd4473b97a741407f3ea238288f03121fc4deddf90220
RUN curl -fsSL -o /tmp/uv.tgz "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-x86_64-unknown-linux-gnu.tar.gz" \
 && echo "${UV_SHA256}  /tmp/uv.tgz" | sha256sum -c - \
 && tar --strip-components=1 -xzf /tmp/uv.tgz -C /usr/local/bin uv-x86_64-unknown-linux-gnu/uv \
 && rm /tmp/uv.tgz
# uv lock needs an interpreter that fits requires-python; uv pins these builds. No downloads at run time.
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
RUN uv python install 3.11 3.12 3.13 && chmod -R a+rX /opt/uv-python && rm -rf /root/.cache
ENV UV_PYTHON_DOWNLOADS=never UV_CACHE_DIR=/tmp/uv-cache

COPY entry.sh /usr/local/bin/mush-entry
RUN chmod 0755 /usr/local/bin/mush-entry
USER node
WORKDIR /trail
ENTRYPOINT ["/usr/local/bin/mush-entry"]
