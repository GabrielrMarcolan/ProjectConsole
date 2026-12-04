"""Which icon an arsenal item gets (pure: no Qt). ``qt_icons`` draws them; the
phone service sends the key (``icon_key``) and the phone shows the same drawing.

``auto_icon(name)`` picks an icon from the item's name (Portuguese keywords,
matching the starter catalog); the GM can override it per item (``icon``).
"""
from __future__ import annotations

import unicodedata

ICON_CHOICES = (
    ("", "Auto (from name)"),
    ("gps", "Locator / GPS"),
    ("radio", "Radio / comms"),
    ("laptop", "Notebook"),
    ("mask", "Gas mask"),
    ("orb", "Energy / suppressor"),
    ("camera", "Camera"),
    ("pistol", "Firearm"),
    ("blade", "Blade"),
    ("armor", "Body armor"),
    ("flashlight", "Flashlight"),
    ("taser", "Shock weapon"),
    ("grenade", "Grenade"),
    ("kit", "Kit / box"),
)
ICON_KEYS = tuple(key for key, _label in ICON_CHOICES if key)

_KEYWORDS = (
    ("localizador", "gps"), ("gps", "gps"), ("positioning", "gps"),
    ("radio", "radio"), ("comunicacao", "radio"),
    ("notebook", "laptop"), ("laptop", "laptop"),
    ("mascara", "mask"), ("gas", "mask"),
    ("supressor", "orb"), ("energia", "orb"),
    ("camera", "camera"), ("dslr", "camera"),
    ("choque", "taser"), ("taser", "taser"),
    ("arma de fogo", "pistol"), ("calibre", "pistol"), ("pistola", "pistol"), ("rifle", "pistol"),
    ("arma branca", "blade"), ("faca", "blade"), ("espada", "blade"), ("lamina", "blade"),
    ("protecao", "armor"), ("colete", "armor"), ("armadura", "armor"),
    ("lanterna", "flashlight"),
    ("granada", "grenade"),
)


def _plain(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return text.lower()


def auto_icon(name):
    plain = _plain(name)
    for keyword, icon in _KEYWORDS:
        if keyword in plain:
            return icon
    return "kit"


def icon_for(item):
    chosen = str((item or {}).get("icon") or "").strip().lower()
    return chosen if chosen in ICON_KEYS else auto_icon((item or {}).get("name"))
