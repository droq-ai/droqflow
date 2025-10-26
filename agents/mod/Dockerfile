FROM python:3.12-slim

WORKDIR /app

# Copy requirements and install dependencies
COPY agents/mod/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy agent code
COPY agents/mod/agent.py .
COPY agents/mod/metadata.json .
# Copy SDK directory (needed for imports)
COPY sdk ./sdk
# Set environment variables
ENV PYTHONPATH=/app
ENV AGENT_TYPE=modulo

# Run the agent
CMD ["python", "agent.py"]
