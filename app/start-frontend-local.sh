#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "Starting Langflow frontend locally..."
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

# Install dependencies if node_modules doesn't exist
if [ ! -d "node_modules" ]; then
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
if lsof -ti:4000 > /dev/null 2>&1; then
    echo "Killing existing process on port 4000..."
    kill -9 $(lsof -ti:4000) || true
    sleep 1
fi

if lsof -ti:3000 > /dev/null 2>&1; then
    echo "Killing existing process on port 3000..."
    kill -9 $(lsof -ti:3000) || true
    sleep 1
fi

echo "✅ Frontend starting on http://localhost:4000"
echo "Backend API: $VITE_API_URL"
echo "Press Ctrl+C to stop"
echo ""

# Start frontend using npm start (matching Makefile frontend target)
npm start

