PYTHON ?= python

.PHONY: check check-fast check-integration check-release check-live check-lean

check: check-fast

check-fast:
	ruff check setup.py src/viper tests
	ruff format --check setup.py src/viper tests
	pyrefly check --python-interpreter-path "$$($(PYTHON) -c 'import sys; print(sys.executable)')"
	$(PYTHON) -m pytest tests -q -m "unit or contract"

check-integration:
	$(PYTHON) -m pytest tests -q -m "integration and not live_cuda"

check-release:
	$(PYTHON) -m pytest tests -q -m "not live_cuda"

check-live:
	VIPER_LIVE_CUDA=1 $(PYTHON) -m pytest tests -q -m live_cuda

check-lean:
	PYTHONPATH=src $(PYTHON) tools/verify_lean.py $(MODULES)
