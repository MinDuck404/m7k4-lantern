FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt requirements-ai.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt -r requirements-ai.txt

COPY . .

CMD ["python", "main.py"]