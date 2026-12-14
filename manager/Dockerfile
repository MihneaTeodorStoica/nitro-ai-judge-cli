FROM docker:27-cli AS docker-cli

FROM python:3.12-slim

LABEL org.opencontainers.image.description="Nitro AI Judge Play manager: manages persistent local competition workspaces and Jupyter environments."

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose

WORKDIR /opt/naij
COPY pyproject.toml setup.py README.md LICENSE NOTICE ./
COPY LICENSES ./LICENSES
COPY src ./src
RUN python -m pip install . \
    && docker compose version \
    && mkdir -p /var/lib/naij/projects \
    && chmod 0700 /var/lib/naij /var/lib/naij/projects

EXPOSE 51123
VOLUME ["/var/lib/naij"]
ENTRYPOINT ["python", "-m", "nitro_ai_judge_cli.manager"]
