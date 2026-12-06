ENV_FILE = $(if $(wildcard .env),--env-file .env)
WEB = $(wildcard app/package.json)
SKIP_WEB = @echo "app/package.json not present yet: skipping"

package_mypy = uv run mypy $(1)/ripple_$(1) $(wildcard $(1)/tests)
COVERAGE_FLOOR = 80
covered_tests = uv run pytest $(1)/tests --cov=$(2) --cov-fail-under=$(COVERAGE_FLOOR)

.PHONY: setup lint lint-python lint-imports lint-web typecheck test test-python test-web test-coverage test-python-coverage test-web-coverage check bench golden-check search-bakeoff golden-update data killtest killtest-pilot killtest-gauge forward-detect run

setup:
	uv sync --frozen
	$(if $(WEB),npm ci --prefix app,$(SKIP_WEB) npm ci)

lint: lint-python lint-web

lint-python: lint-imports
	uv run ruff format --check .
	uv run ruff check .
	uv run python tools/check_no_comments.py
	uv run ruff check --select C90,PLR0915 --exit-zero .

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
	uv run pytest tools/tests
	uv run pytest contracts/tests
	uv run pytest data/tests
	uv run pytest engine/tests
	uv run pytest research/tests
	uv run pytest app/tests
	uv run pytest testing/tests

test-web:
	$(if $(WEB),npm test --prefix app,$(SKIP_WEB) web tests)

test-coverage: test-python-coverage test-web-coverage

test-python-coverage:
	$(call covered_tests,tools,check_no_comments)
	$(call covered_tests,contracts,ripple_contracts)
	$(call covered_tests,data,ripple_data)
	$(call covered_tests,engine,ripple_engine)
	$(call covered_tests,research,ripple_research)
	$(call covered_tests,app,ripple_app)
	uv run pytest testing/tests

test-web-coverage:
	$(if $(WEB),npm run test:coverage --prefix app,$(SKIP_WEB) web tests)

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

search-bakeoff:
	uv run $(ENV_FILE) ripple search-bakeoff

killtest:
	uv run $(ENV_FILE) ripple-data killtest

killtest-pilot:
	uv run $(ENV_FILE) ripple-data killtest-pilot

killtest-gauge:
	uv run $(ENV_FILE) ripple-data killtest-gauge

forward-detect:
	uv run $(ENV_FILE) ripple-data forward-detect

run:
	@if [ ! -f var/ripple.db ]; then $(MAKE) data; fi
	uv run $(ENV_FILE) ripple serve
