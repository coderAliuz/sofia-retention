# TZ: Sofia Retention — obunani saqlab qolish uchun AI-tizim (MVP)

> Bu fayl Claude Code uchun texnik topshiriq. Uni repozitoriy ildizida `CLAUDE.md` yonida saqlang (`CLAUDE.md` uni import qiladi) va Claude Code'ga bosqichma-bosqich bajartiring.
> Interfeys, bot xabarlari va README — **rus tilida** (mijoz rusiyzabon). Kod va izohlar — ingliz tilida.

---

## 1. Kontekst

**Sofia AI** — kasb tanlash (proforientatsiya) bo'yicha obunali ekotizim. Taxminan 1000+ qatnashchi, obuna oyiga 5–10 ming.
Qatnashchi yo'li: obuna → Telegram-kanal, chat va o'quv platformasi → testlar → AI-hisobot → o'qish (modullar, uy vazifalari) → 3-oyda shaxsiy sayt → har oy obunani uzaytirish.

Tariflar:
- **"Профессия"** (asosiy) — qatnashchi kasb maslahatchisi bo'lishni o'rganadi.
- **"Для себя"** — shaxsiy rivojlanish va AI-yordamchi.

**Asosiy muammo:** oylik obunadan chiqish **~25%**. Kompaniyaning maqsadi uni **15–20%** ga tushirish.
Kuratorlik ishi va uy vazifalarini tekshirish allaqachon AI bilan avtomatlashtirilgan, shuning uchun bu qismga **tegmaymiz**.

## 2. MVP maqsadi

Obunadan chiqishni kamaytiradigan va keyinchalik Sofia tizimiga **API/webhook orqali ulanadigan** mustaqil servis qurish. Servis to'rtta ishni bajaradi:

1. Har bir qatnashchining **ketib qolish xavfini** faolligi bo'yicha baholaydi va xavf sabablarini tushuntiradi.
2. Obuna tugashidan oldin Telegram orqali **shaxsiy AI-dayjest** yuboradi: nimaga erishdi va keyingi qadami nima.
3. Xavf yuqori bo'lsa, **"qaytarish" ssenariylari**ni ishga tushiradi. Ulardan biri — obunani bekor qilish o'rniga "pauza" taklifi.
4. Jamoaga **dashboard** ko'rsatadi: kim xavf ostida, nima sababdan, qaysi xabar ishladi.

Qo'shimcha: **geymifikatsiya** — ballar, ketma-ket faol kunlar (streak) va bosqichlar, masalan "Личный сайт — осталось 3 урока".

Demo **sintetik ma'lumotlarda** ishlaydi. Haqiqiy shaxsiy ma'lumotlar ishlatilmaydi.

## 3. Texnologiyalar

- Python 3.12, **Django 5** (modellar, admin, dashboard sahifalari), **Django REST Framework** (API)
- **aiogram 3** (Telegram-bot, polling rejimida)
- PostgreSQL (lokalda ham, prod'da ham Docker orqali)
- Ishga tushirish: **Docker Compose** (`db`, `web`, keyinroq `bot` va rejalashtiruvchi)
- LLM: provayder abstraksiyasi orqali — `LLM_PROVIDER=anthropic|openai|gemini`, kalit `.env` faylda
- Dashboard: Django templates + Tailwind (CDN) + Chart.js (CDN)
- Rejalashtiruvchi: `manage.py run_daily` buyrug'i (prod'da systemd timer orqali) + dashboarddagi "Запустить расчёт" tugmasi
- Konfiguratsiya: `django-environ`, `.env.example`

## 4. Ma'lumotlar modeli

