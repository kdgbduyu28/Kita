.PHONY: db-up migrate test lint dev-api dev-web seed

db-up:
	docker compose up -d db

migrate:
	cd backend && uv run alembic upgrade head

test:
	cd backend && uv run pytest
	cd frontend && npm test

lint:
	cd backend && uv run ruff check . && uv run mypy kita
	cd frontend && npx tsc -b

dev-api:
	cd backend && uv run uvicorn kita.api.app:app --reload --port 8000

dev-web:
	cd frontend && npm run dev

seed:
	cd backend && uv run python -m kita.demo.reset

eval:
	cd backend && PYTHONPATH=.. uv run python -m evals.$(FEATURE).run --route $(or $(ROUTE),rules)

eval-matrix:
	cd backend && for r in rules $(ROUTES); do PYTHONPATH=.. uv run python -m evals.mapper.run --route $$r; done
