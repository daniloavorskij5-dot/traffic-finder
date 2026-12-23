import os
import re
import html
import sqlite3
import secrets
import string
from contextlib import contextmanager
from urllib.parse import quote
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from app.ui import page as render_page

DB = os.getenv("DATABASE_PATH", "traffic_finder.db")
router = APIRouter()
security = HTTPBasic()

def admin(c: HTTPBasicCredentials = Depends(security)):
    expected = os.getenv("ADMIN_PASSWORD", "")
    if not expected:
        raise HTTPException(503, "Set ADMIN_PASSWORD in Render Environment.")
    if c.username != "admin" or not secrets.compare_digest(c.password, expected):
        raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
    return True

def esc(value):
    return html.escape(str(value or ""), quote=True)

@contextmanager
def db():
    conn = sqlite3.connect(DB, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS lead_settings(id INTEGER PRIMARY KEY CHECK(id=1), telegram_username TEXT NOT NULL DEFAULT '');
        INSERT OR IGNORE INTO lead_settings(id,telegram_username) VALUES(1,'');
        CREATE TABLE IF NOT EXISTS lead_campaigns(
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, offer TEXT NOT NULL,
          telegram_username TEXT NOT NULL, slug TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'active',
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS lead_clicks(
          id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id INTEGER NOT NULL,
          clicked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, user_agent TEXT DEFAULT '',
          FOREIGN KEY(campaign_id) REFERENCES lead_campaigns(id)
        );
        CREATE TABLE IF NOT EXISTS leads(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, username TEXT DEFAULT '',
          source TEXT DEFAULT '', campaign_id INTEGER, status TEXT NOT NULL DEFAULT 'new',
          notes TEXT DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          FOREIGN KEY(campaign_id) REFERENCES lead_campaigns(id)
        );
        CREATE INDEX IF NOT EXISTS idx_lead_clicks_campaign ON lead_clicks(campaign_id);
        CREATE INDEX IF NOT EXISTS idx_leads_created ON leads(created_at);
        """)
init()

def slug(n=9):
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))

@router.get("/leads", response_class=HTMLResponse)
def leads_home(_: bool = Depends(admin)):
    with db() as c:
        settings = c.execute("SELECT telegram_username FROM lead_settings WHERE id=1").fetchone()
        campaigns = c.execute("""SELECT c.id,c.title,c.slug,c.status,c.created_at,
          (SELECT count(*) FROM lead_clicks k WHERE k.campaign_id=c.id) clicks,
          (SELECT count(*) FROM leads l WHERE l.campaign_id=c.id) leads
          FROM lead_campaigns c ORDER BY c.id DESC""").fetchall()
        total_leads = c.execute("SELECT count(*) FROM leads").fetchone()[0]
        total_clicks = c.execute("SELECT count(*) FROM lead_clicks").fetchone()[0]
    username = settings["telegram_username"]
    rows = "".join(
      f"<tr><td>{esc(x['title'])}</td><td><a href='/go/{esc(x['slug'])}' target=_blank>Открыть ссылку</a></td><td>{x['clicks']}</td><td>{x['leads']}</td><td><span class=tag>{esc(x['status'])}</span></td><td><button class=secondary type=button onclick=\"navigator.clipboard.writeText(location.origin+'/go/{esc(x['slug'])}')\">Копировать</button></td></tr>"
      for x in campaigns
    ) or "<tr><td colspan=6>Кампаний пока нет — создай первую ниже.</td></tr>"
    body = f"""
    <p class=subheading>Ищи сообщества, размещай согласованные объявления и получай входящие обращения от людей, которые сами заинтересовались предложением.</p>
    <section class=grid>
      <article class="card stat"><div class=statlabel>Переходы по ссылкам</div><div class=statnum>{total_clicks}</div><div class=statfoot>Уникальные и повторные открытия</div></article>
      <article class="card stat"><div class=statlabel>Заявки в CRM</div><div class=statnum>{total_leads}</div><div class=statfoot>Добавленные обращения</div></article>
      <article class="card stat"><div class=statlabel>Рекламные кампании</div><div class=statnum>{len(campaigns)}</div><div class=statfoot>Ссылки для отслеживания источника</div></article>
      <article class="card stat"><div class=statlabel>Telegram</div><div class=statnum>{'Готов' if username else 'Не задан'}</div><div class=statfoot>{'@'+esc(username) if username else 'Укажи свой username ниже'}</div></article>
    </section>
    <section class=panel><h2>1. Настрой получение обращений</h2>
      <form method=post action=/leads/settings>
        <label>Твой Telegram username без @</label>
        <input name=telegram_username value="{esc(username)}" placeholder="например danilo_work" required pattern="[A-Za-z0-9_]+" maxlength=32>
        <button>Сохранить Telegram</button>
      </form>
      <p class=muted>Человек откроет личный чат с тобой и сам отправит сообщение. Приложение не читает личные сообщения и не отправляет их за тебя.</p>
    </section>
    <section class=panel><h2>2. Создать рекламное предложение</h2>
      <form method=post action=/leads/campaigns>
        <label>Название кампании / источник</label><input name=title required maxlength=120 placeholder="Подработка — Telegram группы">
        <label>Текст предложения</label><textarea name=offer rows=4 maxlength=1500 required placeholder="Ищешь дополнительный заработок? Предлагаю сотрудничество..."></textarea>
        <button>Создать кампанию и ссылку</button>
      </form>
    </section>
    <section class=panel><div class=sectionhead><h2>3. Ссылки и результаты</h2><a href=/leads/list>Открыть CRM заявок →</a></div>
      <div class=scroll><table><tr><th>Кампания</th><th>Ссылка</th><th>Переходы</th><th>Заявки</th><th>Статус</th><th></th></tr>{rows}</table></div>
    </section>
    <section class=panel><h2>Как искать площадки</h2>
      <p class=muted>Открывай каталоги, ищи тематические группы и связывайся с администраторами для согласования размещения. Результаты внешнего поиска не подменяются вымышленными данными.</p>
      <div class=actions>
        <a class="btn secondary" target=_blank rel=noopener href="https://tgstat.com/search">Поиск в TGStat</a>
        <a class="btn secondary" target=_blank rel=noopener href="https://telemetr.io/">Каталог Telemetr</a>
        <a class="btn secondary" target=_blank rel=noopener href="https://www.google.com/search?q=site%3At.me+%22%D0%BF%D0%BE%D0%B4%D1%80%D0%B0%D0%B1%D0%BE%D1%82%D0%BA%D0%B0%22">Поиск публичных Telegram-ссылок</a>
      </div>
    </section>
    """
    return render_page("Поиск исполнителей", body, "/leads")

@router.post("/leads/settings")
def save_settings(telegram_username: str = Form(...), _: bool = Depends(admin)):
    username = telegram_username.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
        raise HTTPException(400, "Укажи корректный Telegram username (5–32 символа).")
    with db() as c:
        c.execute("UPDATE lead_settings SET telegram_username=? WHERE id=1", (username,))
        c.execute("INSERT INTO activity(action,details) VALUES(?,?)", ("Telegram для заявок обновлён", "@"+username))
    return RedirectResponse("/leads", 303)

@router.post("/leads/campaigns")
def create_campaign(title: str = Form(...), offer: str = Form(...), _: bool = Depends(admin)):
    with db() as c:
        settings = c.execute("SELECT telegram_username FROM lead_settings WHERE id=1").fetchone()
        username = settings["telegram_username"]
        if not username:
            raise HTTPException(400, "Сначала укажи Telegram username.")
        code = slug()
        c.execute("INSERT INTO lead_campaigns(title,offer,telegram_username,slug) VALUES(?,?,?,?)",
                  (title.strip(), offer.strip(), username, code))
        cid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute("INSERT INTO activity(action,details) VALUES(?,?)", ("Кампания привлечения создана", title.strip()))
    return RedirectResponse("/leads", 303)

@router.get("/go/{code}")
def campaign_redirect(code: str, request: Request):
    with db() as c:
        campaign = c.execute("SELECT id,offer,telegram_username,status FROM lead_campaigns WHERE slug=?", (code,)).fetchone()
        if not campaign or campaign["status"] != "active":
            raise HTTPException(404, "Ссылка кампании не найдена или отключена.")
        c.execute("INSERT INTO lead_clicks(campaign_id,user_agent) VALUES(?,?)",
                  (campaign["id"], (request.headers.get("user-agent") or "")[:300]))
    message = "Здравствуйте! Интересует предложение: " + campaign["offer"][:700]
    text = quote(message)
    return RedirectResponse(f"https://t.me/{campaign['telegram_username']}?text={text}", 302)

@router.get("/leads/list", response_class=HTMLResponse)
def lead_list(_: bool = Depends(admin), q: str = ""):
    with db() as c:
        rows = c.execute("""SELECT l.id,l.name,l.username,l.source,l.status,l.notes,l.created_at,c.title
          FROM leads l LEFT JOIN lead_campaigns c ON c.id=l.campaign_id
          WHERE l.name LIKE ? OR l.username LIKE ? OR l.source LIKE ?
          ORDER BY l.id DESC LIMIT 300""", (f"%{q}%",f"%{q}%",f"%{q}%")).fetchall()
    statuses = ["new","contacted","interested","working","closed"]
    trs = "".join(f"<tr><td>{x['id']}</td><td>{esc(x['name'])}</td><td>{('@'+esc(x['username'])) if x['username'] else '—'}</td><td>{esc(x['title'] or x['source'])}</td><td>{esc(x['status'])}</td><td>{esc(x['notes'])}</td><td><a href=/leads/{x['id']}>Изменить</a></td></tr>" for x in rows) or "<tr><td colspan=7>Заявок пока нет.</td></tr>"
    body = f"""
    <p class=subheading>Добавляй людей, которые сами написали тебе в Telegram. Статусы помогают не терять обращения.</p>
    <section class=panel><h2>Добавить входящую заявку</h2>
      <form method=post action=/leads/list>
        <label>Имя / как представился</label><input name=name required maxlength=120>
        <label>Telegram username</label><input name=username maxlength=32 placeholder="@username">
        <label>Источник / кампания</label><input name=source maxlength=160 placeholder="Название группы или кампании">
        <label>Заметки</label><textarea name=notes rows=2 maxlength=1500></textarea>
        <button>Сохранить заявку</button>
      </form>
    </section>
    <section class=panel><form method=get><label>Поиск</label><input name=q value="{esc(q)}" placeholder="Имя, username или источник"><button class=secondary>Найти</button></form>
      <div class=scroll><table><tr><th>ID</th><th>Имя</th><th>Telegram</th><th>Источник</th><th>Статус</th><th>Заметки</th><th></th></tr>{trs}</table></div>
    </section>"""
    return render_page("Входящие заявки", body, "/leads")

@router.post("/leads/list")
def add_lead(name: str = Form(...), username: str = Form(""), source: str = Form(""), notes: str = Form(""), _: bool = Depends(admin)):
    username = username.strip().lstrip("@")
    with db() as c:
        c.execute("INSERT INTO leads(name,username,source,notes) VALUES(?,?,?,?)",
                  (name.strip(),username,source.strip(),notes.strip()))
        c.execute("INSERT INTO activity(action,details) VALUES(?,?)", ("Новая заявка добавлена", name.strip()))
    return RedirectResponse("/leads/list", 303)

@router.get("/leads/{lead_id}", response_class=HTMLResponse)
def edit_lead(lead_id: int, _: bool = Depends(admin)):
    with db() as c:
        lead = c.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not lead:
        raise HTTPException(404, "Заявка не найдена.")
    options = "".join(f"<option value='{s}' {'selected' if lead['status']==s else ''}>{label}</option>" for s,label in [("new","Новая"),("contacted","Связался"),("interested","Заинтересован"),("working","Сотрудничает"),("closed","Закрыта")])
    body = f"""<section class=panel><form method=post>
      <h2>{esc(lead['name'])}</h2><label>Статус</label><select name=status>{options}</select>
      <label>Telegram username</label><input name=username value="{esc(lead['username'])}">
      <label>Заметки</label><textarea name=notes rows=5>{esc(lead['notes'])}</textarea>
      <button>Сохранить</button></form><a href=/leads/list>← К списку заявок</a></section>"""
    return render_page("Карточка заявки", body, "/leads")

@router.post("/leads/{lead_id}")
def update_lead(lead_id: int, status: str = Form(...), username: str = Form(""), notes: str = Form(""), _: bool = Depends(admin)):
    if status not in {"new","contacted","interested","working","closed"}:
        raise HTTPException(400, "Недопустимый статус.")
    with db() as c:
        c.execute("UPDATE leads SET status=?,username=?,notes=? WHERE id=?", (status,username.strip().lstrip("@"),notes.strip(),lead_id))
        c.execute("INSERT INTO activity(action,details) VALUES(?,?)", ("Заявка обновлена", str(lead_id)))
    return RedirectResponse("/leads/list", 303)
