.PHONY: install train test lint app all

install:
	pip install -r requirements-dev.txt

train:
	python train.py

test:
	pytest

lint:
	ruff check . && ruff format --check .

app:
	streamlit run app.py

all: lint train test
