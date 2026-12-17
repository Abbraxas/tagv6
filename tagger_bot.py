#!/usr/bin/env python3
"""Axiom Tagger: a user tagger for Telegram groups. Bot API 10.5 rich messages, premium emoji, colour buttons."""
import asyncio
import hashlib
import html
import logging
import os
import random
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer

from dotenv import load_dotenv
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatType, ParseMode
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TelegramError
from telegram.ext import (Application, CallbackQueryHandler, ChatMemberHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

import messages
import mtproto
import rich
from store import Store, clean_name
from ui import IDS, _norm

load_dotenv()
logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
log = logging.getLogger("tagger")

TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or ""
OWNER_ID = int(os.getenv("OWNER_ID") or 0)
BOT_NAME = os.getenv("BOT_NAME", "Axiom Tagger")
RICH_TAGS = os.getenv("TAG_RICH", "1").lower() not in ("0", "false", "off", "no")
STORAGE_CHAT = int(os.getenv("STORAGE_CHAT_ID") or OWNER_ID or 0)
URI = os.getenv("MONGODB_URI") or (os.getenv("DATABASE_URL") if (os.getenv("DATABASE_URL") or "").startswith("mongodb") else "")
STORE = Store(os.getenv("DATA_FILE", "data.json"), URI or None)
GROUPS = (ChatType.GROUP, ChatType.SUPERGROUP)
BASE = os.path.dirname(os.path.abspath(__file__))
RUNS: dict[int, "Run"] = {}
ADMIN_CACHE: dict[tuple, tuple] = {}
STATE = {"banner": None, "username": "", "icons": True}


def link(value):
    value = (value or "").strip()
    return None if not value else value if value.startswith("http") else "https://t.me/" + value.lstrip("@")


SUPPORT_GROUP, SUPPORT_CHANNEL = link(os.getenv("SUPPORT_GROUP")), link(os.getenv("SUPPORT_CHANNEL"))
OWNER_URL = f"tg://user?id={OWNER_ID}" if OWNER_ID else None

# premium emoji only: any character without a premium id is simply not shown
BULLETS = [c for c in "💜💙🩵🤍♥❤💘💞🫶✨🌟⭐💫🌸💐🌹🦋🌈🎀🫧🪽🌿🌱🦄🪐🌙🔥⚡" if _norm(c) in IDS]
HEAD = {"general": "✨", "call": "🔔", "morning": "☀", "afternoon": "🌴", "evening": "🌈", "night": "🌙", "hello": "👋", "wake": "⏰",
        "vc": "🎵", "funny": "🥸", "love": "💞", "motivate": "💪", "weekend": "🎸", "food": "🍴", "game": "🎮", "party": "🎀"}


POOL: list = []          # [(character, custom emoji id)] from the packs the owner added
NAME_EMOJI = re.compile("[\U0001F000-\U0001FAFF]|[" + "".join(sorted(set(
    "☀☁☂☃☄☎☑☔☕☘☝☠☢☣☦☪☮☯☸☹☺♀♂♟♠♣♥♦♨♻♾♿⚒⚓⚔⚕⚖⚗⚙⚛⚜⚠⚡⚧⚪⚫⚰⚱⚽⚾⛄⛅⛈⛎⛏⛑⛓⛔⛩⛪⛰⛱⛲⛳⛴⛵⛷⛸⛹⛺⛽✂✅✈✉✊✋✌✍✏✒✔✖✝✡✨✳✴❄❇❌❎❓❔❕❗❣❤➕➖➗➡➰➿⤴⤵⬅⬆⬇⬛⬜⭐⭕〰〽㊗㊙©®‼⁉™ℹ↔↕↖↗↘↙↩↪⌚⌛⌨⏏⏩⏪⏫⏬⏭⏮⏯⏰⏱⏲⏳⏸⏹⏺Ⓜ▪▫▶◀◻◼◽◾"))) + "][\ufe0f\u20e3]*|[\ufe0f\u20e3\u200d]")
KEEP_NAME_EMOJI = os.getenv("KEEP_NAME_EMOJI", "0").lower() in ("1", "true", "yes", "on")


def name_text(name: str) -> str:
    """People's names may contain normal emoji. They are removed so no normal emoji ever shows up in a tag."""
    if KEEP_NAME_EMOJI:
        return name
    return " ".join(NAME_EMOJI.sub("", name).split()) or "Member"


def esc(x) -> str:
    return html.escape(str(x or ""), quote=False)


def mention(uid, name) -> str:
    name = name_text(name)
    name = esc(name if len(name) <= 30 else name[:29] + "\u2026")
    return f'<a href="tg://user?id={uid}">{name}</a>'


def btn(label, cb=None, icon=None, style="primary", url=None):
    extra = {"style": style} if style else {}
    cid = IDS.get(_norm(icon)) if icon else None
    if cid and STATE["icons"]:
        extra["icon_custom_emoji_id"] = cid
    return InlineKeyboardButton(label, callback_data=cb, url=url, api_kwargs=extra or None)


def support_rows():
    rows = []
    sup = [btn(n, icon=i, style="primary", url=u) for n, i, u in (("Support Channel", "🔔", SUPPORT_CHANNEL), ("Support Group", "💬", SUPPORT_GROUP)) if u]
    if sup:
        rows.append(sup)
    row = [btn("Add to Group", icon="🆕", style="success", url=f"https://t.me/{STATE['username']}?startgroup=true&admin=delete_messages+invite_users")]
    if OWNER_URL:
        row.append(btn("Owner", icon="👑", style="danger", url=OWNER_URL))
    rows.append(row)
    return rows


def table(head, rows):
    return ("<table bordered><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


# ------------------------------------------------------------------ screens
def start_screen():
    img = f'<img src="tg://photo?id={STATE["banner"]}"/>' if STATE["banner"] else ""
    owner = f'<a href="tg://user?id={OWNER_ID}">Owner</a> (ID <code>{OWNER_ID}</code>)' if OWNER_ID else "not set"
    text = (img + f"<h2>✨ {esc(BOT_NAME)}</h2>"
            "<blockquote><b>The most beautiful way to call your group.</b><br>Tag everyone, admins, members, bots or the voice chat. "
            "Every message mentions only 5 people, with premium style and a fresh line each time.</blockquote>"
            + table(["Feature", "Command"], [["Tag everyone", "<code>/all</code>"], ["Your own message", "<code>/utag text</code>"],
                                             ["Admins, members, bots", "<code>/admins /members /bots</code>"],
                                             ["Voice chat call", "<code>/vctag</code>"], ["Good morning to night", "<code>/gm /ga /ge /gn</code>"],
                                             ["Random message to all", "<code>/rtag</code>"]])
            + f"<p>👑 {owner}</p><footer>Make me an admin so I can see every new member. Use /help for all commands.</footer>")
    rows = [[btn("Help", "help", "💡", "primary"), btn("Settings", "settings", "⚙", "primary")]] + support_rows()
    return text, InlineKeyboardMarkup(rows)


SECTIONS = [
    ("Tagging", [("/all", "tag every member (aliases: /mention /tagall)"), ("/utag text", "tag everyone with your own text, or reply to a message"),
                 ("/admins", "tag admins (alias /atag)"), ("/members", "tag non-admin members (alias /ntag)"), ("/bots", "tag bots (alias /btag)"),
                 ("/vctag", "call everyone to the voice chat (alias /vc)"), ("/rtag", "tag everyone, a different random message each time"), ("/rpick 5", "tag 5 random members only"), ("/stop", "stop a running tag")]),
    ("Greetings", [("/gm /ga /ge /gn", "good morning, afternoon, evening, night"), ("/hi /wake", "hello and wake up"),
                   ("/funny /love /motivate", "funny, kind and motivating lines"), ("/weekend /food /game /party", "fun themes")]),
    ("Group tools", [("/sync", "read the full member list (needs admin)"), ("/settings", "choose who can tag, speed and more"), ("/optout /optin", "leave or join the tag list"),
                     ("/chatinfo", "members I know and tag history"), ("/id", "show IDs"), ("/ping", "check that I am alive")]),
    ("Owner only", [("/addpack link", "add premium emoji packs (several links allowed)"), ("/packs /rmpack /clearpacks", "manage packs"), ("/broadcast text", "message all users and groups"), ("/botstats", "global numbers")]),
]


def help_screen():
    body = "".join(f"<details {'open' if i == 0 else ''}><summary><b>{t}</b></summary>"
                   + table(["Command", "What it does"], [[f"<code>{esc(c)}</code>", esc(d)] for c, d in rows]) + "</details>"
                   for i, (t, rows) in enumerate(SECTIONS))
    text = ("<h2>💡 Help</h2><blockquote>Reply to a message with <code>/utag</code> to tag everyone with that message. "
            "Each tag message mentions 5 people at most.</blockquote>" + body +
            "<footer>People can use /optout to stay out of tags. Only admins can tag unless you change it in /settings.</footer>")
    return text, InlineKeyboardMarkup([[btn("Back", "start", None, "danger"), btn("Settings", "settings", "⚙", "primary")]] + support_rows())


SETTING_TEXT = {"admins_only": "Who can tag", "size": "People per message", "delay": "Speed", "done_msg": "Finish message",
                "del_cmd": "Delete commands", "vc_announce": "Voice chat alerts"}


def settings_screen(doc):
    s = doc["settings"]
    speed = {5.0: "Safe (5 s)", 3.0: "Normal (3 s)", 2.0: "Fast (2 s)"}.get(float(s["delay"]), f"{s['delay']} s")
    on = lambda v: "On" if v else "Off"  # noqa: E731
    text = ("<h2>⚙ Settings</h2>" + table(["Setting", "Now"], [["Who can tag", "Admins only" if s["admins_only"] else "Everyone"],
            ["People per message", s["size"]], ["Speed", speed], ["Finish message", on(s["done_msg"])],
            ["Delete commands", on(s["del_cmd"])], ["Voice chat alerts", on(s["vc_announce"])]])
            + "<footer>Fast speed may hit Telegram flood limits. Delete commands needs the delete messages right.</footer>")

    def pair(key, a, b, va, vb, cur):
        return [btn(a, f"set:{key}:{va}", None, "success" if cur == va else "primary"), btn(b, f"set:{key}:{vb}", None, "success" if cur == vb else "primary")]
    rows = [pair("admins_only", "Admins only", "Everyone", "1", "0", "1" if s["admins_only"] else "0"),
            pair("size", "4 per message", "5 per message", "4", "5", str(s["size"])),
            [btn(n, f"set:delay:{v}", None, "success" if float(s["delay"]) == v else "primary") for n, v in (("Safe", 5), ("Normal", 3), ("Fast", 2))],
            pair("done_msg", "Finish: On", "Finish: Off", "1", "0", "1" if s["done_msg"] else "0"),
            pair("del_cmd", "Delete cmds: On", "Off", "1", "0", "1" if s["del_cmd"] else "0"),
            pair("vc_announce", "VC alerts: On", "Off", "1", "0", "1" if s["vc_announce"] else "0"),
            [btn("Close", "close", "⛔", "danger"), btn("Help", "help", "💡", "primary")]]
    return text, InlineKeyboardMarkup(rows)


# ------------------------------------------------------------------ helpers
async def say(update: Update, text: str, kb=None):
    return await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def is_admin(ctx, chat, user, msg=None) -> bool:
    if user.id == OWNER_ID or (msg and msg.sender_chat and msg.sender_chat.id == chat.id):
        return True
    hit = ADMIN_CACHE.get((chat.id, user.id))
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    try:
        ok = (await ctx.bot.get_chat_member(chat.id, user.id)).status in ("administrator", "creator")
    except TelegramError:
        ok = False
    ADMIN_CACHE[(chat.id, user.id)] = (time.time(), ok)
    return ok


async def sync(bot, chat, doc):
    """Replaces the member list with the full list from Telegram. Returns (worked, reason)."""
    if not mtproto.ready():
        return False, "off"
    try:
        total = await bot.get_chat_member_count(chat.id)
    except TelegramError:
        total = 0
    try:
        users = await mtproto.members(chat.id, total)
    except Exception as e:
        log.warning("Member sync failed for %s: %s", chat.id, mtproto.explain(e))
        return False, mtproto.explain(e)
    if not users:
        return False, "Telegram returned no members."
    now = int(time.time())
    doc["members"] = {str(u.id): [clean_name(u), int(u.is_bot), now] for u in users}
    STORE.changed(chat.id)
    return True, ""


async def collect(ctx, chat, doc, kind):
    """Returns [(user_id, name)] for the chosen kind. Admins come live from Telegram, the rest from members I have seen."""
    people = {int(u): (v[0], bool(v[1])) for u, v in doc["members"].items()}
    admin_ids = set()
    try:
        for m in await ctx.bot.get_chat_administrators(chat.id):
            people[m.user.id] = (clean_name(m.user), m.user.is_bot)
            STORE.seen(chat.id, m.user)
            admin_ids.add(m.user.id)
    except TelegramError:
        log.info("Could not read admins of %s", chat.id)
    people.pop(ctx.bot.id, None)
    hidden = set(doc["optout"])
    pool = [(u, n, b) for u, (n, b) in people.items() if u not in hidden and n != "Deleted Account"]
    if kind == "admins":
        return [(u, n) for u, n, b in pool if u in admin_ids and not b]
    if kind == "bots":
        return [(u, n) for u, n, b in pool if b]
    if kind == "members":
        return [(u, n) for u, n, b in pool if u not in admin_ids and not b]
    return [(u, n) for u, n, b in pool if not b]


def pool_emoji() -> str:
    """A random premium emoji. With packs added it comes from ALL of them, otherwise from the built-in aesthetic set."""
    if POOL:
        char, cid = random.choice(POOL)
        return f'<tg-emoji emoji-id="{cid}">{char}</tg-emoji>'
    return random.choice(BULLETS) if BULLETS else ""


def batch_html(chunk, headline, cat):
    rows = "<br>".join(f"{pool_emoji()} {mention(u, n)}" for u, n in chunk)
    head = pool_emoji() if POOL else HEAD.get(cat, "✨")
    return f"<blockquote>{head} <b>{headline}</b></blockquote><p>{rows}</p>"


async def fetch_pack(bot, ref: str):
    name = ref.strip().rstrip("/").split("/")[-1].split("?")[0]
    pack = await bot.get_sticker_set(name)
    items = [[s.emoji or "✨", s.custom_emoji_id] for s in pack.stickers if getattr(s, "custom_emoji_id", None)]
    if not items:
        raise ValueError("That is not a custom emoji pack.")
    return pack.name, pack.title, items


def apply_packs():
    POOL.clear()
    for items in STORE.meta.get("packs", {}).values():
        POOL.extend((c, i) for c, i in items)
        for c, i in items:
            IDS.setdefault(_norm(c), i)           # also lets buttons and headings use these emoji


async def load_packs(bot):
    packs = STORE.meta.setdefault("packs", {})
    for ref in filter(None, (x.strip() for x in (os.getenv("EMOJI_PACKS") or "").replace("\n", ",").split(","))):
        if ref.rstrip("/").split("/")[-1] in packs:
            continue
        try:
            name, _, items = await fetch_pack(bot, ref)
            packs[name] = items
            STORE.dirty.add("_meta")
        except Exception as e:
            log.warning("Could not load emoji pack %s: %s", ref, e)
    apply_packs()


def clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 60} min {seconds % 60} s" if seconds >= 60 else f"{seconds} s"


@dataclass
class Run:
    chat_id: int
    starter: int
    kind: str
    cat: str
    people: list
    custom: str
    thread: int | None
    title: str
    size: int
    delay: float
    done_msg: bool
    stop: bool = False
    sent: int = 0
    msgs: int = 0
    start_id: int | None = None
    error: str = ""
    task: asyncio.Task | None = field(default=None, repr=False)


class Abort(Exception):
    pass


async def send_safe(bot, run: Run, text):
    for attempt in range(5):
        try:
            return await bot.send_message(run.chat_id, text, parse_mode=ParseMode.HTML, message_thread_id=run.thread, rich_mode=RICH_TAGS)
        except RetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except NetworkError:
            await asyncio.sleep(2 + attempt)
        except Forbidden:
            raise Abort("I can not send messages in this chat any more.")
        except BadRequest as e:
            raise Abort(str(e))
    raise Abort("Telegram kept refusing, so I stopped to stay safe.")


def progress_text(run: Run, state="Tagging"):
    return (f"<h3>✨ {state}</h3>" + table(["Mode", "Tagged", "Per message"], [[esc(run.title), f"{run.sent} of {len(run.people)}", run.size]])
            + "<footer>Tap Stop to cancel at any time.</footer>")


async def execute(bot, run: Run):
    picker = messages.Picker(run.cat)
    chunks = [run.people[i:i + run.size] for i in range(0, len(run.people), run.size)]
    started = time.time()
    try:
        for n, chunk in enumerate(chunks, 1):
            if run.stop:
                break
            headline = esc(run.custom) if run.custom else esc(picker.next())
            await send_safe(bot, run, batch_html(chunk, headline, picker.last_cat if not run.custom else run.cat))
            run.sent += len(chunk)
            run.msgs += 1
            if n % 10 == 0 and n < len(chunks) and run.start_id:
                try:
                    await bot.edit_message_text(progress_text(run), chat_id=run.chat_id, message_id=run.start_id, parse_mode=ParseMode.HTML,
                                                reply_markup=InlineKeyboardMarkup([[btn("Stop tagging", "stop", "⛔", "danger")]]))
                except TelegramError:
                    pass
            await asyncio.sleep(run.delay)
    except Abort as e:
        run.error = str(e)
    except Exception:
        log.exception("Tag run crashed")
        run.error = "Something unexpected happened."
    finally:
        RUNS.pop(run.chat_id, None)
    doc = STORE.chat(run.chat_id)
    doc["stats"]["runs"] += 1
    doc["stats"]["tagged"] += run.sent
    STORE.changed(run.chat_id)
    if run.start_id:
        try:
            await bot.delete_message(run.chat_id, run.start_id)
        except TelegramError:
            pass
    if not run.done_msg and not run.error and not run.stop:
        return
    title = "Tagging stopped" if run.stop else "Tagging failed" if run.error else "Tagging complete"
    icon = "⛔" if run.stop or run.error else "✅"
    text = (f"<h2>{icon} {title}</h2>" + table(["Mode", "Members tagged", "Messages", "Time"], [[esc(run.title), run.sent, run.msgs, clock(time.time() - started)]])
            + (f"<blockquote>{esc(run.error)}</blockquote>" if run.error else "<blockquote>Everyone on the list has been called. Thank you for using me.</blockquote>")
            + "<footer>Join our support to get updates and help.</footer>")
    rows = support_rows()
    try:
        await bot.send_message(run.chat_id, text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows), message_thread_id=run.thread)
    except TelegramError:
        log.info("Could not send finish message")


