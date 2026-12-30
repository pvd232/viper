PYTHON ?= python

.PHONY: stage-reuse check check-fast check-integration check-release check-live check-lean

check: check-fast

stage-reuse:
	$(PYTHON) tools/verify_lean.py --build-stage-reuse

check-fast: stage-reuse
	ruff check setup.py src/viper tests
	ruff format --check setup.py src/viper tests
	pyrefly check --python-interpreter-path "$$($(PYTHON) -c 'import sys; print(sys.executable)')"
	$(PYTHON) -m pytest tests -q -m "unit or contract"

check-integration: stage-reuse
	$(PYTHON) -m pytest tests -q -m "integration and not live_cuda"

check-release: stage-reuse
	$(PYTHON) -m pytest tests -q -m "not live_cuda"

check-live:
	VIPER_LIVE_CUDA=1 $(PYTHON) -m pytest tests -q -m live_cuda

check-lean:
	PYTHONPATH=src $(PYTHON) tools/verify_lean.py $(MODULES)
