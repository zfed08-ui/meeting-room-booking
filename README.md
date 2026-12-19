# Сервис бронирования переговорок

Асинхронный backend на FastAPI, PostgreSQL, SQLAlchemy 2.x, asyncpg и Alembic. Контракт ядра находится в `openapi.yaml`. Индивидуальное расширение — лист ожидания на занятый слот (`POST /api/v1/waitlist`).

## Запуск

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps
```

API: `http://localhost:8000/api/v1`; документация: `http://localhost:8000/docs`.
Миграции применяются при старте контейнера. Первые пользователи создаются автоматически:
`alice/alice-secret`, `bob/bob-secret`, `admin/admin-secret`. Эти учётные данные — тестовые.

## Тесты

Приёмочные тесты из задания:

```bash
BASE_URL=http://localhost:8000/api/v1 CALENDAR_STUB_URL=http://localhost:9000 pytest tests/acceptance -v
```

Ни один тест не обращается к реальному интернет-календарю: compose поднимает локальную заглушку. Для локального запуска без Docker установите `requirements.txt`, настройте `.env`, запустите PostgreSQL и `stub_calendar`.

### Пример запроса

```bash
TOKEN=$(curl -s http://localhost:8000/api/v1/auth/token \
  -H 'Content-Type: application/json' \
  -d '{"username":"alice","password":"alice-secret"}' | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

curl -i http://localhost:8000/api/v1/resources \
  -H "Authorization: Bearer $TOKEN"
```

## Архитектура

```text
routers/ → services/ → repositories/ → PostgreSQL
               ↓
        ProductionCalendar
```

- `src/routers/` — HTTP-параметры, схемы входа и ответа.
- `src/services/` — бизнес-правила, авторизация, границы транзакций.
- `src/repositories/` — SQLAlchemy-запросы без commit.
- `src/main.py` — lifespan, Swagger из исходного контракта и единый перевод ошибок.
- `src/calendar.py` — асинхронный календарь с кэшем.
- `alembic/` — миграции, включая ручной PostgreSQL exclusion constraint.

## Конкурентность

Непересечение обеспечивается проверкой в сервисе и `EXCLUDE USING gist` по
`resource_id` и полуоткрытому `tstzrange`. Транзакционная advisory-блокировка
сериализует изменение броней и очередей, поэтому лимит 5 и ключи идемпотентности
защищены от гонки. Снимок исходного ответа хранится вместе с бронью.
Доступность — дополнение занятых интервалов в UTC-сутках.

## Расширение: лист ожидания

`POST /api/v1/waitlist` принимает resource_id, starts_at, ends_at.
Занятый слот позволяет встать в очередь, свободный возвращает
`409 SLOT_NOT_TAKEN`, дубликат — `409 WAITLIST_DUPLICATE`.
При отмене (в том числе автоматической) первый подходящий участник получает
pending-бронь, которую видит в GET /bookings. Назначение и отмена атомарны.

## Проверки

```bash
python -m pip install -r requirements.txt
python -m ruff check .
python -m ruff format --check .
python -m pytest tests/unit -v
python -m pytest tests/acceptance -v
python -m pytest tests/acceptance -v
```

Проверки ограничения PostgreSQL напрямую и автоматической выдачи слота:

```bash
docker compose exec -e RUN_DATABASE_TESTS=1 api python -m pytest tests/integration -v
```

Приёмочные тесты предназначены для отдельного тестового стенда: фикстура
отменяет активные брони демонстрационных пользователей перед и после тестов.
Это сохраняет историю, не пересоздаёт БД и позволяет проверить лимит независимо
от порядка тестов. Тесты fail/slow используют отдельные даты, чтобы успешный
кэш не маскировал отказ календаря. Не запускайте тесты на рабочих данных.

## Безопасность

`.env` исключён из Git. Демонстрационные пароли предназначены только для
локального стенда. Если SECRET_KEY не задан, для локального запуска генерируется
временный ключ процесса; compose требует явный ключ. Для production нужны секреты из хранилища, Argon2id,
полноценный провайдер идентификации и ограничение доступа к заглушке.
