FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        git curl docker.io \
    && rm -rf /var/lib/apt/lists/*

# openhands-ai ships the `openhands` CLI entrypoint
RUN pip install --no-cache-dir openhands-ai

RUN mkdir -p /.openhands

ENTRYPOINT []
CMD ["openhands", "--help"]
