PYTHON ?= python
WORKERS ?= $(shell $(PYTHON) -c "import os; print(min(8, os.cpu_count() or 1))")
PYTEST = $(PYTHON) -m tests --workers $(WORKERS) -- tests -q

.PHONY: stage-reuse check check-fast check-integration check-release check-live check-lean

check: check-fast

stage-reuse:
	$(PYTHON) tools/verify_lean.py --build-stage-reuse

check-fast: stage-reuse
	ruff check setup.py src/viper tests
	ruff format --check setup.py src/viper tests
	pyrefly check --python-interpreter-path "$$($(PYTHON) -c 'import sys; print(sys.executable)')"
	$(PYTEST) -m "unit or contract"

.PHONY: native-test-kernels
native-test-kernels:
	$(PYTHON) -m viper._portable_radix
	$(PYTHON) -m viper._portable_energy

check-integration: stage-reuse native-test-kernels
	$(PYTEST) -m "integration and not live_cuda"

check-release: stage-reuse native-test-kernels
	$(PYTEST) -m "not live_cuda"

check-live:
	VIPER_LIVE_CUDA=1 $(PYTHON) -m pytest tests -q -m live_cuda

check-lean:
	PYTHONPATH=src $(PYTHON) tools/verify_lean.py $(MODULES)
