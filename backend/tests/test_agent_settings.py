"""验证 Agent 配置的读取优先级、校验和缓存，不调用模型服务。"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from backend.Setting import AgentSettings, get_agent_settings


class AgentSettingsTests(unittest.TestCase):
    def setUp(self):
        # 使用测试凭据并隔离宿主机配置，避免读取或输出真实密钥。
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        get_agent_settings.cache_clear()
        self.addCleanup(self.environment.stop)
        self.addCleanup(get_agent_settings.cache_clear)

    def test_reads_dotenv_and_ignores_unrelated_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text(
                "AGENT_NAME=测试助手\n"
                "DEEPSEEK_API_KEY=test-file-key\n"
                "DEEPSEEK_BASE_URL=https://example.com/v1\n"
                "DEEPSEEK_MODEL=test-model\n"
                "PG_HOST=localhost\n",
                encoding="utf-8",
            )
            settings = AgentSettings(_env_file=env_file)

        self.assertEqual(settings.agent_name, "测试助手")
        self.assertEqual(settings.deepseek_api_key.get_secret_value(), "test-file-key")
        self.assertEqual(str(settings.deepseek_base_url), "https://example.com/v1")
        self.assertEqual(settings.deepseek_model, "test-model")

    def test_environment_overrides_dotenv(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("DEEPSEEK_API_KEY=test-file-key\n", encoding="utf-8")
            os.environ["DEEPSEEK_API_KEY"] = "test-env-key"
            settings = AgentSettings(_env_file=env_file)

        self.assertEqual(settings.deepseek_api_key.get_secret_value(), "test-env-key")

    def test_default_dotenv_path_is_independent_of_working_directory(self):
        expected = Path(__file__).resolve().parents[1] / ".env"
        configured_path = AgentSettings.model_config["env_file"]
        self.assertTrue(configured_path.is_absolute())
        self.assertEqual(configured_path, expected)

    def test_missing_or_empty_api_key_is_rejected(self):
        with self.assertRaises(ValidationError):
            AgentSettings(_env_file=None)
        os.environ["DEEPSEEK_API_KEY"] = ""
        with self.assertRaises(ValidationError):
            AgentSettings(_env_file=None)

    def test_invalid_base_url_is_rejected(self):
        with self.assertRaises(ValidationError):
            AgentSettings(
                _env_file=None,
                deepseek_api_key="test-key",
                deepseek_base_url="invalid-url",
            )

    def test_secret_is_hidden_in_representation(self):
        settings = AgentSettings(_env_file=None, deepseek_api_key="test-secret-key")
        self.assertNotIn("test-secret-key", repr(settings))
        self.assertNotIn("test-secret-key", settings.model_dump_json())

    def test_cached_settings_can_be_reloaded(self):
        # 禁用本地 .env，保证此测试只依赖测试环境变量。
        with patch.dict(AgentSettings.model_config, {"env_file": None}):
            os.environ["DEEPSEEK_API_KEY"] = "test-first-key"
            first = get_agent_settings()
            os.environ["DEEPSEEK_API_KEY"] = "test-second-key"
            self.assertIs(first, get_agent_settings())
            get_agent_settings.cache_clear()
            second = get_agent_settings()

        self.assertIsNot(first, second)
        self.assertEqual(second.deepseek_api_key.get_secret_value(), "test-second-key")


if __name__ == "__main__":
    unittest.main()
