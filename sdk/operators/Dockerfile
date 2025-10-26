FROM python:3.12-slim

WORKDIR /app

# Copy requirements and install dependencies
COPY sdk/operators/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy operator logic
COPY sdk/operators/condition.py .
COPY sdk/operators/merge.py .
COPY sdk/operators/split.py .
COPY sdk/operators/runner.py .
COPY sdk/operators/metadata.json .

# Copy SDK directory (needed for imports)
COPY sdk ./sdk

# Set environment variables
ENV PYTHONPATH=/app
ENV OPERATOR_TYPE=condition

# Run the unified operator runner
CMD ["python", "runner.py"]
