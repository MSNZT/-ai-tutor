.PHONY: setup run test test-full test-web test-e2e reset-test-db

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

test-e2e:
	.venv/bin/python scripts/svelte_e2e_docker.py

reset-test-db:
	.venv/bin/python scripts/reset_test_db.py --confirm-server-stopped
