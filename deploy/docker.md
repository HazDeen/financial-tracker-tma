# Запуск Smart Finance на finance.hazbit.ru

Compose запускает FastAPI с собранным React-интерфейсом, Caddy и, по умолчанию, PostgreSQL 17. Публичные порты открывает Caddy. База, файл SQLite и сертификаты хранятся в отдельных томах Docker.

## 1. Подготовьте новый сервер

Установите Git, OpenSSL, Docker Engine и плагин Docker Compose. Команды ниже рассчитаны на Bash и пользователя с доступом к Docker. [Docker для Ubuntu](https://docs.docker.com/engine/install/ubuntu/) · [Docker для Debian](https://docs.docker.com/engine/install/debian/)

```bash
docker compose version
git clone https://github.com/HazDeen/financial-tracker-tma.git
cd financial-tracker-tma
FINANCE_DB_PASSWORD=$(openssl rand -hex 32) &&
  (set -C; umask 077; sed "s/replace-with-hex/$FINANCE_DB_PASSWORD/" .env.example > .env)
unset FINANCE_DB_PASSWORD
docker compose config --quiet
docker compose build app
```

Если клонирование требует авторизации, используйте GitHub-учётные данные или SSH-ключ с доступом к репозиторию. Опциональные ключи Gemini и Telegram задаются в корневом `.env`. Compose использует этот файл для настройки контейнеров.

Выберите один из вариантов базы ниже. Для переноса сделайте финальную копию после остановки старого API и других процессов, которые пишут в базу, включая планировщик или бот, если они запущены. Для API под PM2 используйте `pm2 stop smart-finance-api` от владельца процесса. Для системной службы используйте `sudo systemctl stop ИМЯ.service`, подставив имя действующей службы. Пробную копию можно снять заранее, пока приложение работает.

## 2. Подготовьте базу

Посмотрите `DATABASE_URL` действующего процесса на старом сервере. Для системной службы проверьте, какой файл окружения и рабочий каталог указаны в её unit. Для PM2 посмотрите `pm2 describe smart-finance-api` и настройку окружения процесса. `backend/.env` используется, если `DATABASE_URL` не задан в окружении. Схема `postgresql+asyncpg://` означает PostgreSQL, `sqlite+aiosqlite://` — SQLite. Относительный путь к SQLite отсчитывайте от рабочего каталога API.

### PostgreSQL с переносом данных

На старом сервере задайте адрес, порт, имя базы и пользователя по рабочему `DATABASE_URL`. Для подключения с паролем `pg_dump` и `psql` запросят его в терминале. Для локальной базы с доступом через системного пользователя `postgres` замените вызов `pg_dump` ниже на `sudo -u postgres pg_dump --format=custom --dbname="$FINANCE_OLD_DB_NAME" > finance.dump`.

```bash
FINANCE_OLD_DB_HOST=127.0.0.1
FINANCE_OLD_DB_PORT=5432
FINANCE_OLD_DB_NAME=OLD_DB_NAME
FINANCE_OLD_DB_USER=OLD_DB_USER

psql -h "$FINANCE_OLD_DB_HOST" -p "$FINANCE_OLD_DB_PORT" \
  -U "$FINANCE_OLD_DB_USER" -d "$FINANCE_OLD_DB_NAME" -Atc 'SHOW server_version;'
pg_dump --version
```

Используйте `pg_dump` той же основной версии, что и исходный сервер. На новом сервере оставьте `POSTGRES_TAG=17-bookworm`, если исходная версия 17 или ниже. Для более новой версии укажите соответствующий тег до первого запуска `db`, например `18-bookworm`. Один том данных рассчитан на одну основную версию PostgreSQL. [Документация pg_dump](https://www.postgresql.org/docs/current/app-pgdump.html) · [Теги образа PostgreSQL](https://hub.docker.com/_/postgres)

На старом сервере после остановки записи сделайте дамп и отправьте его на новый. Подставьте SSH-пользователя и адрес нового сервера.

```bash
umask 077
FINANCE_BACKUP_DIR=$(mktemp -d "$HOME/finance-backup.XXXXXX")
(
  cd "$FINANCE_BACKUP_DIR" &&
  pg_dump -h "$FINANCE_OLD_DB_HOST" -p "$FINANCE_OLD_DB_PORT" \
    -U "$FINANCE_OLD_DB_USER" -d "$FINANCE_OLD_DB_NAME" \
    --format=custom > finance.dump &&
  pg_restore --list finance.dump >/dev/null &&
  sha256sum finance.dump > finance.dump.sha256 &&
  scp -p finance.dump finance.dump.sha256 NEW_USER@NEW_IP:~/
)
```

Если между серверами нет SSH-доступа, перенесите оба файла через свой компьютер. Храните резервную копию отдельно от каталога Git.

На новом сервере из каталога репозитория проверьте копию и поднимите только БД. Восстановление рассчитано на пустую базу приложения, до первого запуска миграций. `--single-transaction` откатывает восстановление целиком при ошибке. [Документация pg_restore](https://www.postgresql.org/docs/current/app-pgrestore.html)

```bash
(cd "$HOME" && sha256sum -c finance.dump.sha256) &&
docker compose up -d --wait db &&
docker compose exec -T db sh -ec '
  tables=$(psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
    -c "SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname = '\''public'\'';")
  if [ "$tables" != 0 ]; then
    echo "Target database already contains tables." >&2
    exit 1
  fi
  exec pg_restore --single-transaction --no-owner --no-privileges \
    -U "$POSTGRES_USER" -d "$POSTGRES_DB"
' < "$HOME/finance.dump"
```

После успешного восстановления примените миграции тем же образом, что и для новой базы ниже. Если база уже содержит таблицы проекта, но в архиве нет `alembic_version`, сначала выясните фактическую версию схемы. В таком случае Alembic может попытаться создать существующие таблицы. При любой ошибке восстановления или миграции остановитесь до запуска сайта.

### Миграции PostgreSQL и запуск с пустой базой

```bash
docker compose up -d --wait db &&
docker compose run --rm --no-deps app python -m alembic upgrade head &&
docker compose run --rm --no-deps app python -m alembic current
```

На рабочей базе в конце ожидается `f614c540d254 (head)` для версии 1.5.2.

### SQLite с переносом данных

На старом сервере укажите абсолютный путь к рабочему файлу. Команда `.backup` сохраняет согласованную копию, включая закоммиченные записи из WAL.

```bash
FINANCE_OLD_SQLITE=/path/to/web-finance.db
umask 077
FINANCE_BACKUP_DIR=$(mktemp -d "$HOME/finance-backup.XXXXXX")
(
  cd "$FINANCE_BACKUP_DIR" &&
  sqlite3 -readonly -bail "$FINANCE_OLD_SQLITE" '.backup finance.sqlite3' &&
  test "$(sqlite3 -readonly -bail finance.sqlite3 'PRAGMA quick_check;')" = ok &&
  sha256sum finance.sqlite3 > finance.sqlite3.sha256 &&
  scp -p finance.sqlite3 finance.sqlite3.sha256 NEW_USER@NEW_IP:~/
)
```

На новом сервере задайте в корневом `.env` две строки ниже. Путь должен совпадать с томом `sqlite_data` в Compose.

```dotenv
COMPOSE_PROFILES=
DATABASE_URL=sqlite+aiosqlite:////app/data/finance.db
```

До первого запуска приложения положите копию в том. Команда сохраняет существующий `finance.db`, если файл уже есть.

```bash
(cd "$HOME" && sha256sum -c finance.sqlite3.sha256) &&
docker compose run --rm -T --no-deps app sh -ec '
  umask 077
  tmp=$(mktemp /app/data/finance.db.XXXXXX)
  trap "rm -f -- \"$tmp\"" EXIT
  cat > "$tmp"
  test -s "$tmp"
  ln "$tmp" /app/data/finance.db
' < "$HOME/finance.sqlite3"
```

Для новой пустой SQLite достаточно задать эти две строки в `.env`. Приложение создаст таблицы при запуске.

## 3. Включите HTTPS и проверьте сайт

Укажите в DNS `A` для `finance.hazbit.ru` на публичный IPv4 нового сервера. Если сервер принимает соединения по IPv6, укажите его адрес в `AAAA`. Для выпуска сертификата домен должен разрешаться в адрес этого сервера, а TCP 80 и 443 должны быть доступны снаружи и свободны на хосте. UDP 443 используется для HTTP/3. [Автоматический HTTPS в Caddy](https://caddyserver.com/docs/automatic-https)

```bash
docker compose up -d --wait
docker compose ps
curl --fail --show-error https://finance.hazbit.ru/api/health
curl --fail --show-error --output /dev/null https://finance.hazbit.ru/
```

Откройте `https://finance.hazbit.ru`, войдите под старым логином и сверьте операции и остатки. На новом домене нужно войти заново: прежняя cookie осталась в браузере на старом домене. Выпущенный APK 1.5.2 и блок его скачивания по-прежнему используют `finance.hazdeen.xyz`. Чтобы приложение Android работало с новым API, нужен APK, собранный для `finance.hazbit.ru`.

Если сайт или сертификат ещё недоступны, посмотрите `docker compose logs --tail=100 caddy app`. Для PostgreSQL дополнительно проверьте `docker compose logs --tail=100 db`.

## Обновление из Git

Из каталога репозитория выполните команды ниже для PostgreSQL. Для SQLite пропустите строку с Alembic.

```bash
git pull --ff-only &&
docker compose build app &&
docker compose run --rm --no-deps app python -m alembic upgrade head &&
docker compose up -d --wait
```

Постоянные данные сохраняются при пересоздании контейнеров. Команда `docker compose down -v` удаляет тома с БД и сертификатами.
