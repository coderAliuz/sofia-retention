"""LLM provider abstraction with a daily request limit (TZ §3, §6)."""
import logging

from django.conf import settings
from django.db.models import F
from django.utils import timezone

from .models import LLMUsage

logger = logging.getLogger(__name__)

DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"
# Only these accept server-side refusal fallbacks; other models reject the parameter.
FALLBACK_MODELS = ("claude-fable-", "claude-opus-5", "claude-sonnet-5-5")
MAX_TOKENS = 4000  # includes thinking tokens
TIMEOUT_SECONDS = 30
# Stop calling a broken provider instead of waiting for it hundreds of times.
MAX_FAILURES_IN_ROW = 3


class LLMError(Exception):
    pass


class AnthropicProvider:
    def __init__(self, api_key, model):
        import anthropic

        self.model = model or DEFAULT_ANTHROPIC_MODEL
        self.client = anthropic.Anthropic(api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=1)

    def complete(self, system, prompt):
        extra = {}
        if self.model.startswith(FALLBACK_MODELS):
            # A declined request is retried server-side on another model.
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low"},
            **extra,
        )
        if response.stop_reason != "end_turn":
            raise LLMError(f"unexpected stop reason: {response.stop_reason}")
        return "".join(block.text for block in response.content if block.type == "text")


class OpenAIProvider:
    def __init__(self, api_key, model):
        import openai

        if not model:
            raise LLMError("LLM_MODEL is required for the openai provider")
        self.model = model
        self.client = openai.OpenAI(api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=1)

    def complete(self, system, prompt):
        response = self.client.chat.completions.create(
            model=self.model,
            max_completion_tokens=MAX_TOKENS,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        )
        choice = response.choices[0]
        if choice.finish_reason != "stop":
            raise LLMError(f"unexpected finish reason: {choice.finish_reason}")
        return choice.message.content or ""


class GeminiProvider:
    def __init__(self, api_key, model):
        from google import genai

        if not model:
            raise LLMError("LLM_MODEL is required for the gemini provider")
        self.model = model
        # The timeout of this SDK is in milliseconds.
        self.client = genai.Client(api_key=api_key, http_options={"timeout": TIMEOUT_SECONDS * 1000})

    def complete(self, system, prompt):
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config={"system_instruction": system, "max_output_tokens": MAX_TOKENS},
        )
        candidates = response.candidates or []
        reason = candidates[0].finish_reason if candidates else None
        if reason != "STOP":
            raise LLMError(f"unexpected finish reason: {reason}")
        return response.text or ""


PROVIDERS = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "gemini": GeminiProvider,
}


def _reserve_request():
    """Count one request against today's limit; False when the limit is used up."""
    usage, _ = LLMUsage.objects.get_or_create(date=timezone.localdate())
    return bool(
        LLMUsage.objects.filter(pk=usage.pk, requests__lt=settings.LLM_DAILY_LIMIT).update(
            requests=F("requests") + 1
        )
    )


class Writer:
    """Generates texts for one run. Returns None whenever a template should be used."""

    def __init__(self, provider=None):
        self.failures = 0
        self.provider = provider or self._from_settings()

    @staticmethod
    def _from_settings():
        if not settings.LLM_API_KEY:
            return None
        try:
            return PROVIDERS[settings.LLM_PROVIDER](settings.LLM_API_KEY, settings.LLM_MODEL)
        except Exception:
            logger.exception("LLM provider is not configured")
            return None

    def write(self, system, prompt):
        if self.provider is None or self.failures >= MAX_FAILURES_IN_ROW:
            return None
        if not _reserve_request():
            return None
        try:
            text = self.provider.complete(system, prompt).strip()
        except Exception as error:  # any provider failure falls back to the template
            self.failures += 1
            logger.warning("LLM request failed: %s: %s", type(error).__name__, error)
            return None
        self.failures = 0
        return text or None
