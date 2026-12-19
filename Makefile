.PHONY: setup run test test-full test-web

setup:
	bash scripts/setup.sh

run:
	bash scripts/course_lan.sh

test:
	.venv/bin/python scripts/validate_course_local.py --fast

test-full:
	.venv/bin/python scripts/validate_course_local.py --full

test-web:
	cd web-svelte && npm test