# ------------------------------------------------------------------ tag commands
TITLES = {"all": "Everyone", "admins": "Admins", "members": "Members", "bots": "Bots", "random": "Random picks"}


async def launch(update: Update, ctx, kind, cat="general", title=None):
    chat, msg, user = update.effective_chat, update.effective_message, update.effective_user
    if chat.type not in GROUPS:
        return await say(update, "<h3>⛔ Groups only</h3><p>Add me to a group and send this command there.</p>",
                         InlineKeyboardMarkup(support_rows()))
    doc = STORE.touch(chat)
    if doc["settings"]["admins_only"] and not await is_admin(ctx, chat, user, msg):
        return await say(update, "<h3>⛔ Admins only</h3><p>Only group admins can start tagging here.</p>")
    if chat.id in RUNS:
        return await say(update, "<h3>⚡ Already tagging</h3><p>Use /stop to cancel the current run.</p>")
    args = list(ctx.args or [])
    count = None
    if kind == "random":
        count = int(args.pop(0)) if args and args[0].isdigit() else 5
        count = max(1, min(count, 30))
    custom = " ".join(args).strip()
    if not custom and msg.reply_to_message:
        custom = (msg.reply_to_message.text or msg.reply_to_message.caption or "").strip()
    custom = custom[:600]
    synced, why = await sync(ctx.bot, chat, doc)
    people = await collect(ctx, chat, doc, "all" if kind == "random" else kind)
    if kind == "random":
        people = random.sample(people, min(count, len(people)))
    if not people:
        return await say(update, "<h3>⚡ Nobody to tag yet</h3><blockquote>I learn members when they send a message or join. "
                                 "Make me an admin so I can see every new member, and ask people to chat once.</blockquote>")
    s = doc["settings"]
    thread = msg.message_thread_id if msg.is_topic_message else None
    run = Run(chat.id, user.id, kind, cat, people, custom, thread, title or TITLES.get(kind, "Everyone"), int(s["size"]), float(s["delay"]), s["done_msg"])
    RUNS[chat.id] = run
    if s["del_cmd"]:
        try:
            await msg.delete()
        except TelegramError:
            pass
    est = clock(len(people) / run.size * run.delay)
    text = ("<h2>✨ Tagging started</h2>" + table(["Mode", "Members", "Per message", "Takes about"], [[esc(run.title), len(people), run.size, est]])
            + (f"<blockquote>{esc(custom[:200])}</blockquote>" if custom else "")
            + await coverage_note(ctx, chat, doc, synced, why) + "<footer>Tap Stop to cancel at any time.</footer>")
    kb = InlineKeyboardMarkup([[btn("Stop tagging", "stop", "⛔", "danger")]] + support_rows()[:1])
    try:
        sent = await ctx.bot.send_message(chat.id, text, parse_mode=ParseMode.HTML, reply_markup=kb, message_thread_id=thread)
        run.start_id = sent.message_id
    except TelegramError:
        log.info("Could not send start message")
    run.task = asyncio.create_task(execute(ctx.bot, run))


