ARG PYTHON_IMAGE=docker.io/library/python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
FROM docker.io/library/node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS node
FROM ${PYTHON_IMAGE} AS dev
COPY --from=node /usr/local/ /opt/node/
ENV PATH="/opt/node/bin:$PATH" UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates tzdata make openssl libstdc++6 && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir --only-binary=:all: uv==0.9.18
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --group board --group checks
ARG PROFILE=dev
RUN case "$PROFILE" in \
        maps) packages="poppler-utils g++ pkg-config libgeos-dev=3.11.1-1"; \
            if [ "$(dpkg --print-architecture)" = ppc64el ]; then \
                packages="$packages libjpeg-dev zlib1g-dev libopenblas-dev"; \
            fi ;; \
        browser) packages="libatomic1" ;; \
        desktop) packages="binutils git libarchive-tools xz-utils" ;; \
        deploy) packages="rsync openssh-client" ;; \
        *) exit 0 ;; \
    esac && apt-get update && apt-get install -y --no-install-recommends $packages && rm -rf /var/lib/apt/lists/*
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN case "$PROFILE" in \
        browser) uv sync --locked --inexact --group browser && /opt/venv/bin/python -m playwright install --with-deps chromium --only-shell ;; \
        maps) uv sync --locked --inexact --group maps --no-binary-package shapely ;; \
        desktop) uv sync --locked --inexact --group desktop ;; \
        deploy) printf '%s\n' 'IdentitiesOnly yes' 'IdentityFile /work/private/transfer/id_ed25519' \
            'UserKnownHostsFile /work/private/transfer/known_hosts' > /etc/ssh/ssh_config.d/cheyenne.conf ;; \
        dev) true ;; \
        *) exit 1 ;; \
    esac
ENV HOME=/tmp
ENTRYPOINT ["uv", "run", "--offline", "--no-sync", "poe"]

COPY . .
RUN chmod -R a+rX /work
CMD ["dev"]
