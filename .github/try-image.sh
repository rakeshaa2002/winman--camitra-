#!/usr/bin/env bash
# Starts the image like Render's free plan (a tenth of a processor, 512 MB, a database user without special rights) and uses it.
set -uo pipefail
HOST=ca-mitra-try.onrender.com; AT=http://127.0.0.1:10000; PW=only-for-this-test-1234; notes=(); bad=0
ask() { curl -s -m 60 -H "Host: $HOST" -H "X-Forwarded-Proto: https" "$@"; }
code() { ask -o /dev/null -w "%{http_code}" "$@"; }
is() { if [ "$2" = "$3" ]; then echo "ok    $1"; else echo "WRONG $1: $2, expected $3"; echo "::error::$1: ${2:0:200}, expected $3"; bad=1; fi; }
up() { local t=$SECONDS; until [ "$(code $AT/healthz)" = 200 ]; do
         [ "$(docker inspect -f '{{.State.Running}}' site)" = true ] && [ $((SECONDS - t)) -lt 800 ] || { docker logs site 2>&1 | tail -40; docker logs site 2>&1 | tail -4 | cut -c1-300 | sed 's/^/::error::/'; exit 1; }
         sleep 1; done; took=$((SECONDS - t)); }

docker network create net > /dev/null
docker run -d --name db --network net -e POSTGRES_PASSWORD=x postgres:17 > /dev/null
until docker exec db psql -h 127.0.0.1 -U postgres -qc "select 1" > /dev/null 2>&1; do sleep 1; done
docker exec db psql -U postgres -qc "CREATE ROLE camitra LOGIN PASSWORD 'x'" -c "CREATE DATABASE camitra OWNER camitra"
docker update --cpus 0.1 db > /dev/null
docker run -d --name site --network net --cpus 0.1 --memory 512m --memory-swap 512m -p 10000:10000 -e DATABASE_URL="psql 'postgresql://camitra:x@db/camitra?sslmode=prefer'" \
  -e DJANGO_SECRET_KEY=only-for-this-test -e CAMITRA_CREDENTIAL_KEY="+/$(head -c 32 /dev/urandom | base64 -w0 | cut -c3-)" \
  -e CAMITRA_ADMIN_PASSWORD=$PW -e RENDER_EXTERNAL_HOSTNAME=$HOST ca-mitra > /dev/null
up; notes+=("first start ${took}s")

is "the page" "$(ask $AT/ | grep -c 'id="root"')" 1
is "an address inside the page" "$(code $AT/gst/annual)" 200
js=$(ask $AT/ | grep -oE '/assets/[^"]+\.js' | head -1)
is "its program" "$(code $AT$js)" 200
is "the program goes out packed" "$(ask -H 'Accept-Encoding: gzip' -o /dev/null -D - $AT$js | grep -ci 'content-encoding: gzip')" 1
is "the admin's style" "$(code $AT/static/admin/css/base.css)" 200
is "the API asks for a login" "$(code $AT/api/clients)" 401
is "no demo login" "$(code -X POST -d 'username=preparer&password=camitra-demo' $AT/api/auth/login)" 400

t=$(date +%s%N); token=$(ask -X POST -d "username=admin&password=$PW" $AT/api/auth/login | jq -r .token); notes+=("login $(( ($(date +%s%N) - t) / 1000000 ))ms")
me=(-H "Authorization: Token $token")
is "logged in" "$(ask "${me[@]}" $AT/api/me | jq -r .username)" admin
client=$(ask "${me[@]}" -H 'Content-Type: application/json' -d '{"name":"Try Client","pan":"ABCPT1234M","date_of_birth":"1990-01-01"}' $AT/api/clients | jq -r .id)
t=$(date +%s%N); comp=$(ask "${me[@]}" -H 'Content-Type: application/json' -d "{\"client\":$client,\"ay\":\"2026-27\"}" $AT/api/computations | jq -r '.computation.id // .id // .header.id'); notes+=("new return $(( ($(date +%s%N) - t) / 1000000 ))ms")
t=$(date +%s%N); is "a computation" "$(code "${me[@]}" $AT/api/computations/$comp)" 200; notes+=("opening it $(( ($(date +%s%N) - t) / 1000000 ))ms")
head -c 3000000 /dev/urandom > proof.pdf
doc=$(ask "${me[@]}" -F client=$client -F ay=2026-27 -F document_type=OTHER -F file=@proof.pdf $AT/api/documents | jq -r .id)
ask "${me[@]}" -F files=@backend/apps/imports/tests_fixtures/form16_specimen.pdf $AT/api/imports > form16.json
is "a Form 16 is read" "$(jq -r '.[0].employee_pan' form16.json)" ABCPM4821K
picture=$(jq -r '.[0].page_images[0].url' form16.json)
notes+=("memory $(docker stats --no-stream --format '{{.MemUsage}}' site)")

docker rm -f site > /dev/null   # what sleeping and waking does: everything on the disk is gone
docker run -d --name site --network net --cpus 0.1 --memory 512m --memory-swap 512m -p 10000:10000 -e DATABASE_URL=postgresql://camitra:x@db/camitra \
  -e DJANGO_SECRET_KEY=only-for-this-test -e CAMITRA_ADMIN_PASSWORD=$PW -e RENDER_EXTERNAL_HOSTNAME=$HOST ca-mitra > /dev/null
up; notes+=("start after sleeping ${took}s")
is "the uploaded file is still there" "$(ask "${me[@]}" $AT/api/documents/$doc/file | sha256sum)" "$(sha256sum < proof.pdf)"
is "and so is the picture of the Form 16" "$(ask "${me[@]}" $AT$picture | head -c 4 | tail -c 3)" PNG

docker exec db psql -U postgres camitra -qc "COMMENT ON TABLE django_migrations IS 'an older version'"
docker restart site > /dev/null; up; notes+=("start with a new version ${took}s")
is "the version is noted" "$(docker exec db psql -U postgres camitra -Atc "select obj_description('django_migrations'::regclass)")" "$(docker exec site cat VERSION)"
is "the client is still there" "$(ask "${me[@]}" $AT/api/clients/$client | jq -r .name)" "Try Client"
docker logs site 2>&1 | grep -iE "error|warning|traceback" | head -5 | cut -c1-250 | sed 's/^/::warning::/'
echo "::notice::$(IFS=';'; echo "${notes[*]}")"
exit $bad
