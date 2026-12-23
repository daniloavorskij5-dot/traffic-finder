import os, sqlite3, secrets, html, asyncio
from datetime import datetime
from contextlib import contextmanager
from fastapi import FastAPI, Form, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.middleware.sessions import SessionMiddleware

DB = os.getenv("DATABASE_PATH", "traffic_finder.db")
app = FastAPI(title="TRAFFIC FINDER", version="1.1.0")
_scheduler_task = None

@app.on_event("startup")
async def start_background_scheduler():
    global _scheduler_task
    from app.scheduler_worker import scheduler_loop
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.create_task(scheduler_loop())

@app.on_event("shutdown")
async def stop_background_scheduler():
    global _scheduler_task
    if _scheduler_task and not _scheduler_task.done():
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except asyncio.CancelledError:
            pass
    _scheduler_task = None
security = HTTPBasic()

def init_db():
    with sqlite3.connect(DB) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS contacts(id INTEGER PRIMARY KEY, name TEXT NOT NULL, username TEXT DEFAULT '', notes TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS groups(id INTEGER PRIMARY KEY, title TEXT NOT NULL, link TEXT DEFAULT '', topic TEXT DEFAULT '', notes TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY, action TEXT NOT NULL, details TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS campaigns(id INTEGER PRIMARY KEY, title TEXT NOT NULL, message TEXT NOT NULL, link TEXT DEFAULT '', scheduled_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'scheduled', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS campaign_groups(campaign_id INTEGER NOT NULL, group_id INTEGER NOT NULL, PRIMARY KEY(campaign_id, group_id));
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
from app.ui import page as render_page

def page(title, body):
    active = {
        "Панель управления": "/", "CRM · Контакты": "/contacts",
        "Каталог сообществ": "/groups", "История действий": "/activity",
        "Настройки": "/settings", "Планировщик кампаний": "/campaigns"
    }.get(title, "")
    return render_page(title, body, active)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "app": "TRAFFIC FINDER",
        "version": "1.1.0",
        "telegram_api_configured": bool(os.getenv("TG_API_ID") and os.getenv("TG_API_HASH")),
        "telegram_session_configured": bool(os.getenv("TG_SESSION")),
        "scheduler_worker": bool(_scheduler_task and not _scheduler_task.done()),
    }

@app.get("/", response_class=HTMLResponse)
def dashboard():
    with sqlite3.connect(DB) as c:
        contacts=c.execute("select count(*) from contacts").fetchone()[0]
        groups=c.execute("select count(*) from groups").fetchone()[0]
        events=c.execute("select count(*) from activity").fetchone()[0]
        campaigns=c.execute("select count(*) from campaigns").fetchone()[0]
        recent=c.execute("select action,details,created_at from activity order by id desc limit 6").fetchall()
    tg_ready=bool(os.getenv("TG_API_ID") and os.getenv("TG_API_HASH") and os.getenv("TG_SESSION"))
    rows="".join(f"<tr><td>{esc(a)}</td><td>{esc(d)}</td><td>{esc(t)}</td></tr>" for a,d,t in recent)
    if not rows:
        rows="<tr><td colspan=3><div class=empty>Пока нет действий. Начни с поиска сообществ или подключения Telegram.</div></td></tr>"
    tg_tag='<span class="tag ok">Подключён</span>' if tg_ready else '<span class="tag warn">Требует настройки</span>'
    tg_text="Telegram-сессия и API credentials настроены." if tg_ready else "Подключи Telegram, чтобы включить поиск от своего аккаунта и синхронизацию."
    body=f"""
    <p class="subheading">Центр управления Telegram-сообществами, контактами и рекламными кампаниями.</p>
    <section class="grid">
      <article class="card stat"><div class="statlabel">Сообщества в каталоге</div><div class="statnum">{groups}</div><div class="statfoot">Сохранённые группы и каналы</div></article>
      <article class="card stat"><div class="statlabel">CRM-контакты</div><div class="statnum">{contacts}</div><div class="statfoot">Ваши рабочие контакты</div></article>
      <article class="card stat"><div class="statlabel">Кампании</div><div class="statnum">{campaigns}</div><div class="statfoot">Созданные кампании</div></article>
      <article class="card stat"><div class="statlabel">События</div><div class="statnum">{events}</div><div class="statfoot">Записи в журнале действий</div></article>
    </section>
    <div class="sectionhead"><h2>Быстрый запуск</h2><span class="muted">Основные действия</span></div>
    <section class="card"><div class="actions">
      <a class="btn" href="/discover">⌕ Найти сообщества</a>
      <a class="btn secondary" href="/campaigns">＋ Создать кампанию</a>
      <a class="btn secondary" href="/scheduler">◷ Открыть планировщик</a>
      <a class="btn ghost" href="/telegram/connect">↗ Подключить Telegram</a>
    </div></section>
    <div class="two">
      <section class="panel"><div class="sectionhead"><h2>Последняя активность</h2><a href="/activity">Вся история →</a></div><div class="scroll"><table><thead><tr><th>Действие</th><th>Детали</th><th>Дата</th></tr></thead><tbody>{rows}</tbody></table></div></section>
      <section class="panel"><div class="sectionhead"><h2>Подключение Telegram</h2>{tg_tag}</div><p class="muted">{tg_text}</p><p class="muted">Поиск и публикации доступны только в пределах возможностей аккаунта и подтверждённых прав.</p><a class="btn secondary" href="/telegram/connect">Открыть подключение →</a></section>
    </div>
    """
    return page("Панель управления",body)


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
    with sqlite3.connect(DB) as c:
        data=c.execute("select id,title,link,topic,notes,coalesce(posting_allowed,0) from groups order by id desc").fetchall()
    rows="".join(
        f"<tr><td>{i}</td><td>{esc(t)}</td><td><a href='{esc(l)}' target=_blank rel=noopener>{esc(l)}</a></td><td>{esc(topic)}</td><td>{esc(note)}</td><td>{'<span class=tag ok>Разрешено</span>' if allowed else '<span class=tag warn>Нет разрешения</span>'}<form method=post action=/groups/{i}/permission><button class=secondary>{'Снять разрешение' if allowed else 'Подтвердить разрешение'}</button></form></td><td><form method=post action=/groups/{i}/delete><button class=danger>Удалить</button></form></td></tr>"
        for i,t,l,topic,note,allowed in data
    ) or "<tr><td colspan=7 class=muted>Добавьте первое сообщество</td></tr>"
    return page("Каталог сообществ",f"""<p class=subheading>Разрешение подтверждай только после согласия администратора группы.</p><form class=panel method=post action=/groups><h2>Добавить сообщество</h2><label>Название</label><input name=title required maxlength=160><label>Ссылка</label><input name=link placeholder=https://t.me/... maxlength=300><label>Тематика</label><input name=topic maxlength=120><label>Заметки</label><textarea name=notes rows=2 maxlength=2000></textarea><button>Добавить</button></form><div class=panel><div class=scroll><table><tr><th>ID</th><th>Название</th><th>Ссылка</th><th>Тематика</th><th>Заметки</th><th>Разрешение</th><th></th></tr>{rows}</table></div></div>""")


@app.post("/groups")
def add_group(title:str=Form(...), link:str=Form(""), topic:str=Form(""), notes:str=Form(""), _:bool=Depends(require_admin)):
    with sqlite3.connect(DB) as c:
        c.execute("insert into groups(title,link,topic,notes) values(?,?,?,?)",(title.strip(),link.strip(),topic.strip(),notes.strip()))
        c.execute("insert into activity(action,details) values(?,?)",("Сообщество добавлено",title.strip()))
    return RedirectResponse("/groups",303)

@app.post("/groups/{item_id}/permission")
def toggle_group_permission(item_id:int, _:bool=Depends(require_admin)):
    with sqlite3.connect(DB) as c:
        row=c.execute("select coalesce(posting_allowed,0),title from groups where id=?",(item_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Сообщество не найдено.")
        new_value=0 if row[0] else 1
        c.execute("update groups set posting_allowed=? where id=?",(new_value,item_id))
        c.execute("insert into activity(action,details) values(?,?)",("Разрешение на публикацию подтверждено" if new_value else "Разрешение на публикацию снято",row[1]))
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


@app.get("/campaigns", response_class=HTMLResponse)
def campaigns():
    with sqlite3.connect(DB) as c:
        groups = c.execute("select id,title from groups order by title").fetchall()
        data = c.execute("""select c.id,c.title,c.scheduled_at,c.status,count(cg.group_id)
            from campaigns c left join campaign_groups cg on cg.campaign_id=c.id
            group by c.id order by c.scheduled_at asc""").fetchall()
    choices = "".join(
        f"<label style='display:flex;gap:9px;align-items:center;margin:8px 0'><input style='width:auto;margin:0' type=checkbox name=group_ids value='{i}'> {esc(title)}</label>"
        for i,title in groups
    ) or "<p class=muted>Сначала добавьте чаты в разделе «Сообщества».</p>"
    rows = "".join(
        f"<tr><td>#{i}</td><td>{esc(title)}</td><td>{esc(when)}</td><td><span class=tag>{esc(state)}</span></td><td>{count}</td><td>" +
        (f"<form method=post action='/campaigns/{i}/pause'><button class=danger>Пауза</button></form>" if state == "scheduled" else
         f"<form method=post action='/campaigns/{i}/resume'><button>Возобновить</button></form>" if state == "paused" else "") +
        f"</td></tr>" for i,title,when,state,count in data
    ) or "<tr><td colspan=6 class=muted>Кампаний пока нет.</td></tr>"
    return page("Планировщик кампаний", f"""
    <p class=muted>Создавайте рекламные публикации и распределяйте их по выбранным чатам. На этом этапе сохраняется расписание; отправка в Telegram будет включена после подключения и проверки аккаунта.</p>
    <form method=post action=/campaigns>
      <h2>Новая кампания</h2>
      <label>Название кампании</label><input name=title required maxlength=140 placeholder="Например, Реклама декабрь">
      <label>Текст публикации</label><textarea name=message required rows=5 maxlength=10000 placeholder="Текст рекламного поста"></textarea>
      <label>Ссылка (необязательно)</label><input name=link maxlength=1000 placeholder="https://...">
      <label>Дата и время</label><input type=datetime-local name=scheduled_at required>
      <h3>Выбрать чаты</h3><p class=muted>Можно выбрать несколько чатов, включая все нужные из каталога.</p>
      <div class=card style='max-height:280px;overflow:auto'>{choices}</div>
      <button>Сохранить кампанию</button>
    </form>
    <section class=card><h2>Кампании и расписание</h2><div class=scroll><table><tr><th>ID</th><th>Кампания</th><th>Запланировано</th><th>Статус</th><th>Чатов</th><th>Управление</th></tr>{rows}</table></div></section>
    """)

@app.post("/campaigns")
def create_campaign(title: str = Form(...), message: str = Form(...), link: str = Form(""), scheduled_at: str = Form(...), group_ids: list[int] = Form([]), _: bool = Depends(require_admin)):
    if not group_ids:
        raise HTTPException(status_code=400, detail="Выберите хотя бы один чат.")
    try:
        when = datetime.fromisoformat(scheduled_at)
    except ValueError:
        raise HTTPException(status_code=400, detail="Некорректная дата и время.")
    if when <= datetime.now():
        raise HTTPException(status_code=400, detail="Выберите время в будущем.")
    with sqlite3.connect(DB) as c:
        valid_ids = {row[0] for row in c.execute(
            f"select id from groups where id in ({','.join('?' for _ in group_ids)})", group_ids
        ).fetchall()}
        if not valid_ids:
            raise HTTPException(status_code=400, detail="Выбранные чаты не найдены.")
        cur = c.execute("insert into campaigns(title,message,link,scheduled_at,status) values(?,?,?,?,?)",
                        (title.strip(), message.strip(), link.strip(), when.isoformat(timespec="minutes"), "scheduled"))
        campaign_id = cur.lastrowid
        c.executemany("insert into campaign_groups(campaign_id,group_id) values(?,?)",
                      [(campaign_id, gid) for gid in sorted(valid_ids)])
        c.execute("insert into activity(action,details) values(?,?)", ("Кампания создана", f"{title.strip()} · {len(valid_ids)} чатов"))
    return RedirectResponse("/campaigns", 303)

@app.post("/campaigns/{campaign_id}/pause")
def pause_campaign(campaign_id: int, _: bool = Depends(require_admin)):
    with sqlite3.connect(DB) as c:
        c.execute("update campaigns set status='paused' where id=? and status='scheduled'", (campaign_id,))
        c.execute("insert into activity(action,details) values(?,?)", ("Кампания приостановлена", str(campaign_id)))
    return RedirectResponse("/campaigns", 303)

@app.post("/campaigns/{campaign_id}/resume")
def resume_campaign(campaign_id: int, _: bool = Depends(require_admin)):
    with sqlite3.connect(DB) as c:
        c.execute("update campaigns set status='scheduled' where id=? and status='paused'", (campaign_id,))
        c.execute("insert into activity(action,details) values(?,?)", ("Кампания возобновлена", str(campaign_id)))
    return RedirectResponse("/campaigns", 303)


from app.scheduler import router as scheduler_router
app.include_router(scheduler_router)


from app.discovery import router as discovery_router
app.include_router(discovery_router)


from app.telegram_web import router as telegram_web_router
app.include_router(telegram_web_router)
