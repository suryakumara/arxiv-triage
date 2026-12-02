# Works on Hugging Face Spaces (Docker), Render (Docker), Railway, Fly.io or any Docker host.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=7860 \
    BROWSER_DOWNLOADS=1 \
    DOWNLOAD_DIR=/tmp/downloads

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
# Hugging Face runs containers as a non-root user.
RUN useradd -m appuser && chown -R appuser /app
USER appuser

EXPOSE 7860
CMD ["python", "app.py"]
