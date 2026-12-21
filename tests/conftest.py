import pytest


@pytest.fixture(autouse=True)
def no_real_llm(settings):
    """Tests never reach a real provider, whatever .env contains."""
    settings.LLM_API_KEY = ""
    settings.LLM_DAILY_LIMIT = 100
    settings.TELEGRAM_BOT_TOKEN = ""
    settings.AUTO_SEND = False