async def coverage_note(ctx, chat, doc, synced, why="") -> str:
    """Tells the truth when I can only see part of the group."""
    try:
        total = await ctx.bot.get_chat_member_count(chat.id)
    except TelegramError:
        return ""
    known = len(doc["members"])
    if known >= total * 0.9:
        return ""
    if not mtproto.ready():
        how = "The owner can turn on full sync with API_ID and API_HASH (see README). Until then I tag only people I have seen."
    else:
        how = esc(why or "Send /sync to read the full list.")
    return f"<blockquote>⚠ I know only <b>{known}</b> of <b>{total}</b> members. {how}</blockquote>"


def tag_command(kind, cat="general", title=None):
    async def handler(update, ctx):
        await launch(update, ctx, kind, cat, title)
    return handler


COMMANDS = {
    "all": ("all", "general", "Everyone"), "mention": ("all", "general", "Everyone"), "tagall": ("all", "general", "Everyone"),
    "mentionall": ("all", "general", "Everyone"), "utag": ("all", "general", "Your message"), "tagmsg": ("all", "general", "Your message"),
    "admins": ("admins", "general", "Admins"), "atag": ("admins", "general", "Admins"), "adminall": ("admins", "general", "Admins"),
    "members": ("members", "general", "Members"), "nonadmins": ("members", "general", "Members"), "ntag": ("members", "general", "Members"),
    "bots": ("bots", "general", "Bots"), "btag": ("bots", "general", "Bots"),
    "vctag": ("all", "vc", "Voice chat call"), "vc": ("all", "vc", "Voice chat call"), "rtag": ("all", "random", "Random call"),
    "randomtag": ("all", "random", "Random call"), "rpick": ("random", "general", "Random picks"), "call": ("all", "call", "Call to the group"),
    "gm": ("all", "morning", "Good morning"), "ga": ("all", "afternoon", "Good afternoon"), "ge": ("all", "evening", "Good evening"),
    "gn": ("all", "night", "Good night"), "hi": ("all", "hello", "Hello"), "wake": ("all", "wake", "Wake up"),
    "funny": ("all", "funny", "Funny"), "love": ("all", "love", "Love and friendship"), "motivate": ("all", "motivate", "Motivation"),
    "weekend": ("all", "weekend", "Weekend"), "food": ("all", "food", "Food time"), "game": ("all", "game", "Game time"), "party": ("all", "party", "Party"),
}


