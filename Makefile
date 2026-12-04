install:
	uv sync
lint:
	ruff check .
format:
	ruff check . --fix
test:
	uv run pytest -q
# Fails loudly without bun: a silent skip hid the plugin's tests.
test-plugin:
	@command -v bun >/dev/null || { echo "bun is not on the PATH (try PATH=\$$HOME/.bun/bin:\$$PATH make test-plugin)"; exit 1; }
	bun test ./gate/opencode ./opencode
