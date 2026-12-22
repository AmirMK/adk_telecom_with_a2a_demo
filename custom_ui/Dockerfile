FROM python:3.12-slim

WORKDIR /app

# Install lightweight auth dependencies for Google Cloud Run ADC token retrieval
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy only the self-contained custom_ui files
COPY . .

ENV PORT=8080
EXPOSE 8080

CMD ["python3", "server.py"]
