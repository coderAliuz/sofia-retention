# Sofia Retention (MVP)

Сервис, который помогает удерживать участников подписки Sofia AI.
Работает на синтетических данных: настоящие персональные данные не используются.

## Проблема

Из месячной подписки уходит около 25% участников. Цель — 15–20%.
Кураторство и проверка заданий уже автоматизированы, поэтому сервис занимается только удержанием.

## Решение

1. **Оценка риска ухода** по активности, с понятными причинами («Не заходил 9 дней»). Только правила, без ML.
2. **Личные сообщения в Telegram**: дайджест перед продлением, возвращение, приближение этапа. При отмене вместо неё предлагается пауза на 2 недели.
3. **Дашборд** для команды: кто в зоне риска, почему и какие сообщения сработали.
4. **Геймификация**: баллы, дни подряд, этапы, прогресс по урокам.
5. **Контрольная группа** (15%): ей не пишут, чтобы эффект можно было измерить на реальных данных.

## Архитектура

```
Sofia ──HTTP API──► web (Django + DRF) ──► PostgreSQL ◄── bot (aiogram, polling)
                     │  дашборд                                  │
                     └─ run_daily (кнопка или systemd timer)     └─► Telegram
                             └─► LLM (Anthropic, OpenAI или Gemini), при ошибке — шаблон
```

| Каталог | Что внутри |
|---|---|
| `retention/` | модели, `scoring.py`, `prompts.py`, `llm.py`, правила сообщений, API |
| `dashboard/` | страницы и шаблоны |
| `bot/` | Telegram-бот |
| `deploy/` | Nginx и systemd |

### Оценка риска

| Сигнал | Баллы |
|---|---|
| Не было активности больше 7 дней | +25 |
| Больше 14 дней (дополнительно) | +40 |
| Активность за 7 дней упала больше чем на 50% | +20 |
| Отставание от программы | +15 |
| Нет заданий 2 недели (тариф «Профессия») | +10 |
| Не открывал AI-отчёт | +10 |
| До продления меньше 7 дней | +10 |
| Первый месяц подписки | +10 |

0–34 — низкий, 35–64 — средний, от 65 — высокий. Максимум 100.

## Интеграция: как подключить к Sofia

Все запросы идут с заголовком `Authorization: Bearer <INGEST_TOKEN>`.

1. Один раз передать участников (`POST /api/participants/`).
2. Настроить в Sofia вебхуки: действия участников → `/api/events/`, продления и отмены → `/api/subscription-events/`.
3. Для реальных участников передать `telegram_id`. Участник должен сначала сам написать боту: иначе Telegram не даст отправить ему сообщение.

```bash
export URL=http://127.0.0.1:8010
export TOKEN=значение_INGEST_TOKEN

# Создать или обновить участника (по external_id)
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  $URL/api/participants/ \
  -d '{"external_id":"sofia-1001","name":"Test","tariff":"profession","renewal_date":"2027-01-20"}'

# События, по одному или пачкой до 500. Повторный event_id игнорируется
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  $URL/api/events/ \
  -d '{"events":[{"event_id":"evt-1","external_id":"sofia-1001","type":"login"},
       {"event_id":"evt-2","external_id":"sofia-1001","type":"lesson_completed","meta":{"lesson":1}}]}'

# Продление, отмена, пауза: renewed | cancelled | paused | resumed
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  $URL/api/subscription-events/ \
  -d '{"event_id":"sub-1","external_id":"sofia-1001","type":"renewed"}'

# Текущий риск и причины
curl -H "Authorization: Bearer $TOKEN" $URL/api/participants/sofia-1001/risk/
```

Типы событий: `login`, `lesson_completed` (нужен `meta.lesson`), `homework_submitted`, `chat_message`,
`report_opened`, `ai_assistant_used`, `client_test_created`. Оценка пересчитывается сразу после приёма.

Для тарифов нужна программа уроков (модель `Lesson`). Сейчас её создаёт `seed_demo`,
для реальной программы уроки заполняются в `/admin/`.

## Запуск

Нужен только Docker.

```bash
cp .env.example .env          # заполните SECRET_KEY, пароли и токены
docker compose up -d --build
docker compose exec web python manage.py seed_demo    # 300 участников, 60 дней
docker compose exec web python manage.py run_daily    # риск и черновики сообщений
docker compose run --rm web pytest
```

Дашборд: http://127.0.0.1:8010, логин и пароль — `DEMO_USER` и `DEMO_PASSWORD` из `.env`.

| Переменная | Назначение |
|---|---|
| `TELEGRAM_BOT_TOKEN` | токен от @BotFather; без него бот не запускается |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` | без ключа все тексты берутся из шаблонов |
| `LLM_DAILY_LIMIT` | максимум запросов к LLM в день (100) |
| `AUTO_SEND` | `true` — отправлять без проверки сотрудником |
| `DEMO_MODE` | синтетические участники продолжают «жить» при каждом расчёте |

После изменения `.env`: `docker compose up -d`.

## Демо в Telegram

1. Отправьте боту `/start` и выберите персонажа, например «Анна — высокий риск».
   Через 2 секунды придёт сообщение под его уровень риска: высокий — возвращение, средний — дайджест, низкий — этап.
   `/demo` покажет все 4 вида сообщений подряд.
2. В дашборде откройте этого участника, нажмите «Сгенерировать сообщение», затем «Отправить».
3. Нажмите кнопку под сообщением в Telegram. «Хочу отменить подписку» предложит паузу.
4. `/progress` покажет баллы и прогресс. Реакции видны на странице «Эффективность».

Персонажа может занять любой, кто написал боту: это демо, а не способ авторизации.
`seed_demo` пересоздаёт персонажей, после него снова отправьте `/start`.

## Деплой (VPS)

Сервер за Cloudflare, TLS — Cloudflare Origin Certificate для `*.registo.uz`.

```bash
# с рабочей машины: передать текущий коммит на сервер
git archive HEAD | ssh <сервер> "mkdir -p /opt/sofia-retention && tar -x -C /opt/sofia-retention"

# на сервере, в /opt/sofia-retention
cp .env.example .env    # DEBUG=false, ALLOWED_HOSTS=sofia.registo.uz,localhost, свои секреты
docker compose -f compose.prod.yml up -d --build
docker compose -f compose.prod.yml exec web python manage.py seed_demo
docker compose -f compose.prod.yml exec web python manage.py run_daily

cp deploy/nginx.conf /etc/nginx/sites-available/sofia-demo
ln -s /etc/nginx/sites-available/sofia-demo /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx

cp deploy/sofia-daily.service deploy/sofia-daily.timer /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now sofia-daily.timer
```

Бот с одним токеном может работать только в одном месте: после деплоя остановите локальный (`docker compose stop bot`).

## Демо-ссылки

- Дашборд: https://sofia.registo.uz (логин и пароль выдаются отдельно)
- Бот: https://t.me/sofiaai_retention_bot

## Скриншоты

**Обзор**

![Обзор](docs/screenshots/overview.png)

**Риск**

![Риск](docs/screenshots/risk.png)

**Участник**

![Участник](docs/screenshots/participant.png)

**Эффективность**

![Эффективность](docs/screenshots/effectiveness.png)

## Ограничения MVP

- Продления в демо сгенерированы случайно и не зависят от сообщений: по ним нельзя судить об эффекте.
- Прогноз оттока — оценка с условными коэффициентами (0.6 / 0.25 / 0.08), а не модель.
- Нет реальных платежей, мобильного приложения и ML.
- Перед работой с реальными данными нужно решить вопрос о персональных данных: имя и выжимка из отчёта передаются LLM-провайдеру.
