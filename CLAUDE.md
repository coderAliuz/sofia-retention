# Sofia Retention (MVP)

Obunadan chiqishni kamaytiradigan servis: xavf bahosi, AI-xabarlar, Telegram-bot, dashboard, API.
To'liq texnik topshiriq quyida. Talablar bo'yicha yagona manba shu fayl:

@TZ_Sofia_Retention_MVP.md

## Ish tartibi

- TZ §14 dagi bosqichlar bo'yicha yur. Har bosqichdan keyin ishga tushirib tekshir, keyin commit qil.
- Repozitoriy ildizi — shu papka. §11 dagi `sofia-retention/` ichidagilar to'g'ridan-to'g'ri shu yerda yaratiladi.
- Talab noaniq yoki ziddiyatli bo'lsa, taxmin qilma, so'ra. Talab o'zgarsa, TZ faylini ham yangila.
- §15 dagi narsalarni qo'shma.

## Qoidalar

- Interfeys, bot xabarlari va README — rus tilida. Kod va izohlar — ingliz tilida.
- Sirlar (API kalit, token, parol) faqat `.env` da. `.env` `.gitignore` da bo'lsin, namunasi — `.env.example`.
- Faqat sintetik ma'lumotlar. Haqiqiy shaxsiy ma'lumot ishlatilmaydi.
- Testlarda haqiqiy LLM va Telegram chaqirilmaydi (mock).
- Ball hisoblash faqat `retention/scoring.py` da, promptlar faqat `retention/prompts.py` da.

## Muhit

- Windows 11, PowerShell. Hammasi Docker Compose orqali ishlaydi (lokalda ham, Hetzner VPS'da ham).
- Konteynerda Python 3.12, PostgreSQL 17. Hostdagi Python ishlatilmaydi.
- Django 5, DRF, pytest + pytest-django.

## Buyruqlar

```powershell
docker compose up -d --build                       # migratsiya bilan ishga tushadi, http://127.0.0.1:8010/ (login: .env dagi DEMO_USER)
docker compose run --rm web pytest
docker compose run --rm web python manage.py makemigrations
docker compose run --rm web python manage.py createsuperuser
docker compose logs -f web
docker compose down
docker compose -f compose.prod.yml up -d --build    # production (VPS)
```

```powershell
docker compose exec web python manage.py seed_demo   # sintetik ma'lumotlarni qaytadan yaratadi
docker compose exec web python manage.py run_daily
```

Bot `bot` servisida ishlaydi (`docker compose logs -f bot`); `.env` dagi token o'zgarsa `docker compose up -d`.
