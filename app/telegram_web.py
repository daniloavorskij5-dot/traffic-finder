import os
import time
import html
import asyncio
from urllib.parse import quote
from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
import secrets
import logging
logger = logging.getLogger(__name__)
from app.ui import page as render_page

router = APIRouter()
security = HTTPBasic()
_pending = {}

def require_admin(c: HTTPBasicCredentials = Depends(security)):
    expected = os.getenv("ADMIN_PASSWORD", "")
    if not expected:
        raise HTTPException(503, "Set ADMIN_PASSWORD in Render Environment first.")
    if c.username != "admin" or not secrets.compare_digest(c.password, expected):
        raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
    return True

def layout(title, body):
    return render_page(title, body, "/telegram/connect")

@router.get("/telegram/connect", response_class=HTMLResponse)
def connect_page(_: bool = Depends(require_admin)):
    if not (os.getenv("TG_API_ID") and os.getenv("TG_API_HASH")):
        return layout("Подключение Telegram", """
        <section class="card"><p class="warn">Не заданы TG_API_ID и TG_API_HASH.</p>
        <p>Сначала добавь эти две переменные в <a href="https://dashboard.render.com/web/srv-dcm35v95efls73f1e04g/env">Render Environment</a>.
        Не вставляй API Hash в обычные поля сайта и не отправляй его в чат.</p></section>""")
    return layout("Подключение Telegram", """
    <section class="card"><h2>Шаг 1. Запросить код</h2>
    <p class="muted">API ID и API Hash будут прочитаны из защищённых переменных Render.</p>
    <form method="post" action="/telegram/send-code">
      <label>Номер телефона Telegram с кодом страны</label>
      <input name="phone" type="tel" placeholder="+380..." required autocomplete="tel">
      <button type="submit">Отправить код Telegram</button>
    </form></section>
    <section class="card"><p class="muted">После отправки кода появится форма для подтверждения. Код и пароль 2FA вводятся только здесь. После входа сайт покажет одноразовую StringSession — её нужно сохранить в Render как TG_SESSION.</p></section>""")

