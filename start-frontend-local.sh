#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "Starting droqflow frontend locally..."
echo ""

# Check if npm is installed
if ! command -v npm >/dev/null 2>&1; then
    echo "Error: npm is not installed. Please install Node.js first."
    exit 1
fi

FRONTEND_DIR="src/frontend"

if [ ! -d "$FRONTEND_DIR" ]; then
    echo "Error: Frontend directory not found at $FRONTEND_DIR"
    exit 1
fi

cd "$FRONTEND_DIR"

# Install dependencies if node_modules doesn't exist or if we're in Docker
# In Docker, always reinstall to ensure correct architecture-specific binaries
if [ ! -d "node_modules" ] || [ -f "/.dockerenv" ] || [ -n "${DOCKER_CONTAINER:-}" ]; then
    echo "Installing frontend dependencies..."
    npm install
fi

# Load .env.local if it exists
if [ -f "../../.env.local" ]; then
    echo "Loading .env.local..."
    export $(cat ../../.env.local | grep -v '^#' | xargs)
fi

# Set default API URL
export VITE_API_URL="${VITE_API_URL:-http://localhost:7860}"

# Kill any existing process on port 4000 or 3000
# Skip in Docker containers (lsof may not work correctly)
if [ ! -f "/.dockerenv" ] && [ -z "${DOCKER_CONTAINER:-}" ]; then
    # Only kill processes if lsof is available and we're not in Docker
    if command -v lsof >/dev/null 2>&1; then
        # Get only numeric PIDs (filter out non-numeric output)
        PIDS_4000=$(lsof -ti:4000 2>/dev/null | grep -E '^[0-9]+$' || true)
        if [ -n "$PIDS_4000" ]; then
            echo "Killing existing process on port 4000..."
            echo "$PIDS_4000" | xargs -r kill -9 2>/dev/null || true
            sleep 1
        fi
        
        PIDS_3000=$(lsof -ti:3000 2>/dev/null | grep -E '^[0-9]+$' || true)
        if [ -n "$PIDS_3000" ]; then
            echo "Killing existing process on port 3000..."
            echo "$PIDS_3000" | xargs -r kill -9 2>/dev/null || true
            sleep 1
        fi
    fi
fi

echo "✅ Frontend starting on http://localhost:4000"
echo "Backend API: $VITE_API_URL"
echo "Press Ctrl+C to stop"
echo ""

# Start frontend using npm start (matching Makefile frontend target)
npm start

