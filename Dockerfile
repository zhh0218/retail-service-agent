FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 RETAIL_DB=/app/var/retail.sqlite3
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 retail \
    && useradd --uid 10001 --gid 10001 --no-create-home retail \
    && mkdir /app/var && chown retail:retail /app/var
COPY retail/ ./retail/
COPY fixtures/ ./fixtures/
USER 10001:10001
EXPOSE 8011
HEALTHCHECK --interval=15s --timeout=4s --start-period=8s --retries=3 \
  CMD ["python","-c","from urllib.request import urlopen; urlopen('http://127.0.0.1:8011/health', timeout=3).read()"]
CMD ["python","-m","uvicorn","retail.api:app","--host","0.0.0.0","--port","8011","--no-access-log"]
