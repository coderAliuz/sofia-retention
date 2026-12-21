"""Explainable rule-based churn risk (TZ §5). Pure functions, no database access."""
import datetime
from dataclasses import dataclass

MEDIUM_FROM = 35
HIGH_FROM = 65
MAX_SCORE = 100


@dataclass(frozen=True)
class Facts:
    today: datetime.date
    joined: datetime.date
    last_active: datetime.date | None
    recent_events: int  # today and the 6 days before
    previous_events: int  # the 7 days before that
    lessons_done: int
    lessons_due: int
    has_homework: bool  # the tariff includes homework
    last_homework: datetime.date | None
    report_opened: bool
    renewal_date: datetime.date
    subscription_month: int


@dataclass(frozen=True)
class Result:
    score: int
    level: str
    reasons: list


def plural_ru(number, one, few, many):
    if 11 <= number % 100 <= 14:
        return many
    if number % 10 == 1:
        return one
    if 2 <= number % 10 <= 4:
        return few
    return many


def days_ru(number):
    return f"{number} {plural_ru(number, 'день', 'дня', 'дней')}"


def level_for(score):
    if score >= HIGH_FROM:
        return "high"
    if score >= MEDIUM_FROM:
        return "medium"
    return "low"


def score_risk(facts):
    reasons = []

    def add(code, weight, text):
        reasons.append({"code": code, "text_ru": text, "weight": weight})

    idle = (facts.today - (facts.last_active or facts.joined)).days
    if idle > 7:
        add("inactive", 25, f"Не заходил {days_ru(idle)}")
    if idle > 14:
        add("gone", 40, "Пропал больше двух недель назад")

    # "Dropped by more than 50%"; skipped when there is nothing to compare with.
    if facts.previous_events and facts.recent_events * 2 < facts.previous_events:
        drop = round(100 * (1 - facts.recent_events / facts.previous_events))
        add("activity_drop", 20, f"Активность упала на {drop}%")

    if facts.lessons_done < facts.lessons_due:
        word = plural_ru(facts.lessons_due, "урока", "уроков", "уроков")
        add(
            "lessons_behind", 15,
            f"Отстаёт от программы: {facts.lessons_done} из {facts.lessons_due} {word}",
        )

    if facts.has_homework and (facts.today - facts.joined).days >= 14:
        if facts.last_homework is None or (facts.today - facts.last_homework).days >= 14:
            add("no_homework", 10, "Нет сданных заданий 2 недели")

    if not facts.report_opened:
        add("report_unopened", 10, "Не открывал свой отчёт")

    days_left = (facts.renewal_date - facts.today).days
    if 0 <= days_left < 7:
        add("renewal_soon", 10, f"До продления {days_ru(days_left)}")

    if facts.subscription_month == 1:
        add("first_month", 10, "Первый месяц подписки")

    score = min(sum(reason["weight"] for reason in reasons), MAX_SCORE)
    return Result(score, level_for(score), reasons)
