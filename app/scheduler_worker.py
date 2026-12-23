"""Permission-gated Telegram scheduled publisher.

Only rows whose group has posting_allowed=1 are eligible. Each row is atomically
claimed before sending so a restart does not normally duplicate a post.
"""
import asyncio
import logging
import os
import sqlite3
from datetime import datetime

log = logging.getLogger("traffic_finder.scheduler")
DB = os.getenv("DATABASE_PATH", "traffic_finder.db")
POLL_SECONDS = max(10, int(os.getenv("SCHEDULER_POLL_SECONDS", "20")))


def _connect():
    conn = sqlite3.connect(DB, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    return conn


def _ensure_columns():
    with _connect() as db:
        try:
            db.execute("ALTER TABLE scheduled_posts ADD COLUMN last_error TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass
        db.execute("CREATE INDEX IF NOT EXISTS idx_scheduled_due ON scheduled_posts(status, scheduled_at)")


def _claim_due():
    now = datetime.now().astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    with _connect() as db:
        rows = db.execute("""
            SELECT p.id,p.group_id,p.message,p.link,g.link AS group_link,g.title AS group_title
            FROM scheduled_posts p
            JOIN groups g ON g.id=p.group_id
            WHERE p.status='queued' AND p.scheduled_at<=? AND g.posting_allowed=1
            ORDER BY p.scheduled_at,p.id LIMIT 10
        """, (now,)).fetchall()
        claimed = []
        for row in rows:
            cur = db.execute("UPDATE scheduled_posts SET status='sending',last_error='' WHERE id=? AND status='queued'", (row["id"],))
            if cur.rowcount:
                claimed.append(dict(row))
        return claimed


def _mark(post_id, status, error=""):
    with _connect() as db:
        db.execute("UPDATE scheduled_posts SET status=?,last_error=? WHERE id=?", (status, str(error)[:500], post_id))
        db.execute("INSERT INTO activity(action,details) VALUES(?,?)",
                   ("Публикация отправлена" if status == "sent" else "Ошибка публикации",
                    f"Очередь #{post_id}" + (f": {str(error)[:180]}" if error else "")))


async def _send_batch(client, posts):
    from telethon import errors
    for post in posts:
        target = (post.get("group_link") or "").strip()
        if "t.me/" in target:
            target = target.split("t.me/", 1)[1].split("?", 1)[0].strip("/")
        target = target.lstrip("@")
        if not target or not target.replace("_", "").isalnum():
            _mark(post["id"], "failed", "У сообщества нет корректной публичной ссылки/username.")
            continue
        text = post["message"]
        if post.get("link"):
            text = text.rstrip() + "\\n" + post["link"].strip()
        try:
            await client.send_message("@" + target, text, link_preview=True)
            _mark(post["id"], "sent")
        except errors.FloodWaitError as exc:
            # Respect Telegram's server supplied cooldown; don't retry in a tight loop.
            _mark(post["id"], "failed", f"Telegram FloodWait: повторите вручную через {getattr(exc, 'seconds', '?')} сек.")
            await asyncio.sleep(min(int(getattr(exc, "seconds", 30)), 300))
        except Exception as exc:
            _mark(post["id"], "failed", type(exc).__name__ + ": " + str(exc))


async def scheduler_loop():
    _ensure_columns()
    while True:
        client = None
        try:
            api_id = os.getenv("TG_API_ID")
            api_hash = os.getenv("TG_API_HASH")
            session = os.getenv("TG_SESSION")
            if api_id and api_hash and session:
                from telethon import TelegramClient
                from telethon.sessions import StringSession
                client = TelegramClient(StringSession(session), int(api_id), api_hash, timeout=15)
                await client.connect()
                if await client.is_user_authorized():
                    due = _claim_due()
                    if due:
                        await _send_batch(client, due)
                else:
                    log.warning("Scheduler idle: Telegram session is not authorized.")
            else:
                log.info("Scheduler idle: Telegram credentials/session are not configured.")
        except Exception:
            log.exception("Scheduler cycle failed.")
        finally:
            if client:
                try:
                    await client.disconnect()
                except Exception:
                    pass
        await asyncio.sleep(POLL_SECONDS)
