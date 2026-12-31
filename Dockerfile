FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY scanner scanner
COPY migrations migrations
CMD ["python","-m","uvicorn","scanner.api:app","--host","0.0.0.0"]
