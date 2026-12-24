FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_DEBUG=0 \
    SQLITE_PATH=/app/db/db.sqlite3

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# The station table is static data: build the database into the image (~2 s).
RUN mkdir -p /app/db \
 && DJANGO_SECRET_KEY=build python manage.py collectstatic --noinput -v0 \
 && DJANGO_SECRET_KEY=build python manage.py migrate -v0 \
 && DJANGO_SECRET_KEY=build python manage.py load_stations \
 && useradd --system --no-create-home app && chown -R app /app/db
USER app

EXPOSE 8000
# One process keeps the in-memory caches (gazetteer, stations, routes) shared by all
# requests; threads give concurrency while requests wait on the routing API.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", \
     "--workers", "1", "--threads", "8", "--timeout", "60", "--access-logfile", "-"]
