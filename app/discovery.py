import os
import html
import asyncio
import sqlite3
from urllib.parse import quote
from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

DB = os.getenv("DATABASE_PATH", "traffic_finder.db")
router = APIRouter()
sec = HTTPBasic()


def admin(c: HTTPBasicCredentials = Depends(sec)):
    import secrets
    password = os.getenv("ADMIN_PASSWORD", "")
    if not password:
        raise HTTPException(503, "Set ADMIN_PASSWORD in Render environment.")
    if c.username != "admin" or not secrets.compare_digest(c.password, password):
        raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
    return True


with sqlite3.connect(DB) as db:
    try:
        db.execute("ALTER TABLE groups ADD COLUMN posting_allowed INTEGER NOT NULL DEFAULT 0")
    except sqlite3.OperationalError:
        pass


def esc(value):
    return html.escape(str(value or ""), quote=True)


def telegram_configured():
    return bool(os.getenv("TG_API_ID") and os.getenv("TG_API_HASH") and os.getenv("TG_SESSION"))


async def search_public_groups(query: str, limit: int = 30):
    if not telegram_configured():
        raise HTTPException(
            status_code=503,
            detail="Telegram API is not connected. Configure TG_API_ID, TG_API_HASH and TG_SESSION in Render Environment."
        )
    try:
        from telethon import TelegramClient, functions
        from telethon.sessions import StringSession
        client = TelegramClient(
            StringSession(os.environ["TG_SESSION"]),
            int(os.environ["TG_API_ID"]),
            os.environ["TG_API_HASH"],
            timeout=15,
        )
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise HTTPException(status_code=503, detail="Telegram session is not authorized. Generate a new session and update TG_SESSION.")
            result = await client(functions.contacts.SearchRequest(q=query, limit=limit))
            found = []
            for item in result.chats:
                username = getattr(item, "username", None)
                title = getattr(item, "title", "") or ""
                if not username or not title:
                    continue
                found.append({
                    "title": title,
                    "username": username,
                    "link": "https://t.me/" + username,
                    "kind": "supergroup" if getattr(item, "megagroup", False) else "channel",
                    "members": getattr(item, "participants_count", None),
                })
            return found
        finally:
            await client.disconnect()
    except HTTPException:
        raise
    except Exception as exc:
        # Avoid exposing credentials or raw Telegram session data in the UI.
        raise HTTPException(status_code=502, detail=f"Telegram search failed: {type(exc).__name__}. Check API settings and try again.")