```
Participant
  id, external_id (Sofia'dagi ID), name, telegram_id (nullable), tariff (profession|self),
  joined_at, subscription_month (1,2,3…), renewal_date, status (active|paused|churned),
  paused_until (date, nullable), is_holdout (bool: nazorat guruhi),
  report_summary (TEXT: kuchli tomonlar, maqsadlar — AI-hisobotdan qisqa mazmun),
  simulated_until (faqat sintetik qatnashchilar: demo hodisalari yaratilgan oxirgi kun)

ActivityEvent
  event_id (unique: dublikatdan himoya), participant, type, created_at, meta (JSON)
  type: login | lesson_completed | homework_submitted | chat_message |
        report_opened | ai_assistant_used | client_test_created (Профессия kabineti)

RiskScore
  participant, score (0–100), level (low|medium|high), reasons (JSON: [{code, text_ru, weight}]),
  computed_at

Nudge
  participant, kind (digest|winback|pause_offer|milestone), text, channel (telegram),
  status (draft|sent|simulated|failed), sent_at, cycle (renewal_date — qaysi obuna davri),
  milestone (milestone xabari uchun bosqich nomi), source (llm|template), created_at

LLMUsage
  date, requests (kunlik LLM limiti uchun)

RunLog
  started_at, finished_at, running, ok, summary (bir vaqtda faqat bitta hisoblash)

NudgeAction (bitta xabarga bir nechta natija, ustidan yozilmaydi)
  nudge, action (clicked_continue|asked_help|cancel_requested|paused|cancel_confirmed), created_at

SubscriptionEvent
  event_id (unique), participant, type (renewed|cancelled|paused|resumed), created_at

Lesson (o'quv dasturi, har bir tarif uchun)
  tariff, number, title, due_day (joined_at'dan necha kunda o'tilishi kutiladi),
  milestone (nullable, masalan «Личный сайт»)

Gamification
  participant, points, streak_days, last_active_date, milestones (JSON)
```

- O'tilgan darslar `lesson_completed` hodisasining `meta.lesson` qiymatidan aniqlanadi.
- **Ballar:** dars 10, uy vazifasi 20, mijoz testi 10, hisobot ochish 5, AI-yordamchi 3, login 2, chat xabari 1 (kuniga ko'pi bilan 5).
- **Streak:** kamida bitta hodisa bo'lgan ketma-ket kunlar soni. Vaqt mintaqasi: `Europe/Moscow` (`.env` da o'zgartiriladi).

## 5. Xavfni baholash (izohlanadigan, qoidalarga asoslangan)

Faqat qoidalarga asoslangan baholash, ML ishlatilmaydi. Har bir qoida ballni oshiradi va **ruscha sabab** qo'shadi:

| Signal | Ball | Sabab (RU) |
|---|---|---|
| Oxirgi faollikdan beri 7 kundan ko'p | +25 | «Не заходил 9 дней» |
| Oxirgi faollikdan beri 14 kundan ko'p (yuqoridagiga qo'shimcha) | +40 | «Пропал больше двух недель назад» |
| So'nggi 7 kundagi faollik oldingi 7 kunga nisbatan 50% dan ko'p kamaygan | +20 | «Активность упала на 60%» |
| Darslar bo'yicha progress kutilganidan orqada | +15 | «Отстаёт от программы: 2 из 6 уроков» |
| 14 kun ichida bitta ham uy vazifasi yo'q | +10 | «Нет сданных заданий 2 недели» |
| AI-hisobot ochilmagan | +10 | «Не открывал свой отчёт» |
| Obuna tugashiga 7 kundan kam qolgan | +10 | «До продления 4 дня» |
| Obunaning 1-oyi (eng xavfli davr) | +10 | «Первый месяц подписки» |

Daraja: `0–34 low`, `35–64 medium`, `65+ high`. Ball 100 dan oshmaydi.

