import os, sqlite3, secrets, uuid
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, Form, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

DB=os.getenv('DATABASE_PATH','traffic_finder.db')
router=APIRouter()
security=HTTPBasic()
def admin(c: HTTPBasicCredentials=Depends(security)):
    p=os.getenv('ADMIN_PASSWORD','')
    if not p: raise HTTPException(503,'Set ADMIN_PASSWORD in Render environment.')
    if c.username!='admin' or not secrets.compare_digest(c.password,p): raise HTTPException(status_code=401,headers={'WWW-Authenticate':'Basic'})
    return True
with sqlite3.connect(DB) as db:
    db.execute('CREATE TABLE IF NOT EXISTS scheduled_posts(id INTEGER PRIMARY KEY AUTOINCREMENT,batch_id TEXT NOT NULL,group_id INTEGER NOT NULL,group_title TEXT NOT NULL,message TEXT NOT NULL,link TEXT DEFAULT \'\',scheduled_at TEXT NOT NULL,status TEXT NOT NULL DEFAULT \'queued\',created_at TEXT DEFAULT CURRENT_TIMESTAMP)')
def esc(x):
    import html
    return html.escape(str(x or ''),quote=True)
@router.get('/scheduler',response_class=HTMLResponse)
def page(_:bool=Depends(admin)):
    with sqlite3.connect(DB) as db:
        chats=db.execute('SELECT id,title FROM groups WHERE posting_allowed=1 ORDER BY title').fetchall()
        posts=db.execute('SELECT id,group_title,scheduled_at,status FROM scheduled_posts ORDER BY scheduled_at,id LIMIT 500').fetchall()
    opts=''.join(f"<label><input type=checkbox name=group_ids value='{i}'> {esc(t)}</label><br>" for i,t in chats) or 'Сначала добавьте чаты в разделе Сообщества.'
    rows=''.join(f'<tr><td>{i}</td><td>{esc(t)}</td><td>{esc(w)}</td><td>{esc(s)}</td></tr>' for i,t,w,s in posts) or '<tr><td colspan=4>Очередь пуста</td></tr>'
    return HTMLResponse(f"""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>TRAFFIC FINDER — очередь</title><style>body{{background:#0b1020;color:#e8edf8;font:16px system-ui;max-width:1000px;margin:35px auto;padding:0 20px}}section,form{{background:#131d34;padding:20px;border-radius:14px;margin:16px 0}}input,textarea{{display:block;width:100%;box-sizing:border-box;padding:10px;margin:8px 0 15px;background:#0b1428;color:white;border:1px solid #344765}}input[type=checkbox]{{display:inline;width:auto}}button{{background:#3478e5;color:white;border:0;padding:12px 18px}}a{{color:#80b7ff}}table{{width:100%}}td,th{{padding:9px;border-bottom:1px solid #344765;text-align:left}}</style><h1>TRAFFIC FINDER · очередь публикаций</h1><p>Планирует отдельное время для каждого выбранного чата. Это пока очередь расписания; фактическая отправка включится после Telegram-подключения и проверки прав.</p><p><a href='/'>Обзор</a> · <a href='/groups'>Чаты</a></p><form method=post><h2>Новая очередь</h2>Текст<textarea name=message required maxlength=10000></textarea>Ссылка<input name=link>Первая публикация<input type=datetime-local name=first_at required>Интервал между чатами, минут<input type=number name=interval_minutes min=1 max=10080 value=15 required><h3>Выберите до 100 чатов</h3>{opts}<button>Создать расписание</button></form><section><h2>Запланированные публикации</h2><table><tr><th>ID</th><th>Чат</th><th>Время</th><th>Статус</th></tr>{rows}</table></section></html>""")
@router.post('/scheduler')
def create(message:str=Form(...),link:str=Form(''),first_at:str=Form(...),interval_minutes:int=Form(15),group_ids:list[int]=Form([]),_:bool=Depends(admin)):
    if not message.strip() or not group_ids or len(group_ids)>100: raise HTTPException(400,'Нужен текст и от 1 до 100 чатов.')
    if interval_minutes<1 or interval_minutes>10080: raise HTTPException(400,'Интервал должен быть от 1 до 10080 минут.')
    try: start=datetime.fromisoformat(first_at)
    except ValueError: raise HTTPException(400,'Некорректное время.')
    if start<=datetime.now(): raise HTTPException(400,'Укажите время в будущем.')
    marks=','.join('?' for _ in group_ids)
    with sqlite3.connect(DB) as db:
        chats=db.execute(f'SELECT id,title FROM groups WHERE posting_allowed=1 AND id IN ({marks})',group_ids).fetchall()
        if len(chats)!=len(set(group_ids)): raise HTTPException(400,'Проверьте выбранные чаты.')
        batch=uuid.uuid4().hex
        for n,(gid,title) in enumerate(sorted(chats,key=lambda x:x[1].lower())):
            when=(start+timedelta(minutes=interval_minutes*n)).isoformat(timespec='minutes')
            db.execute('INSERT INTO scheduled_posts(batch_id,group_id,group_title,message,link,scheduled_at,status) VALUES(?,?,?,?,?,?,?)',(batch,gid,title,message.strip(),link.strip(),when,'queued'))
        db.execute('INSERT INTO activity(action,details) VALUES(?,?)',('Очередь публикаций создана',f'{len(chats)} чатов; интервал {interval_minutes} мин'))
    return RedirectResponse('/scheduler',303)