# ------------------------------------------------------------------ other commands
async def cmd_start(update, ctx):
    chat = update.effective_chat
    if chat.type == ChatType.PRIVATE:
        STORE.add_user(update.effective_user)
        if update.effective_user.id == OWNER_ID and not STATE["banner"]:
            await upload_banner(ctx.bot)
    text, kb = start_screen()
    await say(update, text, kb)


async def cmd_help(update, ctx):
    text, kb = help_screen()
    await say(update, text, kb)


async def cmd_stop(update, ctx):
    chat, user = update.effective_chat, update.effective_user
    run = RUNS.get(chat.id)
    if not run:
        return await say(update, "<h3>⚡ Nothing to stop</h3><p>No tagging is running right now.</p>")
    if user.id != run.starter and not await is_admin(ctx, chat, user, update.effective_message):
        return await say(update, "<h3>⛔ Not allowed</h3><p>Only admins or the person who started it can stop it.</p>")
    run.stop = True
    await say(update, "<h3>⛔ Stopping</h3><p>The current batch will finish, then tagging stops.</p>")


async def cmd_sync(update, ctx):
    chat, user = update.effective_chat, update.effective_user
    if chat.type not in GROUPS:
        return await say(update, "<p>Use this command inside a group.</p>")
    if not await is_admin(ctx, chat, user, update.effective_message):
        return await say(update, "<h3>⛔ Admins only</h3><p>Only admins can sync members.</p>")
    doc = STORE.touch(chat)
    note_msg = await say(update, "<p>⚡ Reading the member list. Big groups can take a minute...</p>")
    ok, why = await sync(ctx.bot, chat, doc)
    try:
        total = await ctx.bot.get_chat_member_count(chat.id)
    except TelegramError:
        total = "?"
    note = "" if ok else "<blockquote>" + ("Full sync is off. The owner must set API_ID and API_HASH (see README)." if why == "off" else esc(why)) + "</blockquote>"
    text = "<h2>📌 Member sync</h2>" + table(["Total members", "Known to me", "Full sync"], [[total, len(doc["members"]), "Yes" if ok else "No"]]) + note
    try:
        await ctx.bot.edit_message_text(text, chat_id=note_msg.chat_id, message_id=note_msg.message_id, parse_mode=ParseMode.HTML)
    except TelegramError:
        await say(update, text)


