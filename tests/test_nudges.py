import datetime
from types import SimpleNamespace

import pytest
from django.utils import timezone

from retention import llm, nudges, prompts
from retention.models import ActivityEvent, Lesson, LLMUsage, Nudge, Participant, RiskScore

pytestmark = pytest.mark.django_db


class FakeProvider:
    def __init__(self, text="Привет!", error=None):
        self.text, self.error, self.calls = text, error, 0

    def complete(self, system, prompt):
        self.calls += 1
        if self.error:
            raise self.error
        return self.text


def today():
    return timezone.localdate()


def make(renewal_in=20, level=None, **fields):
    person = Participant.objects.create(
        external_id=f"p{Participant.objects.count()}",
        name="Анна К.",
        tariff="profession",
        renewal_date=today() + datetime.timedelta(days=renewal_in),
        is_holdout=fields.pop("is_holdout", False),
        **fields,
    )
    if level:
        RiskScore.objects.create(participant=person, score=80, level=level)
    return person


def add_lessons(person, total, done):
    for number in range(1, total + 1):
        Lesson.objects.create(
            tariff=person.tariff, number=number, title="t", due_day=number,
            milestone="Личный сайт" if number == total else "",
        )
    for number in range(1, done + 1):
        ActivityEvent.objects.create(
            participant=person, type="lesson_completed", meta={"lesson": number}
        )


def kinds(created):
    return [nudge.kind for nudge in created]


@pytest.mark.parametrize("days, expected", [(6, []), (5, ["digest"]), (0, ["digest"])])
def test_digest_window(days, expected):
    make(renewal_in=days)
    assert kinds(nudges.generate_due()) == expected


def test_digest_once_per_cycle_and_one_message_a_day():
    person = make(renewal_in=3, level="high")
    assert kinds(nudges.generate_due()) == ["digest"]
    assert nudges.generate_due() == []
    person.nudges.update(created_at=timezone.now() - datetime.timedelta(days=1))
    assert kinds(nudges.generate_due()) == ["winback"]


def test_winback_waits_a_week_and_for_the_draft():
    person = make(level="high")
    assert kinds(nudges.generate_due()) == ["winback"]
    person.nudges.update(created_at=timezone.now() - datetime.timedelta(days=8))
    assert nudges.generate_due() == []  # the old draft is still unsent
    person.nudges.update(status="sent")
    assert kinds(nudges.generate_due()) == ["winback"]
    person.nudges.update(status="sent", created_at=timezone.now() - datetime.timedelta(days=6))
    assert nudges.generate_due() == []


@pytest.mark.parametrize("done, expected", [(1, []), (2, ["milestone"])])
def test_milestone_within_three_lessons(done, expected):
    person = make()
    add_lessons(person, total=5, done=done)
    assert kinds(nudges.generate_due()) == expected


def test_milestone_is_sent_once():
    person = make()
    add_lessons(person, total=5, done=3)
    nudges.generate_due()
    person.nudges.update(status="sent", created_at=timezone.now() - datetime.timedelta(days=2))
    assert nudges.generate_due() == []


@pytest.mark.parametrize("fields", [{"is_holdout": True}, {"status": "paused"}, {"status": "churned"}])
def test_excluded_participants_get_nothing(fields):
    make(renewal_in=3, level="high", **fields)
    assert nudges.generate_due() == []


def test_llm_text_is_used():
    make(renewal_in=3)
    (nudge,) = nudges.generate_due(writer=llm.Writer(FakeProvider("Ваш месяц был отличным.")))
    assert (nudge.text, nudge.source) == ("Ваш месяц был отличным.", "llm")
    assert LLMUsage.objects.get().requests == 1


@pytest.mark.parametrize(
    "provider",
    [FakeProvider(error=RuntimeError("down")), FakeProvider(text=""), FakeProvider(text="я" * 601)],
)
def test_bad_llm_answer_falls_back_to_template(provider):
    make(renewal_in=3)
    (nudge,) = nudges.generate_due(writer=llm.Writer(provider))
    assert nudge.source == "template"
    assert nudge.text.startswith("Анна,")


def test_daily_limit(settings):
    settings.LLM_DAILY_LIMIT = 2
    for _ in range(4):
        make(renewal_in=3)
    provider = FakeProvider()
    created = nudges.generate_due(writer=llm.Writer(provider))
    assert provider.calls == 2
    assert [n.source for n in created].count("template") == 2


def test_broken_provider_is_not_called_forever():
    for _ in range(6):
        make(renewal_in=3)
    provider = FakeProvider(error=RuntimeError("down"))
    assert len(nudges.generate_due(writer=llm.Writer(provider))) == 6
    assert provider.calls == llm.MAX_FAILURES_IN_ROW


def test_pause_offer_is_reused_and_works_for_holdout():
    person = make(is_holdout=True)
    first = nudges.pause_offer(person)
    assert nudges.pause_offer(person).pk == first.pk
    assert Nudge.objects.count() == 1


@pytest.mark.parametrize("kind", ["digest", "winback", "pause_offer", "milestone"])
def test_templates_fit_their_limits(kind):
    context = {
        "name": "Я" * 80,
        "stats": {"active_days": 30, "lessons": 30, "homework": 30},
        "milestone": "Первый клиентский тест",
        "lessons_left": 3,
    }
    assert len(prompts.fallback_text(kind, context)) <= prompts.LIMITS[kind]


@pytest.mark.parametrize(
    "model, stop_reason, has_fallbacks",
    [
        ("", "end_turn", True),
        ("", "refusal", True),
        ("", "max_tokens", True),
        ("claude-haiku-5-5", "end_turn", False),
    ],
)
def test_anthropic_provider(model, stop_reason, has_fallbacks):
    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(
            stop_reason=stop_reason,
            content=[
                SimpleNamespace(type="thinking"),
                SimpleNamespace(type="text", text="Привет"),
            ],
        )

    provider = llm.AnthropicProvider("test-key", model)
    provider.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    if stop_reason == "end_turn":
        assert provider.complete("s", "p") == "Привет"
    else:
        with pytest.raises(llm.LLMError):
            provider.complete("s", "p")
    assert seen["model"] == (model or "claude-opus-5-5")
    assert ("fallbacks" in seen) is has_fallbacks


def test_digest_template_does_not_praise_an_empty_month():
    make(renewal_in=3)
    (nudge,) = nudges.generate_due()
    assert "— 0" not in nudge.text and "пауза" in nudge.text


@pytest.mark.parametrize("finish_reason", ["STOP", "MAX_TOKENS", None])
def test_gemini_provider(finish_reason):
    from google.genai import types

    candidates = [types.Candidate(finish_reason=finish_reason)] if finish_reason else []
    seen = {}

    def generate_content(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(candidates=candidates, text="Привет")

    provider = llm.GeminiProvider("test-key", "some-model")
    provider.client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    if finish_reason == "STOP":
        assert provider.complete("s", "p") == "Привет"
    else:
        with pytest.raises(llm.LLMError):
            provider.complete("s", "p")
    types.GenerateContentConfig.model_validate(seen["config"])
    assert seen["model"] == "some-model"
