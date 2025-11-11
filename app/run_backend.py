#!/usr/bin/env python3
import os
import sys
sys.path.insert(0, '/home/ahmed/projects/droq/droqflow/app/src/backend')
sys.path.insert(0, '/home/ahmed/projects/droq/droqflow/app/src/backend/base')

from langflow.main import setup_app

if __name__ == "__main__":
    import uvicorn

    # Configure logging
    from langflow.logging import configure
    configure(log_level="info")

    app = setup_app(backend_only=True)

    print("Starting DroqFlow backend server...")
    print("Backend-only mode enabled")
    print("API endpoints available:")

    # Show key endpoints
    api_routes = [route for route in app.routes if hasattr(route, 'path') and route.path.startswith('/api/v')]
    print(f"- {len(api_routes)} API endpoints loaded")
    print(f"- Health check: http://localhost:7860/health")
    print(f"- API version: http://localhost:7860/api/v1/version")

    # Run the server
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=7860,
        log_level="info",
        loop="asyncio",
        reload=False
    )