async def cmd_settings(update, ctx):
    chat, user = update.effective_chat, update.effective_user
    if chat.type not in GROUPS:
        return await say(update, "<h3>⚙ Settings</h3><p>Open this command inside a group.</p>")
    if not await is_admin(ctx, chat, user, update.effective_message):
        return await say(update, "<h3>⛔ Admins only</h3><p>Only admins can change settings.</p>")
    text, kb = settings_screen(STORE.touch(chat))
    await say(update, text, kb)


async def cmd_opt(update, ctx, leave: bool):
    chat, user = update.effective_chat, update.effective_user
    if chat.type not in GROUPS:
        return await say(update, "<p>Use this command inside a group.</p>")
    doc = STORE.touch(chat)
    out = doc["optout"]
    if leave and user.id not in out:
        out.append(user.id)
    if not leave and user.id in out:
        out.remove(user.id)
    STORE.changed(chat.id)
    await say(update, "<h3>✅ Done</h3><p>You will not be tagged by me in this group.</p>" if leave else "<h3>✅ Welcome back</h3><p>You can be tagged again.</p>")


async def cmd_chatinfo(update, ctx):
    chat = update.effective_chat
    if chat.type not in GROUPS:
        return await say(update, "<p>Use this command inside a group.</p>")
    doc = STORE.touch(chat)
    try:
        total = await ctx.bot.get_chat_member_count(chat.id)
    except TelegramError:
        total = "?"
    mem = doc["members"].values()
    text = ("<h2>📌 Chat info</h2>" + table(["Total members", "Known to me", "Bots", "Opted out", "Tag runs", "People tagged"],
            [[total, len(doc["members"]), sum(v[1] for v in mem), len(doc["optout"]), doc["stats"]["runs"], doc["stats"]["tagged"]]])
            + "<footer>I only know members who chatted or joined while I was here.</footer>")
    await say(update, text)


