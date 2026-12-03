"""D&D content: the SRD 5.1's (``data/*.json``, built in) and the GM's own
(table ``system_content``). The GM's entry replaces the built-in one of the
same name; deleting it brings the built-in one back."""
from __future__ import annotations

import functools
import json
from datetime import datetime, timezone
from pathlib import Path

from . import equipment, features, monsters, rules

try:
    from database import is_admin_role
except ImportError:                       # (imported as app.systems)
    from ...database import is_admin_role

SYSTEM = "dnd5e"
MONSTER = "monstro"
KINDS = {"magia": "Magias", "item": "Itens", MONSTER: "Monstros", "raca": "Raças", "classe": "Classes",
         "subclasse": "Subclasses", "antecedente": "Antecedentes", "talento": "Talentos"}
_FILES = {"magia": "magias", "item": "itens", MONSTER: "monstros"}
DATA = Path(__file__).resolve().parent / "data"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text_entry(source):
    source = rules._dict(source)
    return {"nome": rules._text(source.get("nome"), 60), "classe": rules._text(source.get("classe"), 60),
            "pericias": [key for key in rules._list(source.get("pericias"))
                         if isinstance(key, str) and key in rules.SKILLS],
            "texto": rules._text(source.get("texto"), 8000)}


def normalize(kind, data):
    """Any data of that kind as a clean entry."""
    data = rules._dict(data)
    if kind == "magia":
        classes = [key for key in rules._list(data.get("classes")) if isinstance(key, str)][:20]
        return {**rules._spell(data), "classes": classes}
    if kind == "item":
        return {**rules._item(data), "categoria_item": rules._text(data.get("categoria_item"), 30),
                "preco": rules._text(data.get("preco"), 20)}
    if kind == MONSTER:
        return monsters.normalize(data)
    if kind == "raca":
        return rules.race_def(data)
    if kind == "classe":
        return rules.class_def(data)
    return _text_entry(data)


@functools.lru_cache(maxsize=None)
def builtin(kind):
    """{plain name: (name, entry)} of the SRD's content of that kind."""
    found = {}
    if kind in _FILES:
        with open(DATA / f"{_FILES[kind]}.json", encoding="utf-8") as source:
            for entry in json.load(source):
                found[rules.plain(entry["nome"])] = (entry["nome"], normalize(kind, entry))
        if kind == "item":
            for key in (*equipment.WEAPONS, *equipment.ARMOR):
                made = {**equipment.make(key), "categoria_item": "arma" if key in equipment.WEAPONS else "armadura"}
                found[rules.plain(made["nome"])] = (made["nome"], normalize(kind, made))
    elif kind in ("antecedente", "talento"):
        for name, entry in (features.BACKGROUNDS if kind == "antecedente" else features.FEATS).items():
            found[rules.plain(name)] = (name, normalize(kind, {**entry, "nome": name}))
    elif kind == "subclasse":
        for key, item in rules.CLASSES.items():
            name = item["subclasse"]
            found[rules.plain(name)] = (name, normalize(kind, {"nome": name, "classe": key}))
    return found


def summary(kind, entry):
    if kind == "magia":
        level = f"{entry['circulo']}º círculo" if entry["circulo"] else "truque"
        return f"{level} · {entry['escola']}" + (" · concentração" if entry["concentracao"] else "") \
            + (" · ritual" if entry["ritual"] else "")
    if kind == "item":
        return " · ".join(text for text in (entry["categoria_item"], entry["preco"],
                                            "sintonia" if entry["requer_sintonia"] else "") if text)
    if kind == MONSTER:
        return monsters.summary(entry)
    if kind == "raca":
        return ", ".join(f"{key.upper()} {value:+d}" for key, value in entry["bonus"].items())
    if kind == "classe":
        return f"d{entry['dado']}" + (f" · conjura ({entry['conjura']})" if entry["conjura"] else "")
    return rules.CLASSES[entry["classe"]]["nome"] if entry["classe"] in rules.CLASSES else entry["classe"]