@router.get("/discover", response_class=HTMLResponse)
async def discover(q: str = "", local: str = "", error: str = ""):
    local_terms = [x for x in local.strip().split() if x][:8]
    with sqlite3.connect(DB) as db:
        if local_terms:
            cond = " AND ".join("(lower(title) LIKE ? OR lower(topic) LIKE ? OR lower(notes) LIKE ?)" for _ in local_terms)
            args = [v for term in local_terms for v in (f"%{term.lower()}%",) * 3]
            saved = db.execute(f"SELECT title,link,topic,posting_allowed FROM groups WHERE {cond} ORDER BY title", args).fetchall()
        else:
            saved = db.execute("SELECT title,link,topic,posting_allowed FROM groups ORDER BY title LIMIT 100",).fetchall()

    results = []
    search_error = error
    if q.strip():
        try:
            results = await search_public_groups(q.strip()[:100])
        except HTTPException as exc:
            search_error = str(exc.detail)

    saved_rows = "".join(
        f"<tr><td>{esc(title)}</td><td>{esc(topic)}</td><td><a target=_blank rel=noopener href='{esc(link)}'>{esc(link)}</a></td><td>{'Подтверждено' if allowed else 'Не подтверждено'}</td></tr>"
        for title, link, topic, allowed in saved
    ) or "<tr><td colspan=4>В каталоге пока нет чатов.</td></tr>"

    result_rows = ""
    for item in results:
        members = f"{item['members']} участников" if item["members"] is not None else item["kind"]
        result_rows += (
            "<tr>"
            f"<td>{esc(item['title'])}</td><td><a target=_blank rel=noopener href='{esc(item['link'])}'>@{esc(item['username'])}</a></td>"
            f"<td>{esc(members)}</td><td>"
            f"<form method=post action=/discover/import>"
            f"<input type=hidden name=title value='{esc(item['title'])}'>"
            f"<input type=hidden name=link value='{esc(item['link'])}'>"
            f"<input type=hidden name=topic value='{esc(q.strip())}'>"
            "<button>Добавить в каталог</button></form></td></tr>"
        )
    if not result_rows and q.strip() and not search_error:
        result_rows = "<tr><td colspan=4>Публичные группы по этому запросу не найдены.</td></tr>"
    if not q.strip():
        result_rows = "<tr><td colspan=4>Введи ключевые слова для поиска в Telegram.</td></tr>"

    status = (
        "<p class=ok>Telegram API подключён — доступен поиск публичных групп.</p>"
        if telegram_configured()
        else "<p class=warn>Для глобального поиска подключи Telegram API: TG_API_ID, TG_API_HASH и TG_SESSION в Render → Environment.</p>"
    )
    return HTMLResponse(f"""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Поиск чатов · TRAFFIC FINDER</title>
<style>
body{{background:#0b1020;color:#e8edf8;font:16px system-ui;max-width:1100px;margin:30px auto;padding:0 20px}}
section,form.panel{{background:#131d34;padding:20px;border-radius:14px;margin:16px 0}}
input{{box-sizing:border-box;padding:11px;margin:8px 0;background:#0b1428;color:white;border:1px solid #344765;border-radius:7px}}
input[type=text]{{width:min(100%,600px)}}button{{background:#3478e5;color:white;border:0;padding:11px 16px;border-radius:7px;cursor:pointer}}
a{{color:#80b7ff}}table{{width:100%;border-collapse:collapse}}td,th{{padding:10px;border-bottom:1px solid #344765;text-align:left;vertical-align:top}}
.ok{{color:#82d6a4}}.warn,.err{{color:#ffbd75}}.muted{{color:#9aa9c4}}.scroll{{overflow:auto}}
</style>
<h1>Автоматический поиск Telegram-групп</h1>
<p class=muted>Поиск публичных групп и каналов через Telegram API. Никакого автоматического вступления или отправки сообщений.</p>
{status}
{f"<p class=err>{esc(search_error)}</p>" if search_error else ""}
<form class=panel method=get action=/discover>
<label>Поиск в Telegram</label><br><input type=text name=q value="{esc(q)}" placeholder="заработок, криптовалюта, трейдинг..." required>
<button>Искать в Telegram</button>
</form>
<p>Популярные запросы: <a href="/discover?q=криптовалюта">Криптовалюта</a> · <a href="/discover?q=трейдинг">Трейдинг</a> · <a href="/discover?q=инвестиции">Инвестиции</a> · <a href="/discover?q=заработок">Заработок</a> · <a href="/discover?q=финансы">Финансы</a></p>
<section><h2>Результаты поиска ({len(results)})</h2><div class=scroll><table><tr><th>Название</th><th>Публичная ссылка</th><th>Размер</th><th>Действие</th></tr>{result_rows}</table></div></section>
<section><h2>Мой каталог ({len(saved)})</h2>
<form method=get action=/discover><label>Фильтр по сохранённым чатам</label><br><input type=text name=local value="{esc(local)}" placeholder="тема или название"><button>Фильтровать каталог</button></form>
<div class=scroll><table><tr><th>Название</th><th>Тематика</th><th>Ссылка</th><th>Разрешение на рекламу</th></tr>{saved_rows}</table></div>
<p class=muted>Добавление в каталог не даёт права публиковать рекламу. Разрешение администратора группы нужно подтвердить отдельно.</p></section>
<p><a href="/">На главную</a> · <a href="/scheduler">Планировщик</a></p></html>""")


@router.post("/discover/import")
def import_group(title: str = Form(...), link: str = Form(...), topic: str = Form(""), _: bool = Depends(admin)):
    with sqlite3.connect(DB) as db:
        exists = db.execute("SELECT id FROM groups WHERE link=?", (link.strip(),)).fetchone()
        if not exists:
            db.execute(
                "INSERT INTO groups(title,link,topic,notes,posting_allowed) VALUES(?,?,?,?,0)",
                (title.strip(), link.strip(), topic.strip(), "Найдено через автоматический поиск Telegram")
            )
            db.execute("INSERT INTO activity(action,details) VALUES(?,?)", ("Telegram-группа добавлена в каталог", title.strip()))
    return RedirectResponse("/discover", 303)


@router.post("/discover/add")
def add(title: str = Form(...), link: str = Form(""), topic: str = Form(""), notes: str = Form(""), posting_allowed: bool = Form(False), _: bool = Depends(admin)):
    with sqlite3.connect(DB) as db:
        db.execute(
            "INSERT INTO groups(title,link,topic,notes,posting_allowed) VALUES(?,?,?,?,?)",
            (title.strip(), link.strip(), topic.strip(), notes.strip(), int(posting_allowed))
        )
        db.execute("INSERT INTO activity(action,details) VALUES(?,?)", ("Чат добавлен в каталог", title.strip()))
    return RedirectResponse("/discover", 303)