@router.post("/telegram/send-code", response_class=HTMLResponse)
async def send_code(phone: str = Form(...), _: bool = Depends(require_admin)):
    api_id, api_hash = os.getenv("TG_API_ID"), os.getenv("TG_API_HASH")
    if not api_id or not api_hash:
        return layout("Подключение Telegram", '<section class="card"><p class="warn">В Render не заданы TG_API_ID и TG_API_HASH.</p></section>')
    phone = phone.strip()
    if not phone.startswith("+") or len(phone) < 8:
        return layout("Подключение Telegram", '<section class="card"><p class="warn">Укажи номер в международном формате, например +380...</p><a href="/telegram/connect">Назад</a></section>')
    client = None
    try:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        client = TelegramClient(StringSession(), int(api_id), api_hash, timeout=20, request_retries=1, connection_retries=1)
        await client.connect()
        if not await client.is_connected():
            raise RuntimeError("Telegram connection did not establish")
        sent = await client.send_code_request(phone)
        key = secrets.token_urlsafe(24)
        _pending[key] = {"client": client, "phone": phone, "phone_code_hash": sent.phone_code_hash, "created": time.time()}
        for old_key, item in list(_pending.items()):
            if time.time() - item["created"] > 600:
                try:
                    await item["client"].disconnect()
                except Exception:
                    pass
                _pending.pop(old_key, None)
        return layout("Подтверждение Telegram", f"""
        <section class="card"><p class="tag ok">Код запрошен</p>
        <p class="muted">Проверь Telegram на телефоне и активные сеансы. Код может прийти в приложение Telegram, а не SMS.</p>
        <form method="post" action="/telegram/verify">
          <input type="hidden" name="token" value="{key}">
          <label>Код подтверждения</label><input name="code" required autocomplete="one-time-code">
          <label>Пароль двухэтапной аутентификации (если включён)</label><input name="password" type="password" autocomplete="current-password">
          <button type="submit">Подтвердить и подключить</button>
        </form><p class="muted">Форма действует 10 минут. Не пересылай код никому.</p></section>""")
    except Exception as exc:
        logger.exception("Telegram send-code request failed (%s)", type(exc).__name__)
        if client:
            try:
                await client.disconnect()
            except Exception:
                logger.exception("Telegram client disconnect failed")
        try:
            from telethon.errors import FloodWaitError
            if isinstance(exc, FloodWaitError):
                seconds = int(getattr(exc, "seconds", 0) or 0)
                minutes = max(1, (seconds + 59) // 60)
                return layout("Telegram временно ограничил запросы", f"""
                <section class="card"><p class="tag warn">FloodWait</p>
                <h2>Нужно подождать</h2>
                <p>Telegram временно ограничил запрос кодов. Подожди примерно <b>{minutes} минут</b>, не нажимай кнопку повторно.</p>
                <p class="muted">Это ограничение Telegram, приложение не может его обойти.</p>
                <a class="btn secondary" href="/telegram/connect">Вернуться позже</a></section>""")
        except ImportError:
            pass
        return layout("Не удалось запросить код", f"""
        <section class="card"><p class="tag warn">Ошибка подключения</p>
        <p>Telegram вернул ошибку: <b>{html.escape(type(exc).__name__)}</b>.</p>
        <p class="muted">Техническая причина: {html.escape(str(exc)[:220]) or "подробности доступны в журнале сервера"}.</p>
        <p class="muted">Проверь формат TG_API_ID и TG_API_HASH в Render. Не повторяй запрос много раз подряд.</p>
        <a class="btn secondary" href="/telegram/connect">Назад</a></section>""")

@router.post("/telegram/verify", response_class=HTMLResponse)
async def verify(token: str = Form(...), code: str = Form(...), password: str = Form(""), _: bool = Depends(require_admin)):
    item = _pending.get(token)
    if not item or time.time() - item["created"] > 600:
        raise HTTPException(410, "Срок подтверждения истёк. Откройте подключение и запросите новый код.")
    client = item["client"]
    try:
        from telethon.errors import SessionPasswordNeededError
        try:
            await client.sign_in(phone=item["phone"], code=code.strip(), phone_code_hash=item["phone_code_hash"])
        except SessionPasswordNeededError:
            if not password:
                return layout("Нужен пароль 2FA", f"""
                <section class="card"><p class="warn">Telegram запросил пароль двухэтапной аутентификации.</p>
                <form method="post" action="/telegram/verify">
                  <input type="hidden" name="token" value="{token}">
                  <input type="hidden" name="code" value="{html.escape(code, quote=True)}">
                  <label>Пароль 2FA</label><input name="password" type="password" required autofocus>
                  <button>Подтвердить вход</button>
                </form></section>""")
            await client.sign_in(password=password)
        if not await client.is_user_authorized():
            raise HTTPException(401, "Telegram не подтвердил авторизацию.")
        session = client.session.save()
        me = await client.get_me()
        identity = html.escape((getattr(me, "first_name", "") or "Telegram user"))
        _pending.pop(token, None)
        await client.disconnect()
        return layout("Telegram подключён", f"""
        <section class="card"><p class="ok">Авторизация успешна: {identity}.</p>
        <h2>Сохраните сессию</h2>
        <p class="warn">Это секретный ключ доступа к аккаунту. Не отправляйте его никому и не добавляйте в GitHub.</p>
        <textarea id="session" rows="5" readonly>{html.escape(session)}</textarea>
        <button type="button" onclick="navigator.clipboard.writeText(document.getElementById('session').value)">Скопировать StringSession</button>
        <h3>Последний шаг</h3><ol>
        <li>Откройте <a href="https://dashboard.render.com/web/srv-dcm35v95efls73f1e04g/env">Render Environment</a>.</li>
        <li>Добавьте или обновите переменную <b>TG_SESSION</b>.</li>
        <li>Сохраните изменения и дождитесь нового деплоя.</li>
        </ol><p class="muted">Сессия показывается только в этом ответе. Если потеряете её, повторите подключение.</p></section>""")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Не удалось подтвердить вход ({type(exc).__name__}). Проверьте код/пароль и попробуйте снова.")
    finally:
        if token in _pending and time.time() - _pending[token]["created"] > 600:
            try: await client.disconnect()
            except Exception: pass
            _pending.pop(token, None)
