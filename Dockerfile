FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 FASTEMBED_CACHE_PATH=/opt/models

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[semantic,writer]" \
 && python -c "from docwise.semantic import LocalEmbedder; LocalEmbedder('/opt/models').question('ready')" \
 && useradd --uid 10001 docwise \
 && mkdir /data && chown docwise /data

# The embedding model is in the image, so a running container downloads nothing.
ENV DOCWISE_DATA=/data DOCWISE_SEMANTIC=on HF_HUB_OFFLINE=1
USER docwise
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["docwise", "serve", "--host", "0.0.0.0"]
