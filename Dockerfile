FROM python:3.11-slim-trixie@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

ARG SOURCE_REVISION=local
ARG RELEASE_VERSION=development
ARG SOURCE_REPOSITORY_URL=https://github.com/ShaneM9/shelfspace
LABEL org.opencontainers.image.title="Shelfspace: Server Edition" \
      org.opencontainers.image.source="${SOURCE_REPOSITORY_URL}" \
      org.opencontainers.image.revision="${SOURCE_REVISION}" \
      org.opencontainers.image.version="${RELEASE_VERSION}" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SHELFSPACE_DATA_DIR=/var/lib/shelfspace HOME=/var/lib/shelfspace
WORKDIR /app

# Freeze the security patch set independently from the base-image build date.
ARG DEBIAN_SNAPSHOT=20261219T120000Z
RUN sed -i \
    -e "s|http://deb.debian.org/debian-security|https://snapshot.debian.org/archive/debian-security/${DEBIAN_SNAPSHOT}/|" \
    -e "s|http://deb.debian.org/debian|https://snapshot.debian.org/archive/debian/${DEBIAN_SNAPSHOT}/|" \
    /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Check-Valid-Until=false -o Acquire::Retries=3 update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && find /usr/bin /usr/sbin -xdev -type f -perm /6000 -exec chmod a-s {} +

COPY requirements-common.txt requirements-server.txt requirements-container.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: \
        -r requirements-server.txt -c requirements-container.txt \
    && python -m pip check \
    && python -m pip uninstall -y setuptools wheel packaging pip

COPY server.py LICENSE THIRD_PARTY.md ./
COPY shelfspace/ shelfspace/
COPY migrations/ migrations/
RUN test "$RELEASE_VERSION" = development || test "$RELEASE_VERSION" = "$(python shelfspace/version.py product)"

USER 10001:10001
EXPOSE 8766
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=20s --timeout=5s --start-period=90s --retries=3 \
    CMD ["python", "server.py", "healthcheck"]
ENTRYPOINT ["python", "server.py"]
CMD ["serve"]
