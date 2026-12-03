"""D&D sheets in the database (table ``system_sheets``). A sheet belongs to
an LSH account: its player sees and edits their own, the GM all of them.
A locked sheet is edited by the GM only; playing with it (PV, slots, rests,
rolls) goes on."""
from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime, timezone

from . import rules
from .content import Content

try:
    from database import is_admin_role
except ImportError:                       # (imported as app.systems)
    from ...database import is_admin_role

SYSTEM = "dnd5e"
MAX_IMAGE = 1_000_000
# What playing changes (PV, slots, lists...): never part of editing the form.
PLAY_KEYS = ("pv_atual", "pv_temp", "testes_morte", "espacos_usados", "pacto_usado", "dados_vida_usados",
             "concentracao", "moedas", "inventario", "magias", "recursos")


class SheetConflict(ValueError):
    """Someone saved the sheet meanwhile."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SheetService:
    def __init__(self, database, rng=None):
        self.db = database
        self.rng = rng

    # -- access
    @staticmethod
    def _viewer(con, user_id):
        row = con.execute("SELECT id, role, active, display_name FROM users WHERE id=?", (int(user_id),)).fetchone()
        if not row or not row["active"]:
            raise PermissionError("Unknown or inactive account.")
        return {"id": int(row["id"]), "admin": is_admin_role(row["role"]), "name": str(row["display_name"])}

    def _row(self, con, sheet_id, viewer, lock=False):
        sql = "SELECT * FROM system_sheets WHERE id=? AND system=?"
        if lock and getattr(self.db, "is_postgres", False):
            sql += " FOR UPDATE"
        row = con.execute(sql, (int(sheet_id), SYSTEM)).fetchone()
        if not row:
            raise ValueError("Ficha não encontrada.")
        row = dict(row)
        if not viewer["admin"] and row["owner_user_id"] != viewer["id"]:
            raise PermissionError("Essa ficha não é sua.")
        return row

    @staticmethod
    def _data(row):
        try:
            return rules.normalize(json.loads(row["data_json"]))
        except (TypeError, ValueError):
            return rules.normalize({})

    def _pack(self, row, viewer):
        data = self._data(row)
        return {"id": int(row["id"]), "name": str(row["name"]), "owner_user_id": row["owner_user_id"],
                "principal": bool(row["principal"]), "locked": bool(row["locked"]), "version": int(row["version"]),
                "data": data, "derived": rules.derived(data), "title": rules.title(data),
                "can_edit": viewer["admin"] or not row["locked"]}

    @staticmethod
    def _complete(con, data):
        """The GM's races / classes a sheet uses, when it doesn't carry them
        yet (the sheet keeps its own copy from then on)."""
        data = dict(rules._dict(data))
        own = {field: dict(rules._dict(rules._dict(data.get("proprias")).get(field))) for field in ("racas", "classes")}
        wanted = {"racas": [data.get("raca")],
                  "classes": [rules._dict(item).get("classe") for item in rules._list(data.get("classes"))]}
        for field, kind in (("racas", "raca"), ("classes", "classe")):
            missing = [key for key in wanted[field] if isinstance(key, str) and key.startswith("x_") and key not in own[field]]
            if missing:
                for row, entry in Content._own(con, kind).values():
                    if rules.own_key(row["name"]) in missing:
                        own[field][rules.own_key(row["name"])] = entry
        return {**data, "proprias": own}

    def _write(self, con, row, data, viewer):
        con.execute("UPDATE system_sheets SET data_json=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
                    (json.dumps(rules.normalize(data), ensure_ascii=False), _now(), viewer["name"], int(row["id"])))
        return self._pack(dict(con.execute("SELECT * FROM system_sheets WHERE id=?", (int(row["id"]),)).fetchone()),
                          viewer)

    def _change(self, sheet_id, actor_id, change, editing=False):
        """``change(data)`` on the stored sheet. (sheet, what change returned)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, viewer, lock=True)
            if editing and row["locked"] and not viewer["admin"]:
                raise PermissionError("O mestre trancou essa ficha.")
            data = self._data(row)
            result = change(data)
            return self._write(con, row, data, viewer), result

    # -- reading
    def list(self, viewer_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            sql, values = "SELECT * FROM system_sheets WHERE system=?", [SYSTEM]
            if not viewer["admin"]:
                sql += " AND owner_user_id=?"
                values.append(viewer["id"])
            rows = con.execute(sql + " ORDER BY LOWER(name)", tuple(values)).fetchall()
            return [self._pack(dict(row), viewer) for row in rows]

    def get(self, sheet_id, viewer_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            return self._pack(self._row(con, sheet_id, viewer), viewer)

    def main_sheet(self, user_id):
        own = [sheet for sheet in self.list(user_id) if sheet["owner_user_id"] == int(user_id)]
        return next((sheet for sheet in own if sheet["principal"]), own[0] if own else None)

    def find(self, name, viewer_id):
        wanted = rules.plain(name)
        return next((sheet for sheet in self.list(viewer_id) if rules.plain(sheet["name"]) == wanted), None)

    def user_for_discord(self, discord_id):
        with self.db.connect() as con:
            row = con.execute("SELECT id FROM users WHERE discord_id=? AND active=1", (str(discord_id),)).fetchone()
        return int(row["id"]) if row else None

    def token(self):
        """Changes whenever any sheet does (the bot's live panels)."""
        with self.db.connect() as con:
            row = con.execute("SELECT COUNT(*) AS n, COALESCE(SUM(version),0) AS v FROM system_sheets "
                              "WHERE system=?", (SYSTEM,)).fetchone()
        return f"{row['n']}:{row['v']}"

    # -- the pin's picture
    def set_image(self, sheet_id, image_b64, actor_id):
        """The sheet's picture on the battle map (PNG / JPEG, "" removes it)."""
        image_b64 = str(image_b64 or "")
        if len(image_b64) > MAX_IMAGE:
            raise ValueError("Essa imagem é grande demais.")
        if image_b64:
            try:
                head = base64.b64decode(image_b64, validate=True)[:8]
            except (binascii.Error, ValueError):
                raise ValueError("Isso não é uma imagem.") from None
            if not (head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8")):
                raise ValueError("A imagem do pino é PNG ou JPEG.")
        name, text = f"ficha-{int(sheet_id)}", json.dumps({"imagem": image_b64})
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            self._row(con, sheet_id, viewer)
            if con.execute("SELECT 1 FROM system_content WHERE system=? AND kind='imagem' AND name=?",
                           (SYSTEM, name)).fetchone():
                con.execute("UPDATE system_content SET data_json=?, version=version+1, updated_at=?, updated_by=? "
                            "WHERE system=? AND kind='imagem' AND name=?", (text, _now(), viewer["name"], SYSTEM, name))
            else:
                con.execute("INSERT INTO system_content(system,kind,name,data_json,source,version,updated_at,updated_by) "
                            "VALUES(?,'imagem',?,?,'custom',1,?,?)", (SYSTEM, name, text, _now(), viewer["name"]))

    def images(self, known):
        """{sheet id: {version, image}} of the pictures that aren't the version
        ``known`` says (only what changed travels)."""
        names = {f"ficha-{int(key)}": int(key) for key in known}
        if not names:
            return {}
        with self.db.connect() as con:
            rows = con.execute("SELECT name, version, data_json FROM system_content WHERE system=? AND kind='imagem' "
                               f"AND name IN ({','.join('?' for _ in names)})", (SYSTEM, *names)).fetchall()
        found = {}
        for row in rows:
            key, image = names[row["name"]], json.loads(row["data_json"]).get("imagem")
            if image and int(row["version"]) != int(known[key] or 0):
                found[key] = {"version": int(row["version"]), "image": image}
        return found

    # -- writing
    def create(self, name, data, actor_id, owner_user_id=None):
        name = str(name or "").strip()
        if not name or len(name) > 60:
            raise ValueError("O nome da ficha tem de 1 a 60 letras.")
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            owner = int(owner_user_id) if owner_user_id is not None else viewer["id"]
            if owner != viewer["id"] and not viewer["admin"]:
                raise PermissionError("Só o mestre cria fichas para outra pessoa.")
            names = {rules.plain(row["name"]) for row in con.execute(
                "SELECT name FROM system_sheets WHERE system=?", (SYSTEM,)).fetchall()}
            if rules.plain(name) in names:
                raise ValueError("Já existe uma ficha com esse nome.")
            first = not con.execute("SELECT COUNT(*) AS n FROM system_sheets WHERE system=? AND owner_user_id=?",
                                    (SYSTEM, owner)).fetchone()["n"]
            con.execute("INSERT INTO system_sheets(system,name,owner_user_id,principal,locked,data_json,version,"
                        "updated_at,updated_by) VALUES(?,?,?,?,0,?,1,?,?)",
                        (SYSTEM, name, owner, int(first),
                         json.dumps(rules.normalize(self._complete(con, data)), ensure_ascii=False),
                         _now(), viewer["name"]))
            row = con.execute("SELECT * FROM system_sheets WHERE system=? AND name=?", (SYSTEM, name)).fetchone()
            return self._pack(dict(row), viewer)

    def update(self, sheet_id, data, actor_id, version, base=None):
        """``base``: the data the editing started from. When only play changed
        meanwhile (a hit in the battle...), both are kept."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, viewer, lock=True)
            if row["locked"] and not viewer["admin"]:
                raise PermissionError("O mestre trancou essa ficha.")
            if int(row["version"]) != int(version):
                now = self._data(row)
                if base is None or any(now[key] != rules.normalize(base)[key] for key in now if key not in PLAY_KEYS):
                    raise SheetConflict("A ficha mudou enquanto você editava: recarregue e tente de novo.")
                data = {**data, **{key: now[key] for key in PLAY_KEYS}}
            return self._write(con, row, self._complete(con, data), viewer)

    def set_locked(self, sheet_id, locked, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if not viewer["admin"]:
                raise PermissionError("Só o mestre tranca fichas.")
            row = self._row(con, sheet_id, viewer, lock=True)
            con.execute("UPDATE system_sheets SET locked=? WHERE id=?", (int(bool(locked)), int(row["id"])))
            return self._pack(dict(row, locked=bool(locked)), viewer)

    def set_principal(self, sheet_id, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, viewer, lock=True)
            con.execute("UPDATE system_sheets SET principal=CASE WHEN id=? THEN 1 ELSE 0 END "
                        "WHERE system=? AND owner_user_id=?", (int(row["id"]), SYSTEM, row["owner_user_id"]))
            return self._pack(dict(row, principal=True), viewer)

    def delete(self, sheet_id, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, viewer, lock=True)
            if row["locked"] and not viewer["admin"]:
                raise PermissionError("O mestre trancou essa ficha.")
            con.execute("DELETE FROM system_sheets WHERE id=?", (int(row["id"]),))
            con.execute("DELETE FROM system_content WHERE system=? AND kind='imagem' AND name=?",
                        (SYSTEM, f"ficha-{int(row['id'])}"))
            if row["principal"]:
                heir = con.execute("SELECT id FROM system_sheets WHERE system=? AND owner_user_id=? ORDER BY id LIMIT 1",
                                   (SYSTEM, row["owner_user_id"])).fetchone()
                if heir:
                    con.execute("UPDATE system_sheets SET principal=1 WHERE id=?", (int(heir["id"]),))

    # -- inventory, spells, features (the lists of the sheet)
    @staticmethod
    def _check_name(data, field, made, entry_id=None):
        if field in ("magias", "recursos") and any(
                known["id"] != entry_id and rules.plain(known["nome"]) == rules.plain(made["nome"])
                for known in data[field]):
            raise ValueError(f"{made['nome']} já está na ficha.")

    def add_entry(self, sheet_id, field, entry, actor_id):
        made = rules.make_entry(field, entry)

        def change(data):
            if len(data[field]) >= rules.MAX_ENTRIES:
                raise ValueError(f"A lista já tem {rules.MAX_ENTRIES} linhas.")
            self._check_name(data, field, made)
            data[field].append({"id": max((known["id"] for known in data[field]), default=0) + 1, **made})
        return self._change(sheet_id, actor_id, change, editing=True)[0]

    def edit_entry(self, sheet_id, field, entry_id, entry, actor_id):
        """The fields given replace the stored ones (what play set stays)."""
        rules.make_entry(field, entry)

        def change(data):
            known = rules.entry(data, field, entry_id)
            made = rules.make_entry(field, {**known, **entry})
            self._check_name(data, field, made, entry_id)
            if field == "magias" and data["concentracao"] == known["nome"]:
                data["concentracao"] = made["nome"]
            data[field][data[field].index(known)] = {"id": entry_id, **made}
        return self._change(sheet_id, actor_id, change, editing=True)[0]

    def remove_entry(self, sheet_id, field, entry_id, actor_id):
        if field not in rules.LISTS:
            raise ValueError("Essa lista não existe na ficha.")
        return self._change(sheet_id, actor_id, lambda data: data[field].remove(rules.entry(data, field, entry_id)),
                            editing=True)[0]

    def level_up(self, sheet_id, key, actor_id, rolar=False, definition=None):
        """``definition``: a class the GM made that the sheet doesn't have yet."""
        def change(data):
            if definition is not None and key not in rules.CLASSES and key not in data["proprias"]["classes"]:
                data["proprias"]["classes"][key] = rules.class_def(definition)
            return rules.level_up(data, key, rolar, self.rng)
        sheet, result = self._change(sheet_id, actor_id, change, editing=True)
        return {"sheet": sheet, **result}

    # -- playing
    def act(self, sheet_id, action, actor_id, *, entry_id=None, on=True, mudanca=0, tipo="", nome="", circulo=None,
            ritual=False, modo="normal", devolver=False):
        """Play with the lists: {"sheet", "texto"}. Goes on when the sheet is
        locked, but its player can't gain items or coins then."""
        def drop(data):
            data["concentracao"] = ""
        actions = {
            "equipar": lambda data: rules.equip(data, entry_id, on),
            "sintonizar": lambda data: rules.attune(data, entry_id, on),
            "quantidade": lambda data: rules.quantity(data, entry_id, mudanca),
            "moedas": lambda data: rules.coins(data, tipo, mudanca),
            "preparar": lambda data: rules.prepare(data, entry_id, on),
            "recurso": lambda data: rules.use_feature(data, entry_id, devolver),
            "conjurar": lambda data: rules.cast(data, nome, circulo, ritual, modo, self.rng),
            "largar": drop,
        }
        if action not in actions:
            raise ValueError("Essa ação não existe.")
        sheet, result = self._change(sheet_id, actor_id, actions[action],
                                     editing=action in ("quantidade", "moedas") and mudanca > 0)
        return {"sheet": sheet, "texto": result["texto"] if action == "conjurar" else ""}

    def vitals(self, sheet_id, kind, amount, actor_id, critical=False):
        """The sheet, with ``aviso``: what happened to its concentration."""
        def hurt(data):
            before = data["concentracao"]
            rules.damage(data, amount, critical)
            if before and not data["concentracao"]:
                return f"Perdeu a concentração em {before}."
            save = rules.concentration_save(data, amount, self.rng)
            return save["texto"] if save else ""
        actions = {"dano": hurt, "cura": lambda data: rules.heal(data, amount),
                   "temp": lambda data: rules.temporary(data, amount)}
        if kind not in actions:
            raise ValueError("A ação é dano, cura ou temp.")
        sheet, result = self._change(sheet_id, actor_id, actions[kind])
        return {**sheet, "aviso": result if kind == "dano" else ""}

    def slot(self, sheet_id, circle, actor_id, give_back=False, error_ok=False):
        def change(data):
            if circle != "pacto":
                return rules.use_slot(data, circle, give_back)
            pact = rules.pact_magic(data)
            if not pact:
                raise ValueError("A ficha não tem Magia de Pacto.")
            used = data["pacto_usado"] + (-1 if give_back else 1)
            if not 0 <= used <= pact["espacos"]:
                raise ValueError("Não há espaço gasto para devolver." if give_back else "Não sobra espaço de pacto.")
            data["pacto_usado"] = used
            return data
        try:
            return self._change(sheet_id, actor_id, change)[0]
        except ValueError as exc:
            if not error_ok:
                raise
            return {"erro": str(exc)}

    def rest(self, sheet_id, kind, actor_id, dice=None):
        if kind not in ("curto", "longo"):
            raise ValueError("O descanso é curto ou longo.")
        sheet, result = self._change(sheet_id, actor_id, lambda data: rules.short_rest(data, dice, self.rng)
                                     if kind == "curto" else rules.long_rest(data))
        return {"sheet": sheet, **result}

    def roll(self, sheet_id, kind, key, actor_id, mode="normal"):
        if kind == "morte":
            return self._change(sheet_id, actor_id, lambda data: rules.death_save(data, self.rng))[1]
        return rules.roll(self.get(sheet_id, actor_id)["data"], kind, key, mode, self.rng)
