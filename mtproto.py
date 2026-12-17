"""Optional: reads the FULL member list of a group through MTProto (Telethon), using the same bot token.
The normal Bot API cannot list members. Needs API_ID and API_HASH from https://my.telegram.org and the bot must be an admin."""
import asyncio
import logging
import os
from types import SimpleNamespace

log = logging.getLogger("mtproto")
API_ID = int(os.getenv("API_ID") or 0)
API_HASH = os.getenv("API_HASH") or ""
client = None


def configured() -> bool:
    return bool(API_ID and API_HASH)


def ready() -> bool:
    return client is not None


async def start(token: str):
    global client
    if not configured():
        log.info("Full member sync is off (API_ID and API_HASH are not set).")
        return
    try:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        c = TelegramClient(StringSession(), API_ID, API_HASH)
        await c.start(bot_token=token)
        client = c
        log.info("Full member sync is on.")
    except Exception:
        log.exception("Could not start the member sync. The bot keeps working without it.")


async def stop():
    if client:
        await client.disconnect()


def explain(e: Exception) -> str:
    name = type(e).__name__
    if name == "ChatAdminRequiredError":
        return "I am not an admin of this group. Make me admin, then send /sync."
    if isinstance(e, LookupError):
        return str(e)
    if name.startswith("FloodWait"):
        return f"Telegram asked me to wait {getattr(e, 'seconds', 'a few')} seconds. Try again later."
    return f"{name}: {str(e)[:80]}"


async def _collect(entity, aggressive: bool, out: dict):
    async for u in client.iter_participants(entity, limit=None, aggressive=aggressive):
        if getattr(u, "deleted", False):
            continue
        out[u.id] = SimpleNamespace(id=u.id, first_name=u.first_name or "", last_name=u.last_name, username=u.username, is_bot=bool(u.bot))


async def members(chat_id: int, want: int = 0) -> list:
    """Every non-deleted member. `want` is the member count Telegram reports: if the first read finds far fewer people,
    a deeper search runs, because Telegram limits a single listing to a few hundred names in big groups."""
    entity = None
    for _ in range(8):                      # the group reaches this session together with the command that was just sent
        try:
            entity = await client.get_input_entity(chat_id)
            break
        except ValueError:
            await asyncio.sleep(1)
    if entity is None:
        raise LookupError("The group is not known to the member sync yet. Send any message in the group and try again.")
    found: dict = {}
    await _collect(entity, False, found)
    if want and len(found) < want * 0.9:
        log.info("First read found %s of %s members, searching deeper", len(found), want)
        try:
            await asyncio.wait_for(_collect(entity, True, found), 420)
        except Exception as e:
            log.warning("Deep member search stopped: %s", explain(e))
    return list(found.values())
