"""Ceviri: kaynak dil Turkce, anahtar kaynak metnin kendisi (gettext usulu).

Sunucu metinleri M(...) ile uretilir. M bir str'dir (Turkce hali), ama sablonunu
ve degiskenlerini de tasir; boylece ayni mesaj, yanit verilirken istegin diline
cevrilebilir. Gunluk ve olaylar dilden bagimsiz saklanir.

Sozlukler locales/<kod>.json: {"_name": "Deutsch", "<Turkce>": "<ceviri>", ...}
"""
import json
import os

SOURCE = "tr"
DEFAULT = "en"
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "locales")
_tables = {}


class M(str):
    """Cevrilebilir mesaj. str(M) Turkce metindir."""

    def __new__(cls, tpl, **args):
        self = super().__new__(cls, tpl.format(**args) if args else tpl)
        self.tpl = tpl
        self.args = args
        return self


def of(exc):
    """Bir istisnanin mesaji; M ise cevrilebilirligi korunur."""
    first = exc.args[0] if exc.args else ""
    return first if isinstance(first, M) else str(exc)


def _load():
    if _tables:
        return
    _tables[SOURCE] = {"_name": "Türkçe"}
    for name in sorted(os.listdir(_DIR)) if os.path.isdir(_DIR) else []:
        if name.endswith(".json"):
            with open(os.path.join(_DIR, name), encoding="utf-8") as fh:
                _tables[name[:-5]] = json.load(fh)


def languages():
    _load()
    return [{"code": code, "name": table.get("_name", code)} for code, table in sorted(_tables.items())]


def table(lang):
    _load()
    return _tables.get(lang) or _tables.get(DEFAULT) or _tables[SOURCE]


def pick(explicit, accept_language, fallback=DEFAULT):
    """Dil secimi: acik istek > tarayici tercihi > varsayilan."""
    _load()
    if explicit in _tables:
        return explicit
    ranked = []
    for part in (accept_language or "").split(","):
        code, _, q = part.strip().partition(";q=")
        try:
            weight = float(q) if q else 1.0
        except ValueError:
            weight = 0.0
        if code:
            ranked.append((weight, code.lower()))
    for _, code in sorted(ranked, key=lambda r: -r[0]):
        for candidate in (code, code.split("-")[0]):
            if candidate in _tables:
                return candidate
    return fallback if fallback in _tables else SOURCE


def text(value, lang):
    """Tek bir metni cevirir. Duz str, sozlukte aynen varsa cevrilir."""
    tbl = table(lang)
    if isinstance(value, M):
        tpl = tbl.get(value.tpl, value.tpl)
        if not value.args:
            return tpl
        try:
            return tpl.format(**{k: text(v, lang) for k, v in value.args.items()})
        except (KeyError, IndexError, ValueError):
            return str(value)
    if isinstance(value, str):
        return tbl.get(value, value) if value and not value.startswith("_") else value
    return value


def render(obj, lang):
    """Bir yanit govdesindeki butun M'leri cevirir (duz str'lere dokunmaz)."""
    if isinstance(obj, M):
        return text(obj, lang)
    if isinstance(obj, dict):
        return {k: render(v, lang) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return obj
        return [render(v, lang) for v in obj]
    return obj


def catalog(items, lang):
    """Mod katalogundaki ad, aciklama ve etiketleri cevirir."""
    out = []
    for it in items:
        it = dict(it)
        for field in ("name", "category", "description"):
            it[field] = text(it.get(field, ""), lang)
        schema = []
        for spec in it.get("schema", []):
            spec = dict(spec, label=text(spec.get("label", ""), lang))
            if "options" in spec:
                spec["options"] = [dict(o, label=text(o["label"], lang)) for o in spec["options"]]
            schema.append(spec)
        it["schema"] = schema
        it["presets"] = [dict(p, group=text(p["group"], lang), label=text(p["label"], lang))
                         for p in it.get("presets", [])]
        out.append(it)
    return out
