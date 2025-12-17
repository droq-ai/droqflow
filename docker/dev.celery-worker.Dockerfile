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
    # Sync dependencies exactly like the backend does
    # Sync from root first to ensure workspace dependencies are installed
    # This creates /app/.venv with all workspace dependencies
    cd /app && \
    uv sync --extra postgresql && \
    # Then sync backend/base to ensure backend-specific dependencies are also installed in the same venv
    cd src/backend/base && \
    uv sync --extra postgresql && \
    # Install additional packages needed for Celery worker into the root venv (/app/.venv)
    # IMPORTANT: Install droqflow AFTER backend/base sync to ensure it's in the correct venv
    cd /app && \
    if [ -n "$GITHUB_TOKEN" ]; then \
        uv pip install "git+https://${GITHUB_TOKEN}@github.com/droq-ai/droqflow-sdk-py.git@develop"; \
    else \
        uv pip install "git+https://github.com/droq-ai/droqflow-sdk-py.git@develop"; \
    fi && \
    # Some custom components (e.g. HTML parsers) rely on beautifulsoup4 (`bs4`)
    # Ensure it is available in the worker environment
    uv pip install "beautifulsoup4==4.12.3" && \
    # openai is a dependency of droqflow but may not be installed via workspace sync
    # Explicitly install it to ensure it's available for voice_mode and other components
    uv pip install "openai>=1.0.0" && \
    uv pip install "celery>=5.4.0,<6.0.0" "asgiref>=3.7.0,<4.0.0" "redis>=5.0.0,<6.0.0" "kombu>=5.4.0,<6.0.0" && \
    # Verify venv was created and packages are installed
    # Use uv pip to check (more reliable than python -m pip in uv-managed venvs)
    if [ -d '/app/.venv' ]; then \
        echo "✅ Virtual environment found at /app/.venv"; \
        uv pip show celery >/dev/null 2>&1 && echo "✅ Celery installed in venv" || echo "❌ Celery NOT found in venv"; \
        uv pip show droqflow >/dev/null 2>&1 && echo "✅ droqflow installed in venv" || echo "❌ droqflow NOT found in venv"; \
        uv pip show openai >/dev/null 2>&1 && echo "✅ openai installed in venv" || echo "⚠️  openai not found (may be a droqflow dependency)"; \
    else \
        echo "❌ ERROR: /app/.venv not found after uv sync"; \
        exit 1; \
    fi

# Install local lfx package in editable mode
RUN if [ -d "./src/lfx" ]; then \
        uv pip install -e ./src/lfx; \
    fi

# Set up environment variables
ENV LANGFLOW_DATABASE_URL=postgresql://langflow:langflow@postgres:5432/langflow
ENV LANGFLOW_SKIP_AUTH_AUTO_LOGIN=true
ENV LANGFLOW_CONFIG_DIR=/app/langflow-data
ENV LANGFLOW_LOG_LEVEL=info
ENV LANGFLOW_PRETTY_LOGS=true
ENV LANGFLOW_EXECUTOR_NODE_URL=http://lfx-runtime-executor:8000
ENV LFX_DEV=1
ENV DROQ_REGISTRY_URL=http://registry:8002
ENV PYTHONPATH=/app/src/backend/base:/app/src:${PYTHONPATH}

# Make startup scripts executable
RUN chmod +x /app/start-backend-local.sh /app/start-celery-worker.sh 2>/dev/null || true

# Verify celery is installed (non-blocking - just for logging)
RUN cd src/backend/base && \
    if [ -d '.venv' ]; then \
        .venv/bin/python -m pip show celery >/dev/null 2>&1 && echo "✅ Celery installed in venv" || echo "⚠️  Celery not found in venv"; \
    else \
        python -m pip show celery >/dev/null 2>&1 && echo "✅ Celery installed in system Python" || echo "⚠️  Celery not found"; \
    fi || true

# Default command: start celery worker
CMD ["/bin/bash", "/app/start-celery-worker.sh"]
