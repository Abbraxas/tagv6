# Axiom Tagger
A **user tagger** for Telegram groups. It mentions people, never itself. Built on Bot API 10.5 rich messages: in-message colour buttons, rich text and premium emoji only.

## What it does
- `/all` tags every member, `/utag text` tags everyone with your own text, or reply to a message with `/all`.
- `/admins`, `/members` (non-admins), `/bots`, `/vctag` (voice chat call), `/rtag` (everyone, a different random message each time), `/rpick 5` (5 random people), `/call` (invite everyone to the group chat).
- Greeting tags with a different line every message: `/gm /ga /ge /gn /hi /wake /funny /love /motivate /weekend /food /game /party`.
- **5 people per message** (4 or 5 in `/settings`), a start message, a progress message with a Stop button, and a "Tagging complete" summary.
- `/sync`, `/settings` panel, `/optout` and `/optin`, `/chatinfo`, `/stop`, voice chat alerts, owner `/broadcast` and `/botstats`.
- 258 tag lines live in `data/messages.json`. Add your own lines there.

## Important: tagging every member
The normal Bot API cannot list group members. Without full sync the bot tags only people it has **seen** (admins, people who chatted or joined), so in a big quiet group it may tag only a few.
**Fix: turn on full sync.** Open https://my.telegram.org, log in, choose *API development tools*, create an app, then set `API_ID` and `API_HASH` next to your `BOT_TOKEN`. The bot then reads the whole member list with its own token. Requirements: the bot must be an **admin** of the group. Use `/sync` to check, it shows "Total members" and "Known to me".
Telegram gives bots no list of who is inside a voice chat, so `/vctag` calls all known members.

## Premium emoji packs
Send `/addpack https://t.me/addemoji/PackName` as the owner (several links work). Every tag then uses random emoji from **all** your packs, and a new random one for each person. Or set `EMOJI_PACKS` in `.env`. Normal emoji inside people's names are removed from tags (set `KEEP_NAME_EMOJI=1` to keep them).

## Setup
1. Create a bot in @BotFather. The account that owns the bot needs Telegram Premium for premium emoji.
2. Copy `.env.example` to `.env` and fill it.
3. `pip install -r requirements.txt` then `python tagger_bot.py`
4. Press `/start` in a private chat once (this uploads the start image), then add the bot to a group as admin.

## Hosting (Python 3.15)
Set `BOT_TOKEN`, `OWNER_ID`, `API_ID`, `API_HASH`, `MONGODB_URI` (and the support links) on every host. If a host does not support 3.15 yet, change `.python-version` and the `Dockerfile` to 3.14.
- **Heroku:** deploy, then turn the `worker` dyno on. `app.json` has no dyno size, so your account default is used.
- **VPS:** `docker compose up -d --build`
- **Railway:** new project from the repo. `railway.json` uses the Dockerfile.
- **Koyeb:** create a service from the repo using the Dockerfile. Set the port to 8000 and add the variable `PORT=8000`.
- **Render:** `render.yaml` creates a free web service. It sleeps without traffic, so ping its URL every 5 minutes, or change `type` to `worker`.

Run only one copy of the bot at a time.
