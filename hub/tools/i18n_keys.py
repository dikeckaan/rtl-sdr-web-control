#!/usr/bin/env python3
"""Cevrilecek metinleri koddan toplar ve sozlukleri denetler.

    python3 hub/tools/i18n_keys.py            # eksik / fazla anahtarlari yazar
    python3 hub/tools/i18n_keys.py --dump     # butun anahtarlari JSON olarak yazar

Kaynaklar: Python'da M("..."), JS'te t("...") ve N("..."), HTML'de data-i18n,
bir de mod katalogundaki ad/aciklama/etiketler.
"""
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")
sys.path.insert(0, APP)

# Ceviri gerektirmeyen ozel adlar ve teknik kisaltmalar.
LETTER = re.compile(r"[A-Za-zÇĞİÖŞÜçğıöşü]{3,}")
PROPER = re.compile(
    r"^(TRT FM|Radyo Eksen|Joy Türk|Kral FM|Power FM|NTV Radyo|Süper FM|Radyo D|Slow Türk|TRT Radyo 1|"
    r"ACARS|APRS|VDL Mode 2|OpenWebRX|SDR\+\+|PhantomSDR|ShinySDR|SatDump|PMR446|GSM 900|DCS 1800|"
    r"433 ISM|PMR 1|315 MHz|433\.92 MHz|868\.3 MHz|LSB|USB|ISS 145\.825)$")
JS_CALL = re.compile(r'\b[tN]\(\s*"((?:[^"\\]|\\.)*)"')
HTML_ATTR = re.compile(r'data-i18n(?:-label)?="([^"]+)"')
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def python_keys():
    keys = set()
    for name in os.listdir(APP):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(APP, name), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "M" \
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                keys.add(node.args[0].value)
    return keys


def catalog_keys():
    import modes
    import stacks
    keys = set()
    for cls in modes.ALL:
        keys.update([cls.name, cls.category, cls.description])
        for spec in cls.schema:
            keys.add(spec.get("label", ""))
            keys.update(o["label"] for o in spec.get("options", []))
        for preset in cls.presets:
            keys.update([preset["group"], preset["label"]])
    for st in stacks.STACKS:
        keys.update([st["name"], st["category"], st["description"]])
    return {k for k in keys if k and LETTER.search(k) and not PROPER.match(k)}


def static_keys():
    keys = set()
    static = os.path.join(APP, "static")
    with open(os.path.join(static, "app.js"), encoding="utf-8") as fh:
        keys.update(m.replace('\\"', '"') for m in JS_CALL.findall(fh.read()))
    with open(os.path.join(static, "index.html"), encoding="utf-8") as fh:
        keys.update(HTML_ATTR.findall(fh.read()))
    return keys


def all_keys():
    return python_keys() | catalog_keys() | static_keys()


def check(code, table, keys):
    """Bir sozlugun sorunlarini listeler."""
    problems = []
    have = {k for k in table if not k.startswith("_")}
    problems += [f"{code}: eksik: {k}" for k in sorted(keys - have)]
    problems += [f"{code}: kullanilmiyor: {k}" for k in sorted(have - keys)]
    for key in sorted(have & keys):
        value = table[key]
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{code}: bos ceviri: {key}")
        elif sorted(PLACEHOLDER.findall(key)) != sorted(PLACEHOLDER.findall(value)):
            problems.append(f"{code}: degiskenler uyusmuyor: {key}")
    if not table.get("_name"):
        problems.append(f"{code}: _name yok")
    return problems


def load_locales():
    folder = os.path.join(APP, "locales")
    out = {}
    for name in sorted(os.listdir(folder)):
        if name.endswith(".json"):
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                out[name[:-5]] = json.load(fh)
    return out


def main():
    keys = all_keys()
    if "--dump" in sys.argv:
        json.dump(sorted(keys), sys.stdout, ensure_ascii=False, indent=1)
        return 0
    problems = [p for code, table in load_locales().items() for p in check(code, table, keys)]
    print("\n".join(problems) or f"{len(keys)} anahtar, {len(load_locales())} sozluk: sorun yok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
