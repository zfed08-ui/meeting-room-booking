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

- `src/main.py` — HTTP-слой, lifespan, обработчики ошибок.
- `src/services.py` — бизнес-сценарии и границы транзакций.
- `src/models.py` — SQLAlchemy модели и индексы.
- `src/calendar.py` — асинхронный клиент производственного календаря.
- `alembic/` — миграции, включая PostgreSQL exclusion constraint.
- `tests/acceptance/` — неизменённые приёмочные тесты из комплекта.

## Конкурентность

Непересечение обеспечивается `EXCLUDE USING gist` на `resource_id` и полуоткрытом `tstzrange`. Ограничение частичное: `pending` и `confirmed` занимают слот, `cancelled` — нет. Проверка в сервисе нужна для понятной ошибки, но последняя линия защиты — PostgreSQL.

## Расширение: лист ожидания

`POST /api/v1/waitlist` принимает ресурс и временной интервал. В очередь можно встать только если интервал занят; повторная активная запись того же пользователя на тот же слот возвращает `409 WAITLIST_DUPLICATE`. Состояние хранится в отдельной таблице и добавлено отдельной миграцией.

## Безопасность

`.env` исключён из Git, используйте `.env.example` как шаблон. Демонстрационные пароли предназначены только для локального стенда. Перед публикацией/развёртыванием смените `SECRET_KEY` и пароли, используйте Argon2id и полноценный провайдер идентификации.
