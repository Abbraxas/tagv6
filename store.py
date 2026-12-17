"""Saves groups, members and settings. JSON file by default, MongoDB when MONGODB_URI is set."""
import asyncio
import json
import logging
import os
import tempfile
import time
import unicodedata

log = logging.getLogger("store")
DEFAULTS = {"admins_only": True, "size": 5, "delay": 3.0, "done_msg": True, "del_cmd": False, "vc_announce": True}
FILLERS = set("\u2800\u3164\u115f\u1160\uffa0\u200b\u2060\ufeff\u00ad")


def clean_name(user, fallback="Member") -> str:
    """The Telegram name as the person wrote it. Invisible names fall back to @username."""
    raw = " ".join(x for x in (user.first_name, getattr(user, "last_name", None)) if x)
    name = " ".join("".join(c for c in raw if c not in FILLERS and unicodedata.category(c) != "Cc").split())
    if any(not c.isspace() and unicodedata.category(c) not in ("Zs", "Mn", "Me", "Cf") for c in name):
        return name[:40]
    return f"@{user.username}" if getattr(user, "username", None) else fallback


class Store:
    def __init__(self, path="data.json", mongo_uri=None):
        self.path, self.docs, self.users, self.meta, self.dirty, self.coll = path, {}, {}, {}, set(), None
        if mongo_uri:
            from pymongo import MongoClient
            self.coll = MongoClient(mongo_uri, serverSelectionTimeoutMS=15000)["tagger"]["docs"]
        self._load()

    def _put(self, key, doc):
        if key == "_users":
            self.users = doc.get("u", {})
        elif key == "_meta":
            self.meta = doc.get("m", {})
        else:
            self.docs[key] = doc

    def _load(self):
        if self.coll is not None:
            for doc in self.coll.find({}):
                self._put(str(doc.pop("_id")), doc)
        elif os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                for key, doc in json.load(f).items():
                    self._put(key, doc)
        log.info("Loaded %s groups and %s users", len(self.docs), len(self.users))

    # ---- groups
    def chat(self, chat_id) -> dict:
        doc = self.docs.setdefault(str(chat_id), {"title": "", "members": {}, "optout": [], "stats": {"runs": 0, "tagged": 0}, "settings": {}})
        for k, v in DEFAULTS.items():
            doc["settings"].setdefault(k, v)
        return doc

    def touch(self, chat):
        doc = self.chat(chat.id)
        if doc["title"] != (chat.title or ""):
            doc["title"] = chat.title or ""
            self.dirty.add(str(chat.id))
        return doc

    def seen(self, chat_id, user):
        if user.is_bot and user.id == 0:
            return
        doc, uid, name = self.chat(chat_id), str(user.id), clean_name(user)
        old = doc["members"].get(uid)
        if old and old[0] == name and time.time() - old[2] < 3600:
            return
        doc["members"][uid] = [name, int(user.is_bot), int(time.time())]
        self.dirty.add(str(chat_id))

    def forget(self, chat_id, uid):
        if self.chat(chat_id)["members"].pop(str(uid), None):
            self.dirty.add(str(chat_id))

    def changed(self, chat_id):
        self.dirty.add(str(chat_id))

    def add_user(self, user):
        self.users[str(user.id)] = [clean_name(user), int(time.time())]
        self.dirty.add("_users")

    # ---- saving
    def _doc(self, key):
        return {"u": self.users} if key == "_users" else {"m": self.meta} if key == "_meta" else self.docs.get(key)

    async def flush(self):
        keys, self.dirty = list(self.dirty), set()
        if not keys:
            return
        try:
            if self.coll is not None:
                payload = {k: json.loads(json.dumps(self._doc(k))) for k in keys if self._doc(k) is not None}
                await asyncio.to_thread(lambda: [self.coll.replace_one({"_id": k}, d, upsert=True) for k, d in payload.items()])
            else:
                data = json.dumps({**self.docs, "_users": {"u": self.users}, "_meta": {"m": self.meta}}, ensure_ascii=False)
                await asyncio.to_thread(self._write_file, data)
        except Exception:
            self.dirty.update(keys)
            log.exception("Saving failed, will retry")

    def _write_file(self, data):
        folder = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=folder)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, self.path)

    async def autosave(self):
        while True:
            await asyncio.sleep(20)
            await self.flush()
