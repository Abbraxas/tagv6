"""Loads the one-line tag messages from data/messages.json."""
import json
import os
import random

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "messages.json"), encoding="utf-8") as f:
    DATA = json.load(f)
CATEGORIES = list(DATA)


MIX = ["call", "general", "hello", "funny", "love", "game", "party"]      # what /rtag draws from


class Picker:
    """Gives a different line each time, and only repeats after the whole list was used.
    The category "random" mixes several themes; `last_cat` tells which theme the last line came from."""

    def __init__(self, category):
        self.category = category
        self.pool = [(c, l) for c in MIX for l in DATA[c]] if category == "random" else [(category if category in DATA else "general", l) for l in DATA.get(category) or DATA["general"]]
        self.left, self.last_cat = [], category

    def next(self) -> str:
        if not self.left:
            self.left = random.sample(self.pool, len(self.pool))
        self.last_cat, line = self.left.pop()
        return line