Qoidalar:
- Hech qachon faol bo'lmagan qatnashchi uchun kunlar `joined_at` dan sanaladi.
- Oldingi 7 kunda faollik bo'lmasa, «faollik kamaydi» qoidasi qo'llanmaydi.
- Uy vazifasi qoidasi faqat «Профессия» tarifida va qo'shilganiga kamida 14 kun bo'lganlarga qo'llanadi.
- Darslardan orqada qolish `Lesson.due_day` bo'yicha hisoblanadi (ikkala tarifda ham).
- `paused` va `churned` qatnashchilar baholanmaydi va ularga xabar yuborilmaydi.
Bu logika `retention/scoring.py` faylida bo'lsin va pytest testlari bilan qoplansin.

## 6. AI-xabarlar

Barcha promptlar `retention/prompts.py` faylida saqlanadi. LLM'ga beriladigan kontekst: ism, tarif, obuna oyi, `report_summary`, oxirgi 30 kun statistikasi, xavf sabablari va keyingi bosqich.

- **digest** — obuna tugashidan 5 kun oldin hammaga yuboriladi. Ohangi iliq va aniq: 1) bu oyda nimalar qildi (raqamlar bilan), 2) hisobotdagi maqsadiga qanday bog'liq, 3) keyingi oydagi bitta aniq qadam. 600 belgidan oshmasin.
- **winback** — xavf darajasi `high` bo'lsa yuboriladi. Ayblamasdan, bitta kichik oson qadam taklif qilinadi.
- **pause_offer** — qatnashchi "хочу отменить" bosganda yuboriladi. Bekor qilish o'rniga 2 haftalik pauza taklif qilinadi.
- **milestone** — bosqichga yaqinlashganda yuboriladi, masalan: «До личного сайта осталось 3 урока».

