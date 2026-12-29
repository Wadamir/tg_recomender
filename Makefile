.DEFAULT_GOAL := help
.PHONY: help init build test test-local check start status logs stop update

help:
	@printf '%s\n' 'init – create .env if missing' 'build – build Docker image' 'test – offline tests in container' 'test-local – offline tests in host Python' 'check – config, DB and provider preflight' 'start – validate, test, preflight then start' 'status – service state' 'logs – last 50 service log lines' 'stop – stop service (preserve data)' 'update – fast-forward pull only (does not start)'

init:
	@if [ -e .env ]; then echo '.env already exists (unchanged)'; else ./deploy.sh; fi

build:
	docker compose config --quiet
	docker compose build

test:
	docker compose run --rm -T --no-deps recommends python -m unittest discover -s tests -v

test-local:
	PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v

check:
	docker compose run --rm -T --no-deps recommends python -m ayla --preflight

start:
	./deploy.sh

status:
	docker compose ps

logs:
	docker compose logs --tail=50 recommends

stop:
	docker compose stop recommends

update:
	git pull --ff-only
