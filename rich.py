"""Sends every message as a Bot API rich message: in-message coloured buttons, premium emoji only."""
import html
import re

from telegram import Message
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ExtBot

from ui import IDS

EMOJI = re.compile("(?:[\U0001F000-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF\u2190-\u21FF][\uFE0F\u200D\u20E3]*)+")
ONE = re.compile("[^\uFE0F\u200D\u20E3]")
# user mentions are kept exactly as written: a person's name may contain emoji and must not be changed
KEEP = re.compile(r'(<a href="tg://user\?id=-?\d+">.*?</a>|<pre.*?</pre>|<code.*?</code>|<tg-emoji.*?</tg-emoji>|<[^>]+>)', re.S)
IMAGE = re.compile(r'<img[^>]*tg://photo[^>]*/?>')
TAG_EMOJI = re.compile(r"<tg-emoji[^>]*>.*?</tg-emoji> ?", re.S)


def strip(text: str) -> str:
    return EMOJI.sub("", text or "").strip()


def _custom(m):
    return "".join(f'<tg-emoji emoji-id="{IDS[ch]}">{ch}</tg-emoji>' for ch in ONE.findall(m.group(0)) if ch in IDS)


def convert(text: str) -> str:
    parts = KEEP.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = EMOJI.sub(_custom, parts[i]).replace("\n", "<br>")
    return "".join(parts)


def classic(text: str) -> str:
    """Captions and classic messages: premium emoji only, real newlines kept."""
    parts = KEEP.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = EMOJI.sub(_custom, parts[i])
    return "".join(parts)


def button(b) -> str:
    extra = b.api_kwargs or {}
    label = convert(html.escape(b.text, quote=False))
    cid = extra.get("icon_custom_emoji_id")
    if cid:
        label = f'<tg-emoji emoji-id="{cid}">\u2B50</tg-emoji> {label}'
    style = extra.get("style") or "primary"
    if b.url:
        return f'<tg-button type="url" style="{style}" url="{html.escape(b.url)}">{label}</tg-button>'
    return f'<tg-button type="callback_data" style="{style}" data="{html.escape(b.callback_data)}">{label}</tg-button>'


def render(text, parse_mode, markup) -> str:
    body = convert(text if parse_mode else html.escape(text, quote=False))
    for row in (markup.inline_keyboard if markup else []):
        body += '<tg-button-row align="center">' + "".join(map(button, row)) + "</tg-button-row>"
    return body


class RichBot(ExtBot):
    async def _rich(self, method: str, body: str, data: dict):
        data = {k: v for k, v in data.items() if v is not None}
        attempts = [body]
        no_img = IMAGE.sub("", body)
        for variant in (no_img, TAG_EMOJI.sub("", no_img)):       # if something is refused, retry simpler
            if variant != attempts[-1]:
                attempts.append(variant)
        for n, variant in enumerate(attempts):
            try:
                return await self.do_api_request(method, api_kwargs={**data, "rich_message": {"html": variant}}, return_type=Message)
            except BadRequest as err:
                if "not modified" in str(err).lower() or n == len(attempts) - 1:
                    raise

    async def send_message(self, chat_id, text, parse_mode=None, reply_markup=None, message_thread_id=None,
                           reply_parameters=None, disable_notification=None, rich_mode=True, **kwargs):
        if not rich_mode:
            return await super().send_message(chat_id, classic(text), parse_mode=ParseMode.HTML, reply_markup=reply_markup,
                                              message_thread_id=message_thread_id, reply_parameters=reply_parameters,
                                              disable_notification=disable_notification)
        return await self._rich("sendRichMessage", render(text, parse_mode, reply_markup), dict(
            chat_id=chat_id, message_thread_id=message_thread_id, reply_parameters=reply_parameters,
            disable_notification=disable_notification))

    async def edit_message_text(self, text, chat_id=None, message_id=None, inline_message_id=None, parse_mode=None,
                                reply_markup=None, **kwargs):
        return await self._rich("editMessageText", render(text, parse_mode, reply_markup), dict(
            chat_id=chat_id, message_id=message_id, inline_message_id=inline_message_id))

    async def answer_callback_query(self, callback_query_id, text=None, *args, **kwargs):
        return await super().answer_callback_query(callback_query_id, strip(text) if text else None, *args, **kwargs)
