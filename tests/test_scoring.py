import dataclasses
import datetime

import pytest

from retention.scoring import Facts, days_ru, level_for, score_risk

TODAY = datetime.date(2026, 3, 31)


def ago(days):
    return TODAY - datetime.timedelta(days=days)


HEALTHY = Facts(
    today=TODAY, joined=ago(70), last_active=ago(1), recent_events=10, previous_events=10,
    lessons_done=6, lessons_due=6, has_homework=True, last_homework=ago(3),
    report_opened=True, renewal_date=ago(-20), subscription_month=3,
)


def score(**changes):
    return score_risk(dataclasses.replace(HEALTHY, **changes))


def test_healthy_participant_has_no_risk():
    assert (score().score, score().level, score().reasons) == (0, "low", [])


@pytest.mark.parametrize(
    "changes, code, weight, text",
    [
        ({"last_active": ago(9)}, "inactive", 25, "Не заходил 9 дней"),
        ({"recent_events": 4}, "activity_drop", 20, "Активность упала на 60%"),
        ({"lessons_done": 2}, "lessons_behind", 15, "Отстаёт от программы: 2 из 6 уроков"),
        ({"last_homework": ago(14)}, "no_homework", 10, "Нет сданных заданий 2 недели"),
        ({"report_opened": False}, "report_unopened", 10, "Не открывал свой отчёт"),
        ({"renewal_date": ago(-4)}, "renewal_soon", 10, "До продления 4 дня"),
        ({"subscription_month": 1}, "first_month", 10, "Первый месяц подписки"),
    ],
)
def test_single_rule(changes, code, weight, text):
    result = score(**changes)
    assert result.reasons == [{"code": code, "text_ru": text, "weight": weight}]
    assert result.score == weight


@pytest.mark.parametrize(
    "changes",
    [
        {"last_active": ago(7)},
        {"recent_events": 5},  # exactly half is not "more than 50%"
        {"previous_events": 0, "recent_events": 0},
        {"last_homework": ago(13)},
        {"has_homework": False, "last_homework": None},
        {"joined": ago(13), "last_homework": None},
        {"renewal_date": ago(-7)},
        {"renewal_date": ago(1)},
    ],
)
def test_boundaries_add_nothing(changes):
    assert score(**changes).score == 0


@pytest.mark.parametrize("has_homework", [True, False])
def test_gone_for_two_weeks_is_high_on_both_tariffs(has_homework):
    result = score(
        last_active=ago(20), recent_events=0, previous_events=0,
        has_homework=has_homework, last_homework=ago(30),
    )
    assert result.level == "high"
    assert {"inactive", "gone"} <= {reason["code"] for reason in result.reasons}


def test_never_active_counts_from_joining():
    assert score(joined=ago(15), last_active=None).score >= 65
    assert score(joined=ago(2), last_active=None).score == 0


def test_score_is_capped():
    result = score(
        last_active=ago(20), recent_events=0, previous_events=5, lessons_done=0,
        last_homework=None, report_opened=False, renewal_date=ago(-1), subscription_month=1,
    )
    assert result.score == 100


@pytest.mark.parametrize(
    "value, level", [(34, "low"), (35, "medium"), (64, "medium"), (65, "high")]
)
def test_levels(value, level):
    assert level_for(value) == level


@pytest.mark.parametrize(
    "number, text", [(1, "1 день"), (4, "4 дня"), (11, "11 дней"), (21, "21 день")]
)
def test_russian_plurals(number, text):
    assert days_ru(number) == text
