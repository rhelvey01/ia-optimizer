import json
import os
import tempfile
import unittest
from pathlib import Path

from ux_agent.utils.config import get_setting, load_settings


class SettingsTests(unittest.TestCase):
    def test_load_settings_from_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.json"
            path.write_text(json.dumps({"audit": {"rag": {"score_threshold": 0.42}}}), encoding="utf-8")

            settings = load_settings(path=str(path))

            self.assertEqual(settings["audit"]["rag"]["score_threshold"], 0.42)

    def test_get_setting_uses_env_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.json"
            path.write_text(json.dumps({"audit": {"rag": {"score_threshold": 0.42}}}), encoding="utf-8")

            os.environ["UX_AGENT_SETTINGS_FILE"] = str(path)
            os.environ["UX_AGENT_RAG_SCORE_THRESHOLD"] = "0.6"
            try:
                value = get_setting("audit.rag.score_threshold", default=0.35, env_var="UX_AGENT_RAG_SCORE_THRESHOLD")
            finally:
                os.environ.pop("UX_AGENT_SETTINGS_FILE", None)
                os.environ.pop("UX_AGENT_RAG_SCORE_THRESHOLD", None)

            self.assertEqual(value, 0.6)


if __name__ == "__main__":
    unittest.main()
