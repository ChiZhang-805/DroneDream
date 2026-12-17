"""Empty inherited variables must not route another provider's key to OpenAI."""
import pytest

from dronedream_agent_core.model_harness.model_port import ModelConfigurationError, ProviderSettings


@pytest.mark.parametrize("provider,prefix,url", [
    ("kimi", "KIMI", "https://api.moonshot.ai/v1"),
    ("deepseek", "DEEPSEEK", "https://api.deepseek.com"),
])
@pytest.mark.parametrize("value", ["", " ", "\t"])
def test_empty_inherited_endpoint_uses_matching_provider(monkeypatch, provider, prefix, url, value):
    """功能：空变量不可串到 SDK 默认服务；输入：WSL/容器继承空值；输出：对应服务地址。"""
    monkeypatch.setenv(prefix + "_BASE_URL", value)
    assert ProviderSettings.from_env(provider).base_url == url


def test_nonempty_custom_provider_endpoint_is_preserved(monkeypatch):
    """功能：尊重已有自定义网关；输入：明确 Kimi 地址；输出：原指定地址。"""
    monkeypatch.setenv("KIMI_BASE_URL", "https://example.org/v1")
    assert ProviderSettings.from_env("kimi").base_url == "https://example.org/v1"


@pytest.mark.parametrize("provider,prefix", [
    ("openai", "OPENAI"),
    ("kimi", "KIMI"),
    ("deepseek", "DEEPSEEK"),
    ("custom-vision", "CUSTOM_VISION"),
])
@pytest.mark.parametrize("declared", ["true", "false"])
def test_connection_image_capability_overrides_provider_defaults(
    monkeypatch, provider, prefix, declared,
):
    """任务连接的能力在 Runtime 中优先于供应商或模型名称推断。"""
    monkeypatch.setenv(prefix + "_BASE_URL", "https://example.org/v1")
    monkeypatch.setenv(prefix + "_MODEL", "gpt-5.4" if provider == "openai" else "new-model")
    monkeypatch.setenv(prefix + "_SUPPORTS_IMAGE_INPUT", declared)
    assert ProviderSettings.from_env(provider).supports_image_input is (declared == "true")


@pytest.mark.parametrize("value", ["", " ", "False", "1", "yes"])
def test_invalid_image_capability_is_not_treated_as_support(monkeypatch, value):
    """不完整或非布尔的外部能力配置不能被非空字符串隐式启用。"""
    monkeypatch.setenv("OPENAI_SUPPORTS_IMAGE_INPUT", value)
    with pytest.raises(ModelConfigurationError, match="SUPPORTS_IMAGE_INPUT is invalid"):
        ProviderSettings.from_env("openai")
