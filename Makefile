.PHONY: test chat call

test:
	uv run --locked python -m unittest discover -s tests -v

chat:
	uv run --locked ai-tutor chat

call:
	uv run --locked ai-tutor call
