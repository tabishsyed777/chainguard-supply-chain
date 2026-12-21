PY := .venv/bin/python
export PYTHONPATH := src

.PHONY: setup data graph demo demo-live serve eval test frontend frontend-install adapter clean

setup:
	uv venv --python 3.12 .venv 2>/dev/null || true
	uv pip install -e ".[dev,solver]"

data:
	$(PY) -m chainguard.cli data --seed 7

graph:
	$(PY) -m chainguard.cli graph --seed 7

demo:
	$(PY) -m chainguard.cli demo --seed 7

demo-live:
	$(PY) -m chainguard.cli demo --seed 7 --live

serve:
	$(PY) -m uvicorn chainguard.api.app:app --reload --port 8000

eval:
	$(PY) -m chainguard.cli eval --seeds 3

test:
	$(PY) -m pytest

frontend-install:
	cd frontend && npm install

frontend: frontend-install
	cd frontend && npm run build

adapter:
	$(PY) -m chainguard.cli adapter run

clean:
	rm -rf data/generated data/cache data/eval .pytest_cache
