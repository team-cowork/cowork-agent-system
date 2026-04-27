IMAGE_BOT    = discord-coding-agent-bot:latest
IMAGE_RUNNER = discord-coding-agent-runner:latest

.PHONY: build up down logs rebuild setup

setup:
	@cp -n .env.example .env || true
	@echo "✅  .env 파일을 복사했습니다. 시크릿을 채워주세요."
	@mkdir -p codebases logs

build:
	docker compose build

up: build
	docker compose up -d bot
	@echo "✅  봇이 시작되었습니다. 'make logs'로 로그를 확인하세요."

down:
	docker compose down

logs:
	docker compose logs -f bot

rebuild: down build up
