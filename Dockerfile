# CA Mitra in one image: Django serves the API and the built React page. On Render: render.yaml. Anywhere else:
#   docker build -t ca-mitra .
#   docker run -p 10000:10000 -e DATABASE_URL=postgresql://... -e DJANGO_SECRET_KEY=... -e CAMITRA_CREDENTIAL_KEY=... \
#              -e CAMITRA_ADMIN_PASSWORD=... -e DJANGO_ALLOWED_HOSTS=your.address ca-mitra        (https has to end in front of it)

# 1. the page
FROM node:24-slim AS page
WORKDIR /page
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2. the server
FROM python:3.14-slim-trixie AS server
ENV PYTHONUNBUFFERED=1 LANG=C.UTF-8 CAMITRA_PUBLIC=1 CAMITRA_PAGE=/app/page
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore -r requirements.txt
COPY backend/ ./
COPY --from=page /page/dist /app/page
# VERSION is the fingerprint of the code: start.py uses it to see whether the database is up to date
RUN find apps config -type f -not -path '*/__pycache__/*' | sort | xargs cat | sha256sum | cut -c1-16 > VERSION \
 && DJANGO_SECRET_KEY=not-used-here python manage.py collectstatic --noinput --verbosity 0 \
 && python -m whitenoise.compress --quiet /app/page \
 && python -m compileall -q .

# 3. the tables and rules, made here once: a small server would need ten minutes for them at its first start
FROM server AS first
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends postgresql > /dev/null
RUN su postgres -c "/usr/lib/postgresql/17/bin/initdb -D /tmp/db -E UTF8 --locale=C.UTF-8 -A trust > /dev/null \
      && /usr/lib/postgresql/17/bin/pg_ctl -D /tmp/db -o '-c fsync=off -c unix_socket_directories=/tmp' -l /tmp/db.log -w start \
      && createdb -h 127.0.0.1 camitra" \
 && export DATABASE_URL=postgresql://postgres@127.0.0.1/camitra DJANGO_SECRET_KEY=not-used-here \
 && python manage.py migrate --noinput --verbosity 0 && python manage.py seed \
 && pg_dump --no-owner --no-privileges --no-comments --inserts --rows-per-insert=500 -f /first.sql "$DATABASE_URL" \
 && sed -i -E '/^\\(un)?restrict /d; /^SET transaction_timeout/d' /first.sql && gzip -9 /first.sql

# 4. what runs
FROM server
COPY --from=first /first.sql.gz ./
RUN useradd --system camitra
USER camitra
EXPOSE 10000
CMD ["python", "start.py"]
