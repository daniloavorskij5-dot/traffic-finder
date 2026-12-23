import asyncio
from getpass import getpass
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession


async def main():
    api_id = int(input("Telegram API ID: ").strip())
    api_hash = getpass("Telegram API HASH: ").strip()
    phone = input("Phone number with country code: ").strip()

    client = TelegramClient(StringSession(), api_id, api_hash)
    await client.connect()
    try:
        sent = await client.send_code_request(phone)
        code = input("Telegram login code: ").strip()
        try:
            await client.sign_in(phone=phone, code=code, phone_code_hash=sent.phone_code_hash)
        except SessionPasswordNeededError:
            password = getpass("Telegram 2FA password: ")
            await client.sign_in(password=password)

        if not await client.is_user_authorized():
            raise RuntimeError("Telegram authorization was not completed.")

        print("\nCopy this value to Render as TG_SESSION. Do not share it or commit it:")
        print(client.session.save())
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
