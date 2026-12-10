# On Windows without make, use: .\tasks.ps1 <target>
PY ?= .venv/Scripts/python
ifeq ($(OS),)
PY = .venv/bin/python
endif

.PHONY: setup data run excel memo test lint app all

setup:
	python3.11 -m venv .venv || py -3.11 -m venv .venv
	$(PY) -m pip install -r requirements.txt

# SEC facts (offline from the committed file unless --refresh) and the SYNTHETIC ledger.
data:
	$(PY) -m liquiditylens data

# Scenarios, levers, rolling forecast and variance; writes outputs/.
run:
	$(PY) -m liquiditylens run

# Excel 13WCF with live formulas, recalculated with LibreOffice (pycel if LibreOffice is missing).
excel:
	$(PY) -m liquiditylens excel

# Lender and CFO update. Uses Claude when ANTHROPIC_API_KEY is set, a template otherwise.
memo:
	$(PY) -m liquiditylens memo

test:
	$(PY) -m pytest -q

lint:
	$(PY) -m ruff check liquiditylens tests app.py

app:
	$(PY) -m streamlit run app.py

all:
	$(PY) -m liquiditylens all
