"""Cozucu ciktilarini arayuzun gosterecegi sade sozluklere cevirir."""
import re
import statistics

from i18n import M

# --- multimon-ng (POCSAG / FLEX) -----------------------------------------

_POCSAG = re.compile(
    r"^(POCSAG\d+):\s*Address:\s*(\d+)\s+Function:\s*(\d+)(?:\s+(Alpha|Numeric|Skyper):\s*(.*))?$")


def parse_multimon(line):
    line = line.strip()
    m = _POCSAG.match(line)
    if m:
        text = (m.group(5) or "").replace("<NUL>", "").replace("<EOT>", "").strip()
        return {"proto": m.group(1), "address": m.group(2), "function": m.group(3),
                "kind": m.group(4) or M("Ton"), "text": text}
    if line.startswith("FLEX"):
        parts = line.split("|")
        if len(parts) >= 6:
            return {"proto": "FLEX", "address": parts[4].strip(), "function": "",
                    "kind": parts[5].strip(), "text": "|".join(parts[6:]).strip()}
        return {"proto": "FLEX", "address": "", "function": "", "kind": "", "text": line[5:].strip()}
    return None


# --- APRS (direwolf) ------------------------------------------------------

_APRS = re.compile(r"^\[\d[^\]]*\]\s+([A-Z0-9]{1,7}(?:-\d{1,2})?)>([^:]+):(.*)$")
_APRS_POS = re.compile(r"(\d{2})(\d{2}\.\d{2})([NS])(.)(\d{3})(\d{2}\.\d{2})([EW])")


def parse_aprs(line):
    m = _APRS.match(line.strip())
    if not m:
        return None
    src, route, info = m.groups()
    dst, _, path = route.partition(",")
    pkt = {"key": src, "src": src, "dst": dst, "path": path, "text": info}
    pos = _APRS_POS.search(info)
    if pos:
        lat = int(pos.group(1)) + float(pos.group(2)) / 60
        lon = int(pos.group(5)) + float(pos.group(6)) / 60
        if lat <= 90 and lon <= 180:
            pkt["lat"] = round(-lat if pos.group(3) == "S" else lat, 5)
            pkt["lon"] = round(-lon if pos.group(7) == "W" else lon, 5)
            pkt["name"] = src
    return pkt


# --- AIS (AIS-catcher JSON) ----------------------------------------------

def parse_ais(obj):
    mmsi = obj.get("mmsi")
    if not mmsi:
        return None
    out = {"key": str(mmsi), "mmsi": str(mmsi), "msg_type": obj.get("type")}
    lat, lon = obj.get("lat"), obj.get("lon")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) \
            and abs(lat) <= 90 and abs(lon) <= 180 and (lat, lon) != (0, 0):
        out["lat"], out["lon"] = round(lat, 5), round(lon, 5)
    for src, dst in (("shipname", "name"), ("destination", "destination"),
                     ("callsign", "callsign"), ("speed", "speed"), ("course", "course"),
                     ("heading", "heading"), ("shiptype", "ship_type"),
                     ("signalpower", "level")):
        value = obj.get(src)
        if value is None or value == "":
            continue
        if src == "heading" and value == 511 or src == "course" and value == 360 \
                or src == "speed" and value >= 102.3:
            continue  # "bilgi yok" degerleri
        out[dst] = value.strip() if isinstance(value, str) else value
    return out


# --- rtl_433 --------------------------------------------------------------

_META_433 = {"time", "model", "id", "channel", "rssi", "snr", "noise", "freq", "mod", "mic",
             "protocol"}


def parse_rtl433(obj):
    model = obj.get("model")
    if not model:
        return None
    dev_id, channel = obj.get("id", ""), obj.get("channel", "")
    return {
        "key": f"{model}/{dev_id}/{channel}", "model": model, "id": dev_id, "channel": channel,
        "time": obj.get("time", ""), "level": obj.get("rssi"), "freq": obj.get("freq"),
        "fields": {k: v for k, v in obj.items() if k not in _META_433},
    }


# --- ACARS / VDL2 ---------------------------------------------------------

def parse_acars(obj):
    if "label" not in obj and "text" not in obj:
        return None
    return {"freq": obj.get("freq"), "level": obj.get("level"),
            "tail": (obj.get("tail") or "").strip("."), "flight": obj.get("flight", ""),
            "label": obj.get("label", ""), "text": (obj.get("text") or "").strip()}


