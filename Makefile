# Makefile for GPU Pricing Tracker Testing

.PHONY: help test test-unit test-integration test-e2e test-property test-critical \
        test-fast test-all coverage coverage-html record-api refresh-data clean \
        install-test-deps lint check-types

# Default target
help:
	@echo "GPU Pricing Tracker - Test Suite Commands"
	@echo "=========================================="
	@echo ""
	@echo "Testing Commands:"
	@echo "  make test           - Run all tests with coverage"
	@echo "  make test-unit      - Run unit tests only"
	@echo "  make test-integration - Run integration tests with VCR"
	@echo "  make test-e2e       - Run end-to-end tests"
	@echo "  make test-property  - Run property-based tests"
	@echo "  make test-critical  - Run critical edge case tests"
	@echo "  make test-fast      - Run fast tests only (skip slow)"
	@echo "  make test-all       - Run ALL tests (including slow)"
	@echo ""
	@echo "Coverage Commands:"
	@echo "  make coverage       - Generate coverage report"
	@echo "  make coverage-html  - Generate HTML coverage report"
	@echo ""
	@echo "Data Management:"
	@echo "  make record-api     - Record API responses with VCR"
	@echo "  make refresh-data   - Refresh all test data"
	@echo ""
	@echo "Setup Commands:"
	@echo "  make install-test-deps - Install testing dependencies"
	@echo ""
	@echo "Code Quality:"
	@echo "  make lint           - Run linting checks"
	@echo "  make check-types    - Run type checking"
	@echo ""
	@echo "Maintenance:"
	@echo "  make clean          - Clean test artifacts"

# Install test dependencies
install-test-deps:
	@echo "Installing test dependencies..."
	pip install -r requirements-test.txt

# Run all tests with coverage
test:
	@echo "Running all tests with coverage..."
	pytest tests/ -v --cov=core --cov=services --cov=scripts \
		--cov-report=term-missing:skip-covered \
		--cov-fail-under=60

# Run unit tests only
test-unit:
	@echo "Running unit tests..."
	pytest tests/ -v -m unit

# Run integration tests
test-integration:
	@echo "Running integration tests with VCR..."
	pytest tests/ -v -m integration

# Run end-to-end tests
test-e2e:
	@echo "Running end-to-end tests..."
	pytest tests/ -v -m e2e

# Run property-based tests
test-property:
	@echo "Running property-based tests..."
	pytest tests/ -v -m property --hypothesis-show-statistics

# Run critical edge case tests
test-critical:
	@echo "Running critical edge case tests..."
	pytest tests/ -v -m critical

# Run fast tests (exclude slow)
test-fast:
	@echo "Running fast tests only..."
	pytest tests/ -v -m "not slow"

# Run ALL tests including slow ones
test-all:
	@echo "Running ALL tests (including slow)..."
	pytest tests/ -v --tb=short

# Generate coverage report
coverage:
	@echo "Generating coverage report..."
	pytest tests/ --cov=core --cov=services --cov=scripts \
		--cov-report=term-missing \
		--cov-report=xml \
		--cov-report=json

# Generate HTML coverage report
coverage-html:
	@echo "Generating HTML coverage report..."
	pytest tests/ --cov=core --cov=services --cov=scripts \
		--cov-report=html:htmlcov
	@echo "HTML report generated in htmlcov/index.html"

# Record API responses with VCR
record-api:
	@echo "Recording API responses for critical collectors..."
	python scripts/record_api_responses.py --collectors genesis vultr crusoe oci aws

# Record ALL API responses
record-api-all:
	@echo "Recording API responses for ALL collectors..."
	python scripts/record_api_responses.py --all

# Refresh test data
refresh-data:
	@echo "Refreshing test data..."
	python scripts/refresh_test_data.py

# Check test data freshness
check-data:
	@echo "Checking test data freshness..."
	python scripts/refresh_test_data.py --check

# Run linting
lint:
	@echo "Running linting checks..."
	@command -v ruff >/dev/null 2>&1 && ruff check . || echo "ruff not installed, skipping"
	@command -v flake8 >/dev/null 2>&1 && flake8 core/ services/ scripts/ || echo "flake8 not installed, skipping"

# Run type checking
check-types:
	@echo "Running type checking..."
	@command -v mypy >/dev/null 2>&1 && mypy core/ services/ scripts/ || echo "mypy not installed, skipping"

# Clean test artifacts
clean:
	@echo "Cleaning test artifacts..."
	rm -rf htmlcov/
	rm -f .coverage
	rm -f coverage.xml
	rm -f coverage.json
	rm -rf .pytest_cache/
	rm -rf __pycache__/
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	find . -type f -name ".DS_Store" -delete

# Run specific test file
test-file:
	@echo "Usage: make test-file FILE=tests/test_pricing_calculations.py"
	@test -n "$(FILE)" || (echo "Error: FILE not specified" && exit 1)
	pytest $(FILE) -v

# Run tests for specific module
test-module:
	@echo "Usage: make test-module MODULE=pricing"
	@test -n "$(MODULE)" || (echo "Error: MODULE not specified" && exit 1)
	pytest tests/ -v -k $(MODULE)

# Watch mode - rerun tests on file changes (requires pytest-watch)
watch:
	@command -v ptw >/dev/null 2>&1 || (echo "Installing pytest-watch..." && pip install pytest-watch)
	ptw tests/ -- -v -m "not slow"

# Generate test report
report:
	@echo "Generating comprehensive test report..."
	@echo "Test Report - GPU Pricing Tracker" > test_report.txt
	@echo "=================================" >> test_report.txt
	@echo "" >> test_report.txt
	@echo "Generated: $$(date)" >> test_report.txt
	@echo "" >> test_report.txt
	pytest tests/ --tb=no --co -q >> test_report.txt 2>&1
	@echo "" >> test_report.txt
	@echo "Coverage Summary:" >> test_report.txt
	@echo "----------------" >> test_report.txt
	pytest tests/ --cov=core --cov=services --cov=scripts --cov-report=term --tb=no -q >> test_report.txt 2>&1
	@echo "Report saved to test_report.txt"

# Validate critical edge cases
validate-edge-cases:
	@echo "Validating critical edge cases..."
	@echo "1. Genesis B200 at \$$0.35/GPU..."
	pytest tests/ -v -k "genesis_b200" --tb=short
	@echo ""
	@echo "2. Vultr per-GPU pricing..."
	pytest tests/ -v -k "vultr_per_gpu" --tb=short
	@echo ""
	@echo "3. Zero GPU handling..."
	pytest tests/ -v -k "zero_gpu" --tb=short

# CI/CD test suite (for automation)
ci-test:
	@echo "Running CI/CD test suite..."
	pytest tests/ \
		-v \
		--tb=short \
		--junitxml=junit.xml \
		--cov=core --cov=services --cov=scripts \
		--cov-report=xml \
		--cov-report=term \
		--cov-fail-under=60 \
		-m "not slow"