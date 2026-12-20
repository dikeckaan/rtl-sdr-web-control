"""Mod parametrelerinin dogrulanmasi.

Kullanici girdisi hicbir zaman kabuga gitmez; burada sayiya cevrilip
sinirlari denetlendikten sonra argv listesine konur.
"""

FREQ_MIN_MHZ = 24.0
FREQ_MAX_MHZ = 2200.0


class ParamError(ValueError):
    pass


def _num(value, label):
    if isinstance(value, bool):
        raise ParamError(f"{label}: sayı olmalı")
    try:
        out = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        raise ParamError(f"{label}: sayı olmalı") from None
    if out != out or out in (float("inf"), float("-inf")):
        raise ParamError(f"{label}: geçersiz sayı")
    return out


def _range(value, spec, label):
    lo, hi = spec.get("min"), spec.get("max")
    if lo is not None and value < lo or hi is not None and value > hi:
        raise ParamError(f"{label}: {lo} ile {hi} arasında olmalı")
    return value


def _freq(value, spec, label):
    mhz = _num(value, label)
    lo = spec.get("min", FREQ_MIN_MHZ)
    hi = spec.get("max", FREQ_MAX_MHZ)
    if not lo <= mhz <= hi:
        raise ParamError(f"{label}: {lo}-{hi} MHz arasında olmalı")
    return round(mhz, 6)


def clean(schema, params):
    """schema'ya gore temizlenmis parametre sozlugu dondurur."""
    params = params or {}
    if not isinstance(params, dict):
        raise ParamError("parametreler nesne olmalı")
    out = {}
    for spec in schema:
        key, kind, label = spec["key"], spec["type"], spec.get("label", spec["key"])
        value = params.get(key, spec.get("default"))
        if value is None or value == "":
            value = spec.get("default")
        if kind == "freq":
            out[key] = _freq(value, spec, label)
        elif kind == "freqlist":
            if isinstance(value, str):
                value = [v for v in value.replace(";", ",").replace(" ", ",").split(",") if v]
            if not isinstance(value, (list, tuple)) or not value:
                raise ParamError(f"{label}: en az bir frekans gerekli")
            if len(value) > spec.get("max_items", 32):
                raise ParamError(f"{label}: en fazla {spec.get('max_items', 32)} frekans")
            freqs = [_freq(v, spec, label) for v in value]
            span = spec.get("max_span")
            if span and max(freqs) - min(freqs) > span:
                raise ParamError(f"{label}: frekanslar {span} MHz içinde olmalı")
            out[key] = freqs
        elif kind == "int":
            out[key] = int(_range(round(_num(value, label)), spec, label))
        elif kind == "float":
            out[key] = _range(_num(value, label), spec, label)
        elif kind == "gain":
            if str(value).strip().lower() in ("auto", "otomatik", ""):
                out[key] = "auto"
            else:
                out[key] = _range(_num(value, label), {"min": 0, "max": 50}, label)
        elif kind == "choice":
            options = [o["value"] if isinstance(o, dict) else o for o in spec["options"]]
            if value not in options:
                raise ParamError(f"{label}: geçersiz seçenek")
            out[key] = value
        elif kind == "bool":
            out[key] = value is True or str(value).lower() in ("1", "true", "on")
        else:
            raise ParamError(f"{label}: bilinmeyen tür {kind}")
    return out


def hz(mhz):
    return int(round(mhz * 1_000_000))
