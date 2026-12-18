PYTHON ?= python
SRC = PYTHONPATH=src

.PHONY: help install test lint compile demo bench doctor check clean-sim clean

help:
	@echo "make install   - pip install -e '.[dev]'"
	@echo "make test      - run pytest"
	@echo "make lint      - compileall + optional ruff"
	@echo "make demo      - run all five mock pipelines on CPU"
	@echo "make bench     - run benchmark suite with the mock backend"
	@echo "make doctor    - environment check"
	@echo "make check     - offline config/pin validation"

install:
	$(PYTHON) -m pip install -e ".[dev]"

test:
	$(SRC) $(PYTHON) -m pytest

lint:
	$(SRC) $(PYTHON) -m compileall -q src tests scripts
	@command -v ruff >/dev/null 2>&1 && ruff check src tests scripts || echo "ruff not installed; skipped"

demo:
	$(SRC) $(PYTHON) scripts/demo.py

bench:
	$(SRC) $(PYTHON) -m forge3d.cli bench --tasks bench/tasks.yaml --backend mock --out bench/results/mock-smoke --label mock-smoke

doctor:
	$(SRC) $(PYTHON) -m forge3d.cli doctor

check:
	$(SRC) $(PYTHON) scripts/pin_backends.py --offline
	$(SRC) $(PYTHON) scripts/check_deepseek.py

clean-sim:
	rm -rf runs/mock runs/demo bench/results/mock-smoke

clean: clean-sim
	rm -rf .pytest_cache .ruff_cache build dist *.egg-info src/*.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
