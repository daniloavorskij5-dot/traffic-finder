# TRAFFIC FINDER

Веб-панель CRM для работы со своими Telegram-диалогами через Telegram API и Telethon.

## Возможности
- подключение собственного Telegram-аккаунта по коду и паролю 2FA;
- синхронизация списка групп и каналов, поиск и избранное;
- локальная CRM-карточка контактов;
- ручная публикация в сообществах с повторной проверкой прав;
- история публикаций.

Приложение не предназначено для спама и массовых рассылок незнакомым пользователям.

## Локальный запуск
Требуется Python 3.11+.

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Скопируйте `.env.example` в `.env` и задайте секреты и Telegram API credentials. Получить API ID/hash можно на https://my.telegram.org.

Сгенерировать Fernet-ключ:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Хэш пароля администратора:
```bash
python -c "from passlib.hash import bcrypt; print(bcrypt.hash('your-strong-password'))"
```

## Render
В репозитории предусмотрен `render.yaml`. При создании Blueprint задайте `FERNET_KEY` (валидный ключ из команды выше), `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` и `ADMIN_PASSWORD_HASH`. `SECRET_KEY` генерируется хостингом автоматически.

**Важно:** не меняйте и не теряйте `FERNET_KEY`: без него сохранённая Telegram-сессия не расшифруется. Не коммитьте `.env`, сессии Telegram, API hash и пароли.

Перед публичным production-использованием требуется отдельная проверка безопасности, включая CSRF-защиту и ограничение попыток входа. Проверьте актуальную стоимость планов Render перед созданием ресурсов.


## Автоматический поиск публичных Telegram-групп

Страница `/discover` умеет искать публичные группы и каналы через Telegram API. Поиск выполняется от имени подключённого пользовательского аккаунта. Бот-токен для глобального поиска не подходит.

1. Создайте Telegram API credentials на https://my.telegram.org.
2. На своём компьютере установите зависимости: `pip install -r requirements.txt`.
3. Запустите `python scripts/create_telegram_session.py`, введите API ID, API HASH, номер телефона, код Telegram и пароль 2FA (если включён).
4. Скопируйте выведенную строку сессии в Render Environment как `TG_SESSION`.
5. Добавьте в Render Environment переменные `TG_API_ID` и `TG_API_HASH`, затем выполните redeploy.
6. Откройте `https://traffic-finder.onrender.com/discover` и ищите по ключевым словам.

Сессия даёт доступ к вашему Telegram-аккаунту: храните `TG_SESSION` как пароль, не отправляйте её в чат и не добавляйте в GitHub. Если сессия скомпрометирована, завершите её в настройках Telegram.

Поиск возвращает публичные сообщества, доступные Telegram API. Он не гарантирует полноту каталога, не вступает в группы и не публикует сообщения. Импортированные сообщества по умолчанию имеют `posting_allowed=0`; рекламные публикации допустимы только после отдельного подтверждения разрешения администратором.