async def cmd_id(update, ctx):
    chat, user, msg = update.effective_chat, update.effective_user, update.effective_message
    rows = [["You", user.id], ["Chat", chat.id]]
    if msg.reply_to_message and msg.reply_to_message.from_user:
        rows.append(["Replied user", msg.reply_to_message.from_user.id])
    await say(update, "<h3>👤 IDs</h3>" + table(["Who", "ID"], [[a, f"<code>{b}</code>"] for a, b in rows]))


async def cmd_ping(update, ctx):
    t = time.time()
    m = await say(update, "<p>⚡ Pinging...</p>")
    await ctx.bot.edit_message_text(f"<h3>⚡ Alive</h3><p>{int((time.time() - t) * 1000)} ms</p>", chat_id=m.chat_id, message_id=m.message_id, parse_mode=ParseMode.HTML)


async def cmd_broadcast(update, ctx):
    if update.effective_user.id != OWNER_ID:
        return
    text = " ".join(ctx.args or []).strip()
    if not text:
        return await say(update, "<p>Use: /broadcast your message</p>")
    sent = failed = 0
    for target in [int(u) for u in STORE.users] + [int(c) for c in STORE.docs]:
        try:
            await ctx.bot.send_message(target, f"<h3>✨ News</h3><p>{esc(text)}</p>", parse_mode=ParseMode.HTML)
            sent += 1
        except RetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except TelegramError:
            failed += 1
        await asyncio.sleep(0.1)
    await say(update, f"<h3>✅ Broadcast finished</h3><p>Sent: {sent}. Failed: {failed}.</p>")


async def cmd_addpack(update, ctx):
    if update.effective_user.id != OWNER_ID:
        return
    links = [a for a in (ctx.args or []) if "/" in a or a]
    if not links:
        return await say(update, "<h3>✨ Add emoji packs</h3><p>Send: <code>/addpack https://t.me/addemoji/PackName</code>. "
                                 "You can send several links in one message. Tags will use random emoji from all your packs.</p>")
    rows, packs = [], STORE.meta.setdefault("packs", {})
    for ref in links:
        try:
            name, title, items = await fetch_pack(ctx.bot, ref)
            packs[name] = items
            rows.append([esc(title), len(items), "Added"])
        except Exception as e:
            rows.append([esc(ref[-30:]), 0, esc(str(e)[:60])])
    STORE.dirty.add("_meta")
    apply_packs()
    await say(update, "<h2>✨ Emoji packs</h2>" + table(["Pack", "Emoji", "Result"], rows) + f"<footer>{len(POOL)} emoji in the random pool now.</footer>")


