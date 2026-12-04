FROM python:3.11-slim

WORKDIR /app

# Install core scientific/ML dependencies first so Docker caches this layer
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy project code into /app
COPY . .

CMD ["python", "main.py"]