**Takrorlanmaslik qoidalari** (`run_daily` har kuni ishlaydi):
- digest — har obuna davrida bir marta. Uzaytirishga 5 kun yoki kamroq qolgan va hali yuborilmagan bo'lsa yaratiladi.
- winback — 7 kunda ko'pi bilan bir marta.
- milestone — har bir bosqich uchun bir marta, bosqichgacha 3 ta yoki kamroq dars qolganda.
- pause_offer — har obuna davrida bir marta. Tugma bosilganda darhol yuboriladi (`AUTO_SEND` ga bog'liq emas).
- Yuborilmagan qoralama bo'lsa, o'sha turdagi yangisi yaratilmaydi. Kuniga bitta qatnashchiga ko'pi bilan bitta avtomatik xabar.

**Pauza:** pause_offer tagida «Поставить на паузу» va «Всё равно отменить» tugmalari bor. Pauza tanlansa: `status=paused`, `paused_until` = bugun + 14 kun, `renewal_date` 14 kunga suriladi. Muddat tugagach, `run_daily` statusni `active` ga qaytaradi.

**Nazorat guruhi:** qatnashchilarning 15% i yaratilayotganda tasodifiy `is_holdout=true` qilinadi (`HOLDOUT_SHARE`). Ularga digest, winback va milestone yuborilmaydi; pause_offer hammaga ishlaydi. Demo-personajlar bu guruhga kirmaydi.

**Telegram ID yo'q bo'lsa** (sintetik qatnashchilar), «Отправить» bosilganda xabar `simulated` holatiga o'tadi.

**LLM limiti:** kuniga ko'pi bilan `LLM_DAILY_LIMIT` (standart 100) ta so'rov, undan keyin shablon matn ishlatiladi.

LLM javob bermasa, shablon matn yuboriladi (fallback). Xabarlar dashboardda **oldindan ko'rib chiqiladi**: xodim matnni ko'radi va "Отправить" tugmasini bosadi. `AUTO_SEND=true` bo'lsa, xabarlar avtomatik yuboriladi.

## 7. Telegram-bot (aiogram 3)

- `/start` — demo rejimda tayyor personajlardan birini tanlash (masalan «Анна — высокий риск»). Bu Telegram ID'ni Participant'ga bog'laydi.
- Personaj tanlangandan 2 soniya o'tib xavf darajasiga mos xabar avtomatik yuboriladi: high → winback, medium → digest, low → milestone.
- `/demo` — tanlangan personajga 4 turdagi xabarni ketma-ket ko'rsatadi. Bu ikki holatda takrorlanmaslik qoidalari qo'llanmaydi (faqat demo-personajlar).
- Xabarlar tagidagi tugmalar: «Продолжить обучение», «Нужна помощь», «Хочу отменить подписку». Oxirgisi pause_offer'ni ishga tushiradi.
- `/progress` — ballar, streak, keyingi bosqich va progress-bar (matn ko'rinishida).
- Har bir tugma bosilishi `NudgeAction` ga yoziladi.
- Bitta demo-personajni bir vaqtda bitta Telegram ID egallaydi: yangi `/start` eski bog'lanishni bekor qiladi.

## 8. API (integratsiya uchun)

Token orqali autentifikatsiya (`Authorization: Bearer <INGEST_TOKEN>`):
- `POST /api/participants/` — qatnashchini yaratish yoki yangilash (upsert, `external_id` bo'yicha)
- `POST /api/events/` — bitta yoki bir nechta hodisa (batch). Takror `event_id` e'tiborsiz qoldiriladi. Hodisa qabul qilinishi bilan o'sha qatnashchining xavf bahosi qayta hisoblanadi
- `POST /api/subscription-events/` — uzaytirish, bekor qilish, pauza, davom ettirish. `renewed` kelganda `subscription_month` 1 ga oshadi va `renewal_date` bir oyga suriladi
- `GET /api/participants/{external_id}/risk/` — joriy xavf bahosi va sabablari

Sofia tizimi bu endpointlarga webhook yuboradi. Servisdan tashqariga chiquvchi webhook'lar MVP'ga kirmaydi.

README'da `curl` misollari va "Sofia'ga qanday ulanadi" bo'limi bo'lsin.

## 9. Dashboard (Django + Tailwind)

Kirish: demo-login (`.env` dagi foydalanuvchi). Sahifalar:
1. **Обзор** — KPI'lar: faol qatnashchilar, xavf ostidagilar (high/medium), kelasi 7 kundagi uzaytirishlar, prognoz qilingan churn % = (high × 0.6 + medium × 0.25 + low × 0.08) / faol qatnashchilar. Koeffitsientlar taxminiy, `settings` da o'zgartiriladi va dashboardda «оценка» deb belgilanadi. Grafiklar: xavf darajalari bo'yicha taqsimot, kunlik faollik.
2. **Риск** — jadval: ism, tarif, obuna oyi, ball, sabablar (chip ko'rinishida), uzaytirishgacha kunlar. Xavf darajasi bo'yicha filtr. Har bir qatorda «Сгенерировать сообщение» tugmasi: matn ko'rinadi, keyin «Отправить» bosiladi.
3. **Участник** — faollik tarixi, ballar, yuborilgan xabarlar va ularning natijasi.
4. **Эффективность** — xabar turlari bo'yicha natijalar: qancha yuborildi, qanchasi bosildi, qancha pauza va uzaytirish bo'ldi. Uzaytirish o'sha obuna davrida yuborilgan xabarlarga hisoblanadi. Alohida blok: uzaytirish va churn ulushi — xabar oladigan guruh va nazorat guruhi solishtiriladi.

Tepada «Запустить расчёт» tugmasi bo'lsin: u `run_daily` buyrug'ini chaqiradi.

## 10. Demo ma'lumotlar

`manage.py seed_demo` — 300 ta qatnashchi va 60 kunlik hodisalar yaratadi. Qatnashchilar 4 xil xulq-atvor turiga bo'linadi:
- faol (~50%)
- asta-sekin so'nayotgan (~25%)
- birdan to'xtagan (~15%)
- yangi, 1-oydagi (~10%)

Seed tasodifiy sonlarning qat'iy qiymati bilan ishlaydi, sanalar bugungi kunga nisbatan yaratiladi. `DEMO_MODE=true` bo'lsa, `run_daily` hisoblashdan oldin o'tgan kunlar uchun har bir sintetik qatnashchining xulq turiga mos yangi hodisa va uzaytirishlarni generatsiya qiladi, shunda demo eskirmaydi.

`seed_demo` o'quv dasturini (`Lesson`) ham yaratadi.

Telegram-demo uchun 3 ta tayyor personaj bo'lsin: past, o'rta va yuqori xavfli.

## 11. Repozitoriy tuzilmasi

```
sofia-retention/
  config/              Django settings, urls
  retention/           models, scoring.py, prompts.py, llm.py, services.py, api/, admin.py,
                       management/commands/ (seed_demo, run_daily)
  dashboard/           views, templates (Tailwind)
  bot/                 aiogram bot (main.py, handlers.py)
  tests/               scoring, api
  README.md            RU: muammo → yechim → arxitektura → integratsiya → ishga tushirish → demo havolalar → skrinshotlar
  .env.example, requirements.txt, Dockerfile, docker-compose.yml, systemd misollari
```

## 12. Deploy (Hetzner VPS)

- Docker Compose: Gunicorn konteyneri + PostgreSQL, hostda Nginx, subdomen (masalan `sofia-demo.registo.uz`), HTTPS (Cloudflare yoki certbot).
- Bot: alohida Compose servisi, polling rejimida.
- `run_daily`: hostdagi systemd timer `docker compose run --rm web python manage.py run_daily` ni har kuni soat 10:00 da (Europe/Moscow) chaqiradi.

## 13. Qabul qilish mezonlari

- [ ] `seed_demo` va `run_daily` buyruqlari xatosiz ishlaydi, dashboardda 300 qatnashchi va ularning xavf bahosi sabablari bilan ko'rinadi
- [ ] Xavf ostidagi qatnashchi uchun LLM xabari yaratiladi va Telegram-botga keladi
- [ ] Bot tugmalari bosilganda natija dashboarddagi «Эффективность» sahifasida ko'rinadi
- [ ] «Хочу отменить» tugmasi pauza taklifini ishga tushiradi
- [ ] API'ga `curl` orqali yuborilgan hodisa bahoni o'zgartiradi
- [ ] 14 kundan ko'p faol bo'lmagan qatnashchi `high` darajaga tushadi
- [ ] `run_daily` ikki marta ketma-ket ishlatilganda xabar va hodisalar takrorlanmaydi
- [ ] Pauza tanlansa status va `renewal_date` o'zgaradi
- [ ] «Эффективность» sahifasida nazorat guruhi bilan taqqoslash ko'rinadi
- [ ] Scoring uchun testlar o'tadi (`pytest`)
- [ ] README rus tilida, demo havolalari va skrinshotlari bilan
- [ ] Hech qanday sir (API kalit, token) repozitoriyga tushmagan

## 14. Bajarish tartibi (Claude Code uchun)

1. Skelet: Django loyihasi, modellar, admin, `.env.example`, `requirements.txt`.
2. `seed_demo` buyrug'i va `scoring.py` (testlari bilan) → `run_daily`.
3. `llm.py` (provayder abstraksiyasi va fallback) va `prompts.py`.
4. Dashboard: «Обзор» → «Риск» → «Участник» → «Эффективность».
5. aiogram bot: `/start`, demo-personajlar, tugmalar, `/progress`.
6. API va README'dagi `curl` misollari.
7. Deploy va README skrinshotlari.

Har bir bosqichdan keyin: ishga tushirib tekshirish, keyin commit.

## 15. Bu MVP'ga kirmaydi

Haqiqiy Sofia ma'lumotlari, to'lov tizimlari, mobil ilova, ML-model, chiquvchi webhook'lar, kuratorlik va uy vazifalarini tekshirish (u allaqachon bor).