async def cmd_packs(update, ctx):
    if update.effective_user.id != OWNER_ID:
        return
    packs = STORE.meta.get("packs", {})
    body = table(["Pack", "Emoji"], [[f"<code>{esc(n)}</code>", len(i)] for n, i in packs.items()]) if packs else "<p>No packs yet. Use /addpack with a link.</p>"
    await say(update, "<h2>✨ Emoji packs</h2>" + body + "<footer>Remove one with /rmpack name, or all with /clearpacks.</footer>")


async def cmd_rmpack(update, ctx):
    if update.effective_user.id != OWNER_ID:
        return
    name = (ctx.args[0] if ctx.args else "").rstrip("/").split("/")[-1]
    if STORE.meta.get("packs", {}).pop(name, None) is None:
        return await say(update, "<p>Pack not found. See /packs for the names.</p>")
    STORE.dirty.add("_meta")
    apply_packs()
    await say(update, f"<h3>✅ Removed</h3><p>{len(POOL)} emoji left in the pool.</p>")


async def cmd_clearpacks(update, ctx):
    if update.effective_user.id != OWNER_ID:
        return
    STORE.meta["packs"] = {}
    STORE.dirty.add("_meta")
    apply_packs()
    await say(update, "<h3>✅ Cleared</h3><p>I will use the built-in emoji again.</p>")


async def cmd_botstats(update, ctx):
    if update.effective_user.id != OWNER_ID:
        return
    people = sum(len(d["members"]) for d in STORE.docs.values())
    runs = sum(d["stats"]["runs"] for d in STORE.docs.values())
    tagged = sum(d["stats"]["tagged"] for d in STORE.docs.values())
    await say(update, "<h2>📌 Bot stats</h2>" + table(["Groups", "Users", "Members known", "Tag runs", "People tagged"], [[len(STORE.docs), len(STORE.users), people, runs, tagged]]))


# ------------------------------------------------------------------ buttons and tracking
async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    data, chat, user, msg = q.data, q.message.chat, q.from_user, q.message
    if data in ("start", "help"):
        text, kb = start_screen() if data == "start" else help_screen()
        await q.answer()
        return await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    if data == "close":
        await q.answer()
        try:
            return await msg.delete()
        except TelegramError:
            return
    if data == "stop":
        run = RUNS.get(chat.id)
        if not run:
            return await q.answer("Nothing is running.", show_alert=True)
        if user.id != run.starter and not await is_admin(ctx, chat, user):
            return await q.answer("Only admins can stop this.", show_alert=True)
        run.stop = True
        return await q.answer("Stopping after the current batch.")
    if data == "vc":
        await q.answer()
        return await launch(update, ctx, "all", "vc", "Voice chat call")
    if data == "settings" or data.startswith("set:"):
        if chat.type not in GROUPS:
            return await q.answer("Open settings inside a group.", show_alert=True)
        if not await is_admin(ctx, chat, user):
            return await q.answer("Only admins can change settings.", show_alert=True)
        doc = STORE.touch(chat)
        if data.startswith("set:"):
            _, key, value = data.split(":")
            if key not in SETTING_TEXT:
                return await q.answer()
            doc["settings"][key] = (value == "1") if key in ("admins_only", "done_msg", "del_cmd", "vc_announce") else float(value) if key == "delay" else int(value)
            STORE.changed(chat.id)
        text, kb = settings_screen(doc)
        await q.answer("Saved." if data.startswith("set:") else None)
        try:
            await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except BadRequest:
            pass
        return
    await q.answer()


async def track(update: Update, ctx):
    m, chat = update.effective_message, update.effective_chat
    if not m or chat.type not in GROUPS:
        return
    STORE.touch(chat)
    if m.from_user and not (m.sender_chat and m.sender_chat.id != chat.id) and m.from_user.id != 777000:
        STORE.seen(chat.id, m.from_user)
    if m.reply_to_message and m.reply_to_message.from_user and not m.reply_to_message.sender_chat:
        STORE.seen(chat.id, m.reply_to_message.from_user)
    for u in m.new_chat_members or []:
        STORE.seen(chat.id, u)
    if m.left_chat_member:
        STORE.forget(chat.id, m.left_chat_member.id)


async def on_member(update: Update, ctx):
    cm = update.chat_member
    if cm.chat.type not in GROUPS:
        return
    status, user = cm.new_chat_member.status, cm.new_chat_member.user
    if status in ("left", "kicked"):
        STORE.forget(cm.chat.id, user.id)
    else:
        STORE.seen(cm.chat.id, user)


