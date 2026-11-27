# Обновление finance.hazdeen.xyz

В конфигурации из `deploy/finance.Caddyfile` frontend обслуживается по `/`. Все адреса `/api` и `/api/*` передаются backend на `127.0.0.1:8003` с сохранением префикса. `/api` и `/api/` возвращают JSON, методы приложения расположены под `/api/v1`, документация — `/api/docs`, схема — `/api/openapi.json`. Веб-интерфейс не должен возвращаться для API-маршрутов.

`handle /api/*` не захватывает точный путь `/api`: без отдельного совпадения он попадает в SPA fallback. Исправление: именованный matcher `@api path /api /api/*` из `finance.Caddyfile`.

Если Caddy проксирует весь сайт в FastAPI на `172.18.0.1:8003`, для готового архива используйте [вариант с существующим PM2 и Caddy](../android/RELEASE-1.5.2.md#сервер-с-pm2-и-прокси-на-1721801).

## Полное обновление сайта, API и APK

Для готового архива используйте [инструкцию к релизу 1.5.2](../android/RELEASE-1.5.2.md). При обновлении из Git сначала загрузите подписанный `moi-finansy-1.5.2.apk` в `/home/hazdeen/` через SFTP. Затем на сервере:

```sh
cd /var/www/smart-finance
git pull --ff-only
bash scripts/update-server.sh /home/hazdeen/moi-finansy-1.5.2.apk
```

Скрипт проверяет контрольную сумму APK, находит Python-окружение backend, применяет миграции (до `f614c540d254`, включая отчёты компаний и вклады), копирует APK в `frontend/public/`, собирает frontend с `/api/v1`, перезапускает `smart-finance-api`, обновляет конфигурацию Caddy, проверяет ответы API и сверяет SHA-256 APK по постоянной ссылке. База берётся из существующего `backend/.env` или переменной `DATABASE_URL`; используйте те же настройки, с которыми запущен backend. Если Python находится в другом каталоге, передайте его явно:

```sh
FINANCE_PYTHON=/полный/путь/к/python bash scripts/update-server.sh /home/hazdeen/moi-finansy-1.5.2.apk
```

Для существующей системной службы передайте её точное имя через `FINANCE_SYSTEMD_UNIT`. Скрипт проверит состояние службы до сборки и перезапустит её через `systemctl`. В обновлении с 1.5.x используйте `FINANCE_SKIP_MIGRATIONS=1`, чтобы использовать существующую схему базы.

```sh
FINANCE_SYSTEMD_UNIT=имя.service FINANCE_SKIP_MIGRATIONS=1 \
  bash scripts/update-server.sh /home/hazdeen/moi-finansy-1.5.2.apk
```

Все Caddy-сайты, кроме `finance.hazdeen.xyz`, сохраняются. Перед заменой конфигурация проверяется через `caddy validate`; резервная копия хранится в `/var/backups/smart-finance/`. Если перезагрузка конфигурации не удаётся, скрипт возвращает предыдущий файл.

Для применения только маршрутизации Caddy:

```sh
sudo python3 scripts/configure-caddy.py
```

Эта команда предполагает, что backend уже обновлён и перезапущен. Посмотреть полный результат без применения: `python3 scripts/configure-caddy.py --dry-run`.


После перезапуска backend скрипт ждёт его готовности до 60 секунд, прежде чем менять Caddy. Затем повторяет проверку через публичный HTTPS-домен. Временные ошибки подключения и HTTP 502/503/504 повторяются; другие ошибки сообщаются сразу, без попытки разобрать HTML как JSON. Проверить сайт отдельно без обновления: `python3 scripts/check-server.py`.

## Проверить существующий аккаунт

Для системной службы рабочий каталог можно посмотреть через `systemctl show имя.service -p WorkingDirectory`. Для процесса PM2 используйте `pm2 describe smart-finance-api`. Диагностика ниже использует `backend/.env` или `DATABASE_URL` в окружении. Используйте ту же базу и Python, с которыми работает API. Если виртуальное окружение называется `venv`, замените `../.venv/bin/python` на `../venv/bin/python`.

```sh
cd /var/www/smart-finance/backend
../.venv/bin/python - <<'PY'
import asyncio
from getpass import getpass

from sqlalchemy import select

from app.core.auth import verify_password
from app.core.database import AsyncSessionLocal, engine
from app.models.auth import WebAccount

async def check():
    login = getpass('Логин: ').strip().lower()
    try:
        async with AsyncSessionLocal() as db:
            password_hash = await db.scalar(
                select(WebAccount.password_hash).where(WebAccount.login == login)
            )
        if password_hash is None:
            print('В этой базе нет аккаунта с таким логином.')
            return
        password = getpass('Пароль для проверки: ')
        print('Пароль совпадает.' if verify_password(password, password_hash) else 'Пароль не совпадает.')
    finally:
        await engine.dispose()

asyncio.run(check())
PY
```

Команда читает одну запись. Пароль вводится скрыто. Журнал системной службы доступен через `journalctl -u имя.service -n 60 --no-pager`. Для процесса PM2 используйте `pm2 logs smart-finance-api --lines 60 --nostream`.
