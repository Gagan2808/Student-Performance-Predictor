.PHONY: install train test lint start stop doctor android windows all

install:
	pip install -r requirements-dev.txt

train:
	python train.py

test:
	pytest

lint:
	ruff check . && ruff format --check .

start:
	python -m student_platform.launcher start

stop:
	python -m student_platform.launcher stop

doctor:
	python -m student_platform.doctor --fix

android:
	cd apps/android && ./gradlew assembleRelease

windows:
	cd apps/desktop && npm ci && npm run dist:win

all: lint train test
