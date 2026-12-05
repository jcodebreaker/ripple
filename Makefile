ENV_FILE = $(if $(wildcard .env),--env-file .env)
WEB = $(wildcard app/package.json)
SKIP_WEB = @echo "app/package.json not present yet: skipping"

package_mypy = uv run mypy $(1)/ripple_$(1) $(wildcard $(1)/tests)
package_tests = @if [ -n "$$(find $(1)/tests -name 'test_*.py' 2>/dev/null)" ]; then echo "pytest $(1) (coverage floor $(2)%)"; uv run pytest $(1)/tests --cov=ripple_$(1) --cov-fail-under=$(2); else echo "pytest $(1): no tests yet"; fi

.PHONY: setup lint lint-python lint-imports lint-web typecheck test test-python test-web check bench golden-check golden-update data killtest run

setup:
	uv sync --frozen
	$(if $(WEB),npm ci --prefix app,$(SKIP_WEB) npm ci)

lint: lint-python lint-web

lint-python: lint-imports
	uv run ruff format --check .
	uv run ruff check .
	uv run python tools/check_no_comments.py

lint-imports:
	uv run lint-imports --no-cache

lint-web:
	$(if $(WEB),npm run lint --prefix app,$(SKIP_WEB) web lint)

typecheck:
	uv run mypy tools conftest.py
	$(call package_mypy,contracts)
	$(call package_mypy,data)
	$(call package_mypy,engine)
	$(call package_mypy,research)
	$(call package_mypy,app)
	$(call package_mypy,testing)

test: test-python test-web

test-python:
	uv run pytest tools/tests --cov=check_no_comments --cov-fail-under=95
	$(call package_tests,contracts,95)
	$(call package_tests,data,80)
	$(call package_tests,engine,90)
	$(call package_tests,research,85)
	$(call package_tests,app,80)
	uv run pytest testing/tests

test-web:
	$(if $(WEB),npm test --prefix app,$(SKIP_WEB) web tests)

check: lint typecheck test

bench:
	uv run pytest -m benchmark -p no:cacheprovider engine/tests app/tests

golden-check:
	uv run pytest -m golden -p no:cacheprovider engine/tests research/tests data/tests

golden-update:
	uv run ripple-dev freeze-golden-db
	uv run pytest -m golden -p no:cacheprovider engine/tests research/tests data/tests --update-goldens

data:
	uv run $(ENV_FILE) ripple-data build

killtest:
	uv run $(ENV_FILE) ripple-data killtest

run:
	@if [ ! -f var/ripple.db ]; then $(MAKE) data; fi
	uv run $(ENV_FILE) ripple serve
