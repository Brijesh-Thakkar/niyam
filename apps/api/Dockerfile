# The API's image. Build it from the root of the repository:
#   docker build --file apps/api/Dockerfile .
# Nothing here is secret: every secret comes from the host when the container starts (SEC-21).

FROM python:3.14-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS base

FROM base AS build
ADD --checksum=sha256:0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab \
    https://github.com/astral-sh/uv/releases/download/0.13.15/uv-x86_64-unknown-linux-gnu.tar.gz \
    /tmp/uv.tar.gz
RUN tar -xzf /tmp/uv.tar.gz -C /usr/local/bin --strip-components=1 uv-x86_64-unknown-linux-gnu/uv

# Use this image's Python and never download another. Compile now, because the final image can't.
ENV UV_PYTHON=/usr/local/bin/python3.14 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/niyam \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1
WORKDIR /build
COPY . .
# --locked fails if uv.lock is out of date, and uv checks the hash of every package in it.
RUN uv sync --locked --no-dev --no-editable --package niyam-api
# numpy brings its own tests, and the image needs none. The folder of the floor can be missing.
RUN find /opt/niyam \( -name tests -o -name conftest.py \) -prune -exec rm -rf {} + && mkdir -p config

FROM base
# The base image includes pip, and a copy of it inside ensurepip. The API needs neither.
RUN rm -rf /usr/local/bin/pip* \
    /usr/local/lib/python3.14/site-packages/pip* \
    /usr/local/lib/python3.14/ensurepip
COPY --from=build /opt/niyam /opt/niyam
COPY --from=build /build/config /opt/niyam-config
# The Postgres driver has its own OpenSSL, which looks for certificates in another place.
ENV PATH=/opt/niyam/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    ANSWER_FLOOR_FILE=/opt/niyam-config/answers-v0.1.json
WORKDIR /
USER 10001:10001
CMD ["python", "-m", "niyam_api"]
