FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=build_ca if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi && python -m pip install --no-cache-dir -r requirements.txt
COPY scanner scanner
COPY migrations migrations
CMD ["python","-m","uvicorn","scanner.api:app","--host","0.0.0.0"]
