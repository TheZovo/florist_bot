# Bloom Flow Mini App

Telegram Mini App для магазина флористики с отдельным ботом для флористов. По функционалу проект повторяет исходный MVP: витрина, корзина, лояльность, бонусы, промокоды, история заказов, админка и управление статусами заказа из Telegram.

## Что внутри

### Клиентский контур
- Telegram-бот с inline-кнопкой открытия Mini App.
- Витрина букетов, растений и подарочных дополнений.
- Профиль с именем и телефоном из Telegram.
- Корзина, промокоды и списание бонусов.
- История заказов и текущие статусы.

### Контур флориста
- Отдельный Telegram-бот на втором токене.
- Авторизация через `/login <секрет>`.
- Очередь заказов и быстрый просмотр по номеру.
- Смена статусов заказа через inline-кнопки.

### Админка
- Управление категориями, товарами, форматами и дополнениями.
- Управление баннерами витрины.
- Настройка лояльности, бонусов и текстов ботов.
- Загрузка изображений через браузер.

## Стек
- Python 3.12
- FastAPI
- aiogram 3
- PostgreSQL
- SQLAlchemy async
- HTML/CSS/Vanilla JS
- Docker / Docker Compose

## Быстрый старт
1. Скопируйте `.env.example` в `.env`.
2. Заполните:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_FLORIST_BOT_TOKEN`
   - `PUBLIC_BASE_URL`
   - `SESSION_SECRET`
   - `FLORIST_SECRET`
3. Запустите `docker compose up -d --build`.
4. Проверьте health: [http://localhost:8000/health](http://localhost:8000/health)
5. Загруженные из админки изображения сохраняются в Docker volume `florist_uploads`.

## Основные переменные `.env`
- `DATABASE_URL=postgresql+asyncpg://florist:florist@db:5432/florist`
- `APP_TIMEZONE=Europe/Minsk`
- `TELEGRAM_BOT_TOKEN=...`
- `TELEGRAM_FLORIST_BOT_TOKEN=...`
- `PUBLIC_BASE_URL=https://your-domain.example`
- `TELEGRAM_MINIAPP_URL=`
Если пусто, Mini App будет доступен по `PUBLIC_BASE_URL/miniapp`.
- `FLORIST_CHAT_ID=`
Опционально, если нужен общий чат уведомлений.
- `FLORIST_SECRET=bloom-flow-florist-secret`
- `SESSION_SECRET=change-me-bloom-flow-session-secret`
- `DEBUG_ALLOW_FAKE_INITDATA=false`
- `AUTO_SEED=true`

## Совместимость
- Проект понимает и старые переменные `TELEGRAM_BARISTA_BOT_TOKEN`, `BARISTA_CHAT_ID`, `BARISTA_SECRET`, если они уже используются в существующем окружении.

## Как это работает

### Клиент
1. Пользователь открывает клиентского бота и нажимает кнопку запуска Mini App.
2. Приложение проходит Telegram-auth и создает сессию.
3. Пользователь заполняет имя, подтверждает телефон и собирает заказ.
4. После оформления получает обновления статуса прямо в Telegram.

### Флорист
1. Флорист открывает отдельного бота.
2. Выполняет `/login <секрет>`.
3. Получает новые заказы и управляет ими через inline-кнопки.
4. После выдачи заказа клиенту начисляются бонусы.

## Команды клиентского бота
- `/start`
- `/app`
- `/help`

## Команды флорист-бота
- `/start`
- `/login <секрет>`
- `/queue`
- `/order <номер>`
- `/today`
- `/logout`

## Отладка без Telegram
- Установите `DEBUG_ALLOW_FAKE_INITDATA=true`
- Откройте `http://localhost:8000/miniapp?debug_tg_id=123456`

## Что сидируется по умолчанию
- 3 точки самовывоза;
- категории каталога;
- баннеры витрины;
- букеты, композиции, растения и подарочные товары;
- промокоды `WELCOME10` и `BLOOM15`.
