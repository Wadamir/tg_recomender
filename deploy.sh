#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if [ ! -f .env ]; then
  umask 077
  cp .env.example .env
  code="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  sed -i "s/^PILOT_INVITE_CODE=.*/PILOT_INVITE_CODE=$code/" .env
  chmod 600 .env
  echo "Создан .env. Код приглашения сгенерирован. Заполни TELEGRAM_BOT_TOKEN и GROQ_API_KEY; затем снова ./deploy.sh."
  exit 0
fi
chmod 600 .env
docker compose config --quiet
docker compose build
docker compose run --rm --no-deps recommends python -m unittest discover -s tests -v
docker compose run --rm --no-deps recommends python -m ayla --check-config
docker compose up -d
docker compose ps
