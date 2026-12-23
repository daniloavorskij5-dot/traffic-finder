import os
import time
import html
import asyncio
from urllib.parse import quote
from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
import secrets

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
    return HTMLResponse(f"""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)} · TRAFFIC FINDER</title>
<style>
body{{background:#0b1020;color:#e8edf8;font:16px system-ui;max-width:850px;margin:35px auto;padding:0 20px}}
.card{{background:#131d34;border:1px solid #283957;padding:22px;border-radius:14px;margin:18px 0}}
input,textarea{{box-sizing:border-box;width:100%;padding:12px;margin:8px 0 16px;background:#0b1428;color:white;border:1px solid #344765;border-radius:8px}}
button{{background:#3478e5;color:white;border:0;padding:12px 18px;border-radius:8px;cursor:pointer}}
a{{color:#80b7ff}}.muted{{color:#9aa9c4}}.warn{{color:#ffbd75}}.ok{{color:#82d6a4}}
</style><h1>Подключение Telegram</h1>{body}<p><a href="/">На главную</a></p></html>""")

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
        raise HTTPException(503, "TG_API_ID and TG_API_HASH must be configured in Render.")
    phone = phone.strip()
    if not phone.startswith("+") or len(phone) < 8:
        raise HTTPException(400, "Введите номер в международном формате, например +380...")
    try:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        client = TelegramClient(StringSession(), int(api_id), api_hash, timeout=20)
        await client.connect()
        sent = await client.send_code_request(phone)
        key = secrets.token_urlsafe(24)
        _pending[key] = {"client": client, "phone": phone, "phone_code_hash": sent.phone_code_hash, "created": time.time()}
        for old_key, item in list(_pending.items()):
            if time.time() - item["created"] > 600:
                try: await item["client"].disconnect()
                except Exception: pass
                _pending.pop(old_key, None)
        return layout("Подтверждение Telegram", f"""
        <section class="card"><p class="ok">Код отправлен в Telegram.</p>
        <form method="post" action="/telegram/verify">
          <input type="hidden" name="token" value="{key}">
          <label>Код подтверждения</label><input name="code" required autocomplete="one-time-code">
          <label>Пароль двухэтапной аутентификации (если включён)</label><input name="password" type="password" autocomplete="current-password">
          <button type="submit">Подтвердить и создать сессию</button>
        </form><p class="muted">Код не отправляй в этот чат. Незавершённая авторизация автоматически истечёт через 10 минут.</p></section>""")
    except Exception as exc:
        # Telegram FloodWait is a server-side rate limit; surface the retry delay.
        try:
            from telethon.errors import FloodWaitError
            if isinstance(exc, FloodWaitError):
                wait_seconds = int(getattr(exc, "seconds", 0) or 0)
                minutes = max(1, (wait_seconds + 59) // 60)
                raise HTTPException(
                    429,
                    f"Telegram временно ограничил отправку кодов. Подожди примерно {minutes} мин. и попробуй один раз. Не нажимай кнопку повторно."
                )
        except ImportError:
            pass
        raise HTTPException(502, f"Не удалось запросить код ({type(exc).__name__}). Проверь номер и Telegram API настройки.")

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
