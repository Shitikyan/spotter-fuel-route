FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    DJANGO_DEBUG=0 \
    SQLITE_PATH=/app/db/db.sqlite3 \
    WEB_CONCURRENCY=1 \
    LOG_FORMAT=json

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# The station table is static data: build the database into the image (~2 s).
RUN mkdir -p /app/db \
 && DJANGO_SECRET_KEY=build python manage.py collectstatic --noinput -v0 \
 && DJANGO_SECRET_KEY=build python manage.py migrate -v0 \
 && DJANGO_SECRET_KEY=build python manage.py load_stations \
 && python -m compileall -q /app /usr/local/lib/python3.13 \
 && useradd --system --no-create-home app && chown -R app /app/db
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"
# Workers = WEB_CONCURRENCY (gunicorn reads it). Use 1 with the in-process cache; with
# REDIS_URL the route/plan cache is shared, so more workers add CPU parallelism. Threads
# give concurrency while requests wait on the routing API. --preload loads Django,
# numpy/scipy, the gazetteer and the stations once, before forking, so workers share
# that memory and the first request is as fast as the rest. Requests are logged as JSON
# by config.middleware.RequestLogMiddleware, so gunicorn's text access log is off.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--preload", \
     "--threads", "8", "--timeout", "60"]