def parse_vdl2(obj):
    v = obj.get("vdl2")
    if not isinstance(v, dict):
        return None
    avlc = v.get("avlc") or {}
    src, dst = avlc.get("src") or {}, avlc.get("dst") or {}
    acars = avlc.get("acars") or {}
    if acars:
        kind = "ACARS"
    elif "xid" in avlc:
        kind = "XID"
    elif "x25" in avlc:
        kind = "X.25"
    else:
        kind = avlc.get("frame_type", "AVLC")
    freq = v.get("freq")
    return {"freq": round(freq / 1e6, 3) if isinstance(freq, (int, float)) else None,
            "level": v.get("sig_level"), "src": src.get("addr", ""), "src_type": src.get("type", ""),
            "dst": dst.get("addr", ""), "kind": kind,
            "tail": (acars.get("reg") or "").strip("."), "flight": acars.get("flight", ""),
            "label": acars.get("label", ""), "text": (acars.get("msg_text") or "").strip()}


# --- GSM (grgsm_scanner) --------------------------------------------------

_GSM = re.compile(r"ARFCN:\s*(\d+),\s*Freq:\s*([\d.]+)M,\s*CID:\s*(\d+),\s*LAC:\s*(\d+),"
                  r"\s*MCC:\s*(\d+),\s*MNC:\s*(\d+),\s*Pwr:\s*(-?\d+)")
# Turkiye (MCC 286) sebeke kodlari
OPERATORS = {("286", "1"): "Turkcell", ("286", "2"): "Vodafone", ("286", "3"): "Turk Telekom",
             ("286", "4"): "Turk Telekom"}


def parse_gsm(line):
    m = _GSM.search(line)
    if not m:
        return None
    arfcn, freq, cid, lac, mcc, mnc, pwr = m.groups()
    return {"key": arfcn, "arfcn": int(arfcn), "freq": float(freq), "cid": int(cid),
            "lac": int(lac), "mcc": mcc, "mnc": mnc,
            "operator": OPERATORS.get((mcc, str(int(mnc))), ""), "level": int(pwr)}


# --- rtl_power ------------------------------------------------------------

FLOOR_DB = -120.0


class SweepAccumulator:
    """rtl_power CSV satirlarini tam taramalara birlestirir.

    Genis bir aralik birden cok satira (atlama) bolunur; baslangic frekansi
    geri sardiginda onceki tarama tamamlanmis demektir.
    """
    MAX_POINTS = 1024

    def __init__(self):
        self._reset()

    def _reset(self):
        self.start = None
        self.step = None
        self.last_low = None
        self.db = []

    def feed(self, line):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 7:
            return None
        try:
            low, step = float(parts[2]), float(parts[4])
            values = []
            for raw in parts[6:]:
                x = float(raw)
                values.append(x if x == x and abs(x) != float("inf") else FLOOR_DB)
        except ValueError:
            return None
        done = None
        if self.last_low is not None and low <= self.last_low:
            done = self._finish()
        if self.start is None:
            self.start, self.step = low, step
        self.last_low = low
        self.db.extend(values)
        return done

    def _finish(self):
        db, start, step = self.db, self.start, self.step
        self._reset()
        if not db or not step:
            return None
        factor = -(-len(db) // self.MAX_POINTS)  # tavana bolme
        if factor > 1:  # tepe degerini koruyarak seyrelt
            db = [max(db[i:i + factor]) for i in range(0, len(db), factor)]
            step *= factor
        return {"type": "sweep", "start": start, "step": step, "db": [round(x, 1) for x in db]}


def find_peaks(sweep, limit=12, margin=8.0):
    """Gurultu tabaninin margin dB uzerindeki yerel tepeler, gucluden zayifa."""
    db = sweep["db"]
    if len(db) < 3:
        return []
    floor = statistics.median(db)
    peaks = []
    for i in range(len(db)):
        left = db[i - 1] if i else FLOOR_DB
        right = db[i + 1] if i + 1 < len(db) else FLOOR_DB
        if db[i] >= floor + margin and db[i] >= left and db[i] > right:
            peaks.append((db[i], i))
    peaks.sort(reverse=True)
    return [{"mhz": round((sweep["start"] + (i + 0.5) * sweep["step"]) / 1e6, 4), "db": value,
             "above": round(value - floor, 1)} for value, i in peaks[:limit]]
