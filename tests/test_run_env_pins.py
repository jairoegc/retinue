# ----------------------------------------------------------------------------
#  FILE     test_run_env_pins.py
#  PURPOSE  A repo's config cannot drop the engine's plugins.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import json

import run_env


def env_for(tmp_path, config: str) -> dict:
    path = tmp_path / "opencode.json"
    path.write_text(config)
    return run_env.opencode_env(tmp_path, path, {"HOME": str(tmp_path)})


def test_the_configs_plugins_are_repeated_in_the_env(tmp_path):
    env = env_for(tmp_path, json.dumps({"plugins": ["/gate", "/retinue"]}))

    content = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert content == {"plugins": ["-*", "opencode.*", "/gate", "/retinue"]}


def test_without_plugins_nothing_is_added(tmp_path):
    for config in ("{}", "not json", "[]"):
        assert "OPENCODE_CONFIG_CONTENT" not in env_for(tmp_path, config)
