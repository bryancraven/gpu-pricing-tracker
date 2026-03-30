# Contributing

## Local Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-test.txt
cp .env.example .env
```

## Checks

```bash
python -m compileall .
pytest -q tests
```

## Expectations

- Keep provider credentials and recorded fixtures scrubbed before committing.
- Add or update tests when collector logic, API behavior, or dashboard output changes.
- Document provider-specific caveats in `README.md` or `docs/` when adding new collectors.