async def on_my_member(update: Update, ctx):
    cm = update.my_chat_member
    chat, new, old = cm.chat, cm.new_chat_member.status, cm.old_chat_member.status
    if chat.type == ChatType.PRIVATE:
        if new == "kicked":
            STORE.users.pop(str(chat.id), None)
        return
    if chat.type not in GROUPS or new not in ("member", "administrator") or old not in ("left", "kicked"):
        return
    STORE.touch(chat)
    STORE.changed(chat.id)
    text = (f"<h2>👋 Thanks for adding {esc(BOT_NAME)}</h2><blockquote><b>Quick start</b><br>1. Make me an admin, so I can see new members<br>"
            "2. Send <code>/all</code> to tag everyone<br>3. Open /settings to choose who can tag</blockquote>"
            "<footer>I tag 5 people per message. Members can use /optout to stay out.</footer>")
    kb = InlineKeyboardMarkup([[btn("Help", "help", "💡", "primary"), btn("Settings", "settings", "⚙", "primary")]] + support_rows()[:1])
    try:
        await ctx.bot.send_message(chat.id, text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except TelegramError:
        log.info("Could not greet %s", chat.id)


async def on_voice_chat(update: Update, ctx):
    m, chat = update.effective_message, update.effective_chat
    if chat.type not in GROUPS:
        return
    for u in (m.video_chat_participants_invited.users if m.video_chat_participants_invited else []):
        STORE.seen(chat.id, u)
    if not STORE.chat(chat.id)["settings"]["vc_announce"]:
        return
    if m.video_chat_started:
        text = "<h2>🎵 Voice chat started</h2><blockquote>Want everyone to join? Tap the button to call all members.</blockquote>"
        kb = InlineKeyboardMarkup([[btn("Call everyone", "vc", "🎵", "success")]])
    elif m.video_chat_ended:
        text, kb = f"<h2>💤 Voice chat ended</h2><p>It lasted {clock(m.video_chat_ended.duration)}.</p>", None
    else:
        return
    try:
        await ctx.bot.send_message(chat.id, text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except TelegramError:
        pass


async def on_error(update, ctx):
    log.error("Update caused an error", exc_info=ctx.error)


# ------------------------------------------------------------------ startup
async def upload_banner(bot):
    path = os.path.join(BASE, "assets", "banner.png")
    if not os.path.exists(path) or not STORAGE_CHAT:
        return
    digest = hashlib.md5(open(path, "rb").read()).hexdigest()
    if STORE.meta.get("banner_hash") == digest and STORE.meta.get("banner"):
        STATE["banner"] = STORE.meta["banner"]
        return
    try:
        sent = await bot.send_photo(STORAGE_CHAT, open(path, "rb"), caption="Start banner (saved once, you can delete this message).")
        STATE["banner"] = STORE.meta["banner"] = sent.photo[-1].file_id
        STORE.meta["banner_hash"] = digest
        STORE.dirty.add("_meta")
    except TelegramError:
        log.warning("Banner not uploaded. The owner must press /start in private chat once, then restart the bot.")


async def post_init(app: Application):
    STATE["username"] = app.bot.username
    await mtproto.start(TOKEN)
    await load_packs(app.bot)
    await upload_banner(app.bot)
    app.create_task(STORE.autosave())
    await app.bot.set_my_commands([BotCommand(c, d) for c, d in [
        ("start", "Welcome"), ("help", "All commands"), ("all", "Tag everyone"), ("utag", "Tag everyone with your text"),
        ("admins", "Tag admins"), ("members", "Tag non-admin members"), ("bots", "Tag bots"), ("vctag", "Call everyone to voice chat"),
        ("rtag", "Random message to everyone"), ("gm", "Good morning tag"), ("gn", "Good night tag"), ("stop", "Stop tagging"),
        ("settings", "Group settings"), ("optout", "Leave the tag list"), ("chatinfo", "Group info"), ("sync", "Read all members")]])


async def post_shutdown(app: Application):
    await mtproto.stop()
    await STORE.flush()


def health_server():
    port = os.getenv("PORT")
    if not port:
        return

    class OK(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, *a):
            pass

    threading.Thread(target=HTTPServer(("0.0.0.0", int(port)), OK).serve_forever, daemon=True).start()


def main():
    if not TOKEN:
        raise SystemExit("Set BOT_TOKEN in your environment.")
    health_server()
    app = Application.builder().bot(rich.RichBot(TOKEN)).post_init(post_init).post_shutdown(post_shutdown).build()
    for name, (kind, cat, title) in COMMANDS.items():
        app.add_handler(CommandHandler(name, tag_command(kind, cat, title)))
    for name, fn in (("start", cmd_start), ("help", cmd_help), ("stop", cmd_stop), ("cancel", cmd_stop), ("settings", cmd_settings), ("sync", cmd_sync),
                     ("chatinfo", cmd_chatinfo), ("stats", cmd_chatinfo), ("id", cmd_id), ("ping", cmd_ping),
                     ("broadcast", cmd_broadcast), ("addpack", cmd_addpack), ("emojipack", cmd_addpack), ("packs", cmd_packs),
                     ("rmpack", cmd_rmpack), ("clearpacks", cmd_clearpacks), ("botstats", cmd_botstats)):
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CommandHandler("optout", lambda u, c: cmd_opt(u, c, True)))
    app.add_handler(CommandHandler("optin", lambda u, c: cmd_opt(u, c, False)))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(ChatMemberHandler(on_member, ChatMemberHandler.CHAT_MEMBER))
    app.add_handler(ChatMemberHandler(on_my_member, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(MessageHandler(filters.StatusUpdate.VIDEO_CHAT_STARTED | filters.StatusUpdate.VIDEO_CHAT_ENDED
                                   | filters.StatusUpdate.VIDEO_CHAT_PARTICIPANTS_INVITED, on_voice_chat), group=1)
    app.add_handler(MessageHandler(filters.ChatType.GROUPS, track), group=5)
    app.add_error_handler(on_error)
    log.info("%s started", BOT_NAME)
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