class Content:
    """The content a database has. Everyone reads it (monsters: only the GM);
    only the GM changes it."""

    def __init__(self, database):
        self.db = database

    @staticmethod
    def _viewer(con, actor_id):
        row = con.execute("SELECT role, active, display_name FROM users WHERE id=?", (int(actor_id),)).fetchone()
        if not row or not row["active"]:
            raise PermissionError("Unknown or inactive account.")
        return is_admin_role(row["role"]), str(row["display_name"])

    def _gm(self, con, actor_id):
        admin, name = self._viewer(con, actor_id)
        if not admin:
            raise PermissionError("Só o mestre muda o conteúdo.")
        return name

    @staticmethod
    def _kind(kind):
        if kind not in KINDS:
            raise ValueError("Esse tipo de conteúdo não existe.")
        return kind

    @staticmethod
    def _own(con, kind):
        rows = con.execute("SELECT * FROM system_content WHERE system=? AND kind=? ORDER BY id", (SYSTEM, kind)).fetchall()
        found = {}
        for row in rows:
            try:
                data = json.loads(row["data_json"])
            except (TypeError, ValueError):
                data = {}
            found[rules.plain(row["name"])] = (row, normalize(kind, data))
        return found

    @staticmethod
    def _pack(kind, name, entry, row=None, replaces=False):
        return {"id": int(row["id"]) if row is not None else None, "name": str(name), "kind": kind,
                "source": "custom" if row is not None else "srd", "replaces": replaces,
                "version": int(row["version"]) if row is not None else None, "data": entry,
                "summary": summary(kind, entry)}

    def list(self, kind, actor_id):
        self._kind(kind)
        with self.db.connect() as con:
            admin, _name = self._viewer(con, actor_id)
            if kind == MONSTER and not admin:
                raise PermissionError("Só o mestre abre o bestiário.")
            own = self._own(con, kind)
        known = builtin(kind)
        result = [self._pack(kind, name, entry) for plain, (name, entry) in known.items() if plain not in own]
        result += [self._pack(kind, row["name"], entry, row, plain in known) for plain, (row, entry) in own.items()]
        return sorted(result, key=lambda item: rules.plain(item["name"]))

    @classmethod
    def find(cls, con, kind, name):
        """One entry by its name, on an open connection (None when unknown)."""
        plain = rules.plain(name)
        own = cls._own(con, kind).get(plain)
        if own:
            return cls._pack(kind, own[0]["name"], own[1], own[0])
        known = builtin(kind).get(plain)
        return cls._pack(kind, *known) if known else None

    def save(self, kind, name, data, actor_id, entry_id=None, version=None):
        """Add one (over a built-in name: it replaces it), or change ``entry_id``."""
        self._kind(kind)
        name = str(name or "").strip()
        if not name or len(name) > 60:
            raise ValueError("O nome tem de 1 a 60 letras.")
        text = json.dumps(normalize(kind, {**rules._dict(data), "nome": name}), ensure_ascii=False)
        with self.db.connect() as con:
            who = self._gm(con, actor_id)
            for plain, (row, _entry) in self._own(con, kind).items():
                if plain == rules.plain(name) and (entry_id is None or int(row["id"]) != int(entry_id)):
                    raise ValueError("Já existe um com esse nome.")
            if entry_id is None:
                cursor = con.execute(
                    "INSERT INTO system_content(system,kind,name,data_json,source,version,updated_at,updated_by) "
                    "VALUES(?,?,?,?,'custom',1,?,?) RETURNING id", (SYSTEM, kind, name, text, _now(), who))
                entry_id = int(cursor.fetchone()[0])
            else:
                row = con.execute("SELECT * FROM system_content WHERE id=? AND system=? AND kind=?",
                                  (int(entry_id), SYSTEM, kind)).fetchone()
                if not row:
                    raise ValueError("Isso não está mais no conteúdo.")
                if version is not None and int(row["version"]) != int(version):
                    raise ValueError("Mudou enquanto você editava: abra de novo.")
                con.execute("UPDATE system_content SET name=?, data_json=?, version=version+1, updated_at=?, "
                            "updated_by=? WHERE id=?", (name, text, _now(), who, int(entry_id)))
            return self.find(con, kind, name)

    def delete(self, kind, entry_id, actor_id):
        """What sheets and pins already have stays theirs."""
        if entry_id is None:
            raise ValueError("O conteúdo do SRD não se apaga: edite-o, e a sua versão vale no lugar.")
        with self.db.connect() as con:
            self._gm(con, actor_id)
            con.execute("DELETE FROM system_content WHERE id=? AND system=? AND kind=?",
                        (int(entry_id), SYSTEM, self._kind(kind)))


class Bestiary:
    """The monsters of a database (GM only)."""

    def __init__(self, database):
        self.content = Content(database)
        self.db = database

    def list(self, actor_id):
        return self.content.list(MONSTER, actor_id)

    def save(self, name, data, actor_id, entry_id=None, version=None):
        return self.content.save(MONSTER, name, data, actor_id, entry_id, version)

    def delete(self, entry_id, actor_id):
        self.content.delete(MONSTER, entry_id, actor_id)

    @staticmethod
    def pick(con, name):
        found = Content.find(con, MONSTER, name)
        if found is None:
            raise ValueError("Esse monstro não está mais no bestiário.")
        return found
