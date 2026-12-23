import os, sqlite3, secrets, html
from contextlib import contextmanager
from fastapi import FastAPI, Form, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.middleware.sessions import SessionMiddleware

DB = os.getenv("DATABASE_PATH", "traffic_finder.db")
app = FastAPI(title="TRAFFIC FINDER", version="1.0.0")
security = HTTPBasic()

def init_db():
    with sqlite3.connect(DB) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS contacts(id INTEGER PRIMARY KEY, name TEXT NOT NULL, username TEXT DEFAULT '', notes TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS groups(id INTEGER PRIMARY KEY, title TEXT NOT NULL, link TEXT DEFAULT '', topic TEXT DEFAULT '', notes TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY, action TEXT NOT NULL, details TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
init_db()

def require_admin(credentials: HTTPBasicCredentials = Depends(security)):
    expected = os.getenv("ADMIN_PASSWORD", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Set ADMIN_PASSWORD in Render environment variables.")
    if not secrets.compare_digest(credentials.password, expected) or credentials.username != "admin":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, headers={"WWW-Authenticate":"Basic"})
    return True

def esc(x): return html.escape(str(x or ""), quote=True)
def page(title, body):
    return HTMLResponse(f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} · TRAFFIC FINDER</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#0b1020;color:#e8edf8;font:15px system-ui, sans-serif}}header{{padding:22px max(5vw,20px);background:#121a30;border-bottom:1px solid #263451;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}}header b{{font-size:20px;letter-spacing:1px}}nav{{display:flex;gap:16px;flex-wrap:wrap}}a{{color:#80b7ff;text-decoration:none}}main{{max-width:1100px;margin:32px auto;padding:0 20px}}.muted{{color:#9aa9c4}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px}}.card,form,.panel{{background:#131d34;border:1px solid #283957;border-radius:14px;padding:18px;margin:14px 0}}.num{{font-size:30px;font-weight:700}}input,textarea{{width:100%;padding:11px;margin:7px 0 14px;background:#0b1428;border:1px solid #344765;border-radius:8px;color:white}}button{{background:#3478e5;color:white;border:0;padding:11px 16px;border-radius:8px;cursor:pointer}}.danger{{background:#a63d50}}table{{width:100%;border-collapse:collapse}}td,th{{text-align:left;padding:11px;border-bottom:1px solid #283957;vertical-align:top}}.scroll{{overflow:auto}}.tag{{display:inline-block;padding:4px 9px;border-radius:20px;background:#203a61;color:#9bc7ff;font-size:12px}}footer{{color:#7585a0;text-align:center;padding:30px}}</style></head><body><header><b>TRAFFIC FINDER</b><nav><a href="/">Обзор</a><a href="/contacts">Контакты</a><a href="/groups">Сообщества</a><a href="/activity">История</a><a href="/settings">Настройки</a></nav></header><main><h1>{esc(title)}</h1>{body}</main><footer>TRAFFIC FINDER · локальная CRM-панель</footer></body></html>""")

@app.get("/health")
def health(): return {"status":"ok","app":"TRAFFIC FINDER","version":"1.0.0"}

@app.get("/", response_class=HTMLResponse)
def dashboard():
    with sqlite3.connect(DB) as c:
        contacts=c.execute("select count(*) from contacts").fetchone()[0]
        groups=c.execute("select count(*) from groups").fetchone()[0]
        events=c.execute("select count(*) from activity").fetchone()[0]
        recent=c.execute("select action,details,created_at from activity order by id desc limit 6").fetchall()
    rows="".join(f"<tr><td>{esc(a)}</td><td>{esc(d)}</td><td>{esc(t)}</td></tr>" for a,d,t in recent) or "<tr><td colspan=3 class=muted>Пока нет событий</td></tr>"
    return page("Панель управления",f"""<p class=muted>Управление каталогом сообществ и CRM-контактами.</p><div class=grid><div class=card><div class=muted>Контакты</div><div class=num>{contacts}</div></div><div class=card><div class=muted>Сообщества</div><div class=num>{groups}</div></div><div class=card><div class=muted>События</div><div class=num>{events}</div></div></div><section class=card><h2>Последняя активность</h2><div class=scroll><table><tr><th>Действие</th><th>Детали</th><th>Дата</th></tr>{rows}</table></div></section><section class=card><h2>Telegram</h2><span class=tag>Подключение не настроено</span><p class=muted>Авторизация Telethon и проверка прав публикации должны быть настроены отдельно. Эта версия не отправляет сообщения и не выполняет массовые рассылки.</p></section>""")

@app.get("/contacts", response_class=HTMLResponse)
def contacts():
    with sqlite3.connect(DB) as c: data=c.execute("select id,name,username,notes,created_at from contacts order by id desc").fetchall()
    rows="".join(f"<tr><td>{i}</td><td>{esc(n)}</td><td>{esc(u)}</td><td>{esc(note)}</td><td><form method=post action=/contacts/{i}/delete><button class=danger>Удалить</button></form></td></tr>" for i,n,u,note,_ in data) or "<tr><td colspan=5 class=muted>Контактов пока нет</td></tr>"
    return page("CRM · Контакты",f"""<form method=post action=/contacts><h2>Добавить контакт</h2><label>Имя</label><input name=name required maxlength=120><label>Telegram username (необязательно)</label><input name=username maxlength=100><label>Заметки</label><textarea name=notes rows=3 maxlength=2000></textarea><button>Сохранить контакт</button></form><div class=panel><div class=scroll><table><tr><th>ID</th><th>Имя</th><th>Username</th><th>Заметки</th><th></th></tr>{rows}</table></div></div>""")

@app.post("/contacts")
def add_contact(name:str=Form(...), username:str=Form(""), notes:str=Form(""), _:bool=Depends(require_admin)):
    with sqlite3.connect(DB) as c:
        c.execute("insert into contacts(name,username,notes) values(?,?,?)",(name.strip(),username.strip().lstrip("@"),notes.strip()))
        c.execute("insert into activity(action,details) values(?,?)",("Контакт добавлен",name.strip()))
    return RedirectResponse("/contacts",303)

@app.post("/contacts/{item_id}/delete")
def delete_contact(item_id:int, _:bool=Depends(require_admin)):
    with sqlite3.connect(DB) as c:
        c.execute("delete from contacts where id=?",(item_id,))
        c.execute("insert into activity(action,details) values(?,?)",("Контакт удалён",str(item_id)))
    return RedirectResponse("/contacts",303)

@app.get("/groups", response_class=HTMLResponse)
def groups():
    with sqlite3.connect(DB) as c: data=c.execute("select id,title,link,topic,notes from groups order by id desc").fetchall()
    rows="".join(f"<tr><td>{i}</td><td>{esc(t)}</td><td><a href='{esc(l)}' target=_blank rel=noopener>{esc(l)}</a></td><td>{esc(topic)}</td><td>{esc(note)}</td><td><form method=post action=/groups/{i}/delete><button class=danger>Удалить</button></form></td></tr>" for i,t,l,topic,note in data) or "<tr><td colspan=6 class=muted>Добавьте первое сообщество</td></tr>"
    return page("Каталог сообществ",f"""<form method=post action=/groups><h2>Добавить сообщество</h2><label>Название</label><input name=title required maxlength=160><label>Ссылка</label><input name=link placeholder=https://t.me/... maxlength=300><label>Тематика</label><input name=topic maxlength=120><label>Заметки</label><textarea name=notes rows=2 maxlength=2000></textarea><button>Добавить</button></form><div class=panel><div class=scroll><table><tr><th>ID</th><th>Название</th><th>Ссылка</th><th>Тематика</th><th>Заметки</th><th></th></tr>{rows}</table></div></div>""")

@app.post("/groups")
def add_group(title:str=Form(...), link:str=Form(""), topic:str=Form(""), notes:str=Form(""), _:bool=Depends(require_admin)):
    with sqlite3.connect(DB) as c:
        c.execute("insert into groups(title,link,topic,notes) values(?,?,?,?)",(title.strip(),link.strip(),topic.strip(),notes.strip()))
        c.execute("insert into activity(action,details) values(?,?)",("Сообщество добавлено",title.strip()))
    return RedirectResponse("/groups",303)

@app.post("/groups/{item_id}/delete")
def delete_group(item_id:int, _:bool=Depends(require_admin)):
    with sqlite3.connect(DB) as c:
        c.execute("delete from groups where id=?",(item_id,))
        c.execute("insert into activity(action,details) values(?,?)",("Сообщество удалено",str(item_id)))
    return RedirectResponse("/groups",303)

@app.get("/activity", response_class=HTMLResponse)
def activity():
    with sqlite3.connect(DB) as c: data=c.execute("select action,details,created_at from activity order by id desc limit 100").fetchall()
    rows="".join(f"<tr><td>{esc(a)}</td><td>{esc(d)}</td><td>{esc(t)}</td></tr>" for a,d,t in data) or "<tr><td colspan=3 class=muted>История пуста</td></tr>"
    return page("История действий",f"<div class=panel><div class=scroll><table><tr><th>Действие</th><th>Детали</th><th>Дата</th></tr>{rows}</table></div></div>")

@app.get("/settings", response_class=HTMLResponse)
def settings():
    configured=bool(os.getenv("ADMIN_PASSWORD"))
    return page("Настройки",f"""<div class=card><h2>Безопасность</h2><p>Администратор: <b>admin</b></p><p>Пароль: {'<span class=tag>задан</span>' if configured else '<span class=tag>не задан</span>'}</p><p class=muted>Для изменения задайте ADMIN_PASSWORD в Render → Environment. Все операции изменения данных защищены HTTP Basic.</p></div><div class=card><h2>Хранение данных</h2><p class=muted>Сейчас используется SQLite. На бесплатном Render файловая система временная: данные могут исчезнуть при перезапуске или новом деплое. Для постоянного хранения нужна внешняя база данных или постоянный диск.</p></div><div class=card><h2>Telegram</h2><p class=muted>Для безопасного подключения нужны Telegram API ID и API Hash, затем отдельная реализация авторизации и защищённого хранения Telethon-сессии. Не вводите API-ключи в публичные поля этой панели.</p></div>""")

@app.exception_handler(404)
async def not_found(request, exc): return page("Не найдено","<p>Такой страницы нет. <a href='/'>На главную</a></p>")
