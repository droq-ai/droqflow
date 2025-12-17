FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV TZ=UTC
WORKDIR /app

# Install system dependencies
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y \
    build-essential \
    curl \
    git \
    postgresql-client \
    make \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Build argument for GitHub token (for private repos)
ARG GITHUB_TOKEN
ENV GITHUB_TOKEN=${GITHUB_TOKEN}

# Copy project files
COPY . /app

# Install dependencies using uv (matching what start-backend-local.sh does)
# Configure Git to rewrite SSH URLs to HTTPS with token
# Note: Using --no-frozen in dev to allow new dependencies (like celery) to be installed
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ -n "$GITHUB_TOKEN" ]; then \
        git config --global url."https://${GITHUB_TOKEN}@github.com/".insteadOf "ssh://git@github.com/"; \
        git config --global url."https://${GITHUB_TOKEN}@github.com/".insteadOf "https://github.com/"; \
    fi && \
    cd src/backend/base && \
    uv sync --extra postgresql && \
    uv pip install "celery>=5.4.0,<6.0.0" "asgiref>=3.7.0,<4.0.0" "nats-py>=2.10.0,<3.0.0"

# Install local lfx package in editable mode
RUN if [ -d "./src/lfx" ]; then \
        uv pip install -e ./src/lfx; \
    fi

# Set up environment variables
ENV LANGFLOW_DATABASE_URL=postgresql://langflow:langflow@postgres:5432/langflow
ENV LANGFLOW_SKIP_AUTH_AUTO_LOGIN=true
ENV LANGFLOW_CONFIG_DIR=/app/langflow-data
ENV LANGFLOW_LOG_LEVEL=debug
ENV LANGFLOW_PRETTY_LOGS=true
ENV LANGFLOW_EXECUTOR_NODE_URL=http://lfx-runtime-executor:8000
ENV LFX_DEV=1
ENV DROQ_REGISTRY_URL=http://registry:8002
ENV PYTHONPATH=/app/src:${PYTHONPATH}

# Make startup script executable
RUN chmod +x /app/start-backend-local.sh

# Expose port
EXPOSE 7860

# Run the startup script (it will skip PostgreSQL check in Docker)
CMD ["/bin/bash", "/app/start-backend-local.sh"]

