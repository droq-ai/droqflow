FROM node:20-alpine

WORKDIR /app

# Install system dependencies
RUN apk add --no-cache \
    bash \
    curl

# Copy entire project (needed for .env files)
COPY . /app

# Make startup script executable
RUN chmod +x /app/start-frontend-local.sh

# Set environment variables
ENV VITE_API_URL=http://localhost:7860

# Expose port (frontend runs on 4000 by default from the script)
EXPOSE 4000

# Run the startup script
CMD ["/bin/bash", "/app/start-frontend-local.sh"]

