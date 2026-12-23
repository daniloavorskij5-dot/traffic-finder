import os, sqlite3, secrets, uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, Form, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from app.ui import page as render_page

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
    body=f"""
    <p class="subheading">План публикаций по выбранным сообществам. В очередь попадают только чаты с подтверждённым разрешением.</p>
    <div class="two">
      <form class="panel" method="post"><h2>Новая очередь</h2>
        <label>Текст публикации</label><textarea name="message" required maxlength="10000" rows="6"></textarea>
        <label>Ссылка (необязательно)</label><input name="link" placeholder="https://...">
        <label>Дата и время первой публикации</label><input type="datetime-local" name="first_at" required>
        <label>Интервал между чатами, минут</label><input type="number" name="interval_minutes" min="1" max="10080" value="15" required>
        <h3>Разрешённые чаты</h3><div class="card" style="max-height:260px;overflow:auto">{opts}</div>
        <button type="submit">Создать расписание</button>
      </form>
      <section class="panel"><h2>Перед запуском</h2><p class="muted">Сначала подключи Telegram и проверь разрешения на публикацию. Само создание очереди не отправляет сообщения.</p><span class="tag warn">Отправка пока не активирована</span></section>
    </div>
    <section class="panel"><div class="sectionhead"><h2>Очередь публикаций</h2><span class="tag">{len(posts)} записей</span></div><div class="scroll"><table><tr><th>ID</th><th>Сообщество</th><th>Время</th><th>Статус</th></tr>{rows}</table></div></section>
    """
    return render_page("Планировщик",body,"/scheduler")
@router.post('/scheduler')
def create(message:str=Form(...),link:str=Form(''),first_at:str=Form(...),interval_minutes:int=Form(15),group_ids:list[int]=Form([]),_:bool=Depends(admin)):
    if not message.strip() or not group_ids or len(group_ids)>100: raise HTTPException(400,'Нужен текст и от 1 до 100 чатов.')
    if interval_minutes<1 or interval_minutes>10080: raise HTTPException(400,'Интервал должен быть от 1 до 10080 минут.')
    try:
        local_zone=ZoneInfo(os.getenv("APP_TIMEZONE","Europe/Kyiv"))
        start=datetime.fromisoformat(first_at).replace(tzinfo=local_zone)
    except Exception:
        raise HTTPException(400,'Некорректное время или часовой пояс.')
    if start<=datetime.now(timezone.utc):
        raise HTTPException(400,'Укажите время в будущем.')
    start_utc=start.astimezone(timezone.utc)
    marks=','.join('?' for _ in group_ids)
    with sqlite3.connect(DB) as db:
        chats=db.execute(f'SELECT id,title FROM groups WHERE posting_allowed=1 AND id IN ({marks})',group_ids).fetchall()
        if len(chats)!=len(set(group_ids)): raise HTTPException(400,'Проверьте выбранные чаты.')
        batch=uuid.uuid4().hex
        for n,(gid,title) in enumerate(sorted(chats,key=lambda x:x[1].lower())):
            when=(start_utc+timedelta(minutes=interval_minutes*n)).isoformat(timespec='seconds')
            db.execute('INSERT INTO scheduled_posts(batch_id,group_id,group_title,message,link,scheduled_at,status) VALUES(?,?,?,?,?,?,?)',(batch,gid,title,message.strip(),link.strip(),when,'queued'))
        db.execute('INSERT INTO activity(action,details) VALUES(?,?)',('Очередь публикаций создана',f'{len(chats)} чатов; интервал {interval_minutes} мин'))
    return RedirectResponse('/scheduler',303)
