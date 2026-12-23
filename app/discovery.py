import os, sqlite3, html
from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
DB=os.getenv("DATABASE_PATH","traffic_finder.db")
router=APIRouter()
sec=HTTPBasic()
def admin(c:HTTPBasicCredentials=Depends(sec)):
    import secrets
    p=os.getenv("ADMIN_PASSWORD","")
    if not p: raise HTTPException(503,"Set ADMIN_PASSWORD in Render environment.")
    if c.username!="admin" or not secrets.compare_digest(c.password,p): raise HTTPException(401,headers={"WWW-Authenticate":"Basic"})
    return True
with sqlite3.connect(DB) as db:
    try: db.execute("ALTER TABLE groups ADD COLUMN posting_allowed INTEGER NOT NULL DEFAULT 0")
    except sqlite3.OperationalError: pass
def e(x): return html.escape(str(x or ""),quote=True)
@router.get("/discover",response_class=HTMLResponse)
def discover(q:str=""):
    terms=[x for x in q.strip().split() if x][:8]
    with sqlite3.connect(DB) as db:
        if terms:
            cond=" AND ".join("(lower(title) LIKE ? OR lower(topic) LIKE ? OR lower(notes) LIKE ?)" for _ in terms)
            args=[v for t in terms for v in (f"%{t.lower()}%",)*3]
            data=db.execute(f"SELECT title,link,topic,posting_allowed FROM groups WHERE {cond} ORDER BY title",args).fetchall()
        else: data=db.execute("SELECT title,link,topic,posting_allowed FROM groups ORDER BY title").fetchall()
    rows="".join(f"<tr><td>{e(t)}</td><td>{e(topic)}</td><td>{e(link)}</td><td>{'Подтверждено' if ok else 'Не подтверждено'}</td></tr>" for t,link,topic,ok in data) or "<tr><td colspan=4>Чатов пока нет — добавьте их в форму ниже.</td></tr>"
    return HTMLResponse(f"""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Поиск чатов · TRAFFIC FINDER</title><style>body{{background:#0b1020;color:#e8edf8;font:16px system-ui;max-width:1000px;margin:30px auto;padding:0 20px}}section,form{{background:#131d34;padding:20px;border-radius:14px;margin:16px 0}}input,textarea{{display:block;width:100%;box-sizing:border-box;padding:10px;margin:8px 0 15px;background:#0b1428;color:white;border:1px solid #344765}}input[type=checkbox]{{display:inline;width:auto}}button{{background:#3478e5;color:white;border:0;padding:12px 18px}}a{{color:#80b7ff}}table{{width:100%}}td,th{{padding:9px;border-bottom:1px solid #344765;text-align:left}}</style><h1>Поиск тематических Telegram-чатов</h1><p>Поиск идёт по вашему каталогу, а не по всему Telegram. Глобальный поиск требует подключения Telegram API.</p><form method=get><input name=q value="{e(q)}" placeholder="криптовалюта, трейдинг, инвестиции, заработок"><button>Искать</button></form><p>Быстрые темы: <a href="/discover?q=криптовалюта">Криптовалюта</a> · <a href="/discover?q=трейдинг">Трейдинг</a> · <a href="/discover?q=инвестиции">Инвестиции</a> · <a href="/discover?q=заработок">Заработок</a> · <a href="/discover?q=финансы">Финансы</a></p><section><h2>Добавить чат в свой каталог</h2><form method=post action=/discover/add>Название<input name=title required maxlength=160>Ссылка<input name=link placeholder="https://t.me/..." maxlength=300>Тематика<input name=topic placeholder="Криптовалюта / трейдинг">Заметки<textarea name=notes maxlength=2000></textarea><label><input type=checkbox name=posting_allowed value=true> Есть разрешение администратора на рекламные публикации</label><button>Добавить чат</button></form></section><section><h2>Результаты ({len(data)})</h2><table><tr><th>Чат</th><th>Ссылка</th><th>Тематика</th><th>Право публикации</th></tr>{rows}</table></section><p><a href="/">На главную</a> · <a href="/scheduler">Планировщик</a></p></html>""")
@router.post("/discover/add")
def add(title:str=Form(...),link:str=Form(""),topic:str=Form(""),notes:str=Form(""),posting_allowed:bool=Form(False),_:bool=Depends(admin)):
    with sqlite3.connect(DB) as db:
        db.execute("INSERT INTO groups(title,link,topic,notes,posting_allowed) VALUES(?,?,?,?,?)",(title.strip(),link.strip(),topic.strip(),notes.strip(),int(posting_allowed)))
        db.execute("INSERT INTO activity(action,details) VALUES(?,?)",("Чат добавлен из поиска",title.strip()))
    return RedirectResponse("/discover",303)
