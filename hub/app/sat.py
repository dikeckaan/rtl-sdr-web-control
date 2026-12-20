"""Uydu gecis tahmini (ISS ve Meteor-M) - istasyon konumuna gore."""
import calendar
import json
import logging
import math
import os
import time
import urllib.request

import ephem

from i18n import M

log = logging.getLogger("hub.sat")

SATS = [
    {"id": 25544, "name": "ISS", "freq": 145.8, "note": M("Ses / SSTV 145,800 MHz FM")},
    {"id": 57166, "name": "Meteor-M2 3", "freq": 137.9, "note": M("LRPT görüntü (SatDump)")},
    {"id": 59051, "name": "Meteor-M2 4", "freq": 137.9, "note": M("LRPT görüntü (SatDump)")},
]
TLE_URL = "https://celestrak.org/NORAD/elements/gp.php?CATNR={}&FORMAT=TLE"
TLE_MAX_AGE = 12 * 3600


def _load_tles(cache_file):
    cache = {}
    try:
        with open(cache_file) as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        pass
    if time.time() - cache.get("fetched", 0) < TLE_MAX_AGE and cache.get("tle"):
        return cache
    tle = dict(cache.get("tle") or {})
    for sat in SATS:
        try:
            req = urllib.request.Request(TLE_URL.format(sat["id"]), headers={"User-Agent": "sdr-hub"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                lines = [l.strip() for l in resp.read().decode().splitlines() if l.strip()]
            if len(lines) >= 3 and lines[1].startswith("1 ") and lines[2].startswith("2 "):
                tle[str(sat["id"])] = lines[:3]
        except (OSError, ValueError) as exc:
            log.warning("TLE alinamadi (%s): %s", sat["name"], exc)
    cache = {"fetched": time.time() if tle else 0, "tle": tle}
    try:
        with open(cache_file, "w") as fh:
            json.dump(cache, fh)
    except OSError:
        pass
    return cache


def passes(lat, lon, alt_m, cache_file, hours=48, min_elevation=10):
    """Onumuzdeki gecisler, baslangic zamanina gore sirali."""
    cache = _load_tles(cache_file)
    out = []
    for sat in SATS:
        tle = cache["tle"].get(str(sat["id"]))
        if not tle:
            continue
        try:
            body = ephem.readtle(*tle)
            obs = ephem.Observer()
            obs.lat, obs.lon, obs.elevation = str(lat), str(lon), alt_m
            obs.date = ephem.now()
            limit = ephem.Date(obs.date + hours * ephem.hour)
            for _ in range(40):
                rise, _, peak, peak_alt, sets, _ = obs.next_pass(body)
                if rise is None or sets is None or rise > limit:
                    break
                elevation = math.degrees(peak_alt)
                if elevation >= min_elevation and sets > rise:
                    out.append({
                        "sat": sat["name"], "freq": sat["freq"], "note": sat["note"],
                        "rise": _epoch(rise),
                        "set": _epoch(sets),
                        "max_elevation": round(elevation),
                    })
                obs.date = ephem.Date(max(sets, rise) + ephem.minute)
        except (ValueError, TypeError, ephem.CircumpolarError) as exc:
            log.warning("gecis hesaplanamadi (%s): %s", sat["name"], exc)
    out.sort(key=lambda p: p["rise"])
    return {"passes": out, "tle_age_hours": round((time.time() - cache.get("fetched", 0)) / 3600, 1)
            if cache.get("fetched") else None}


def _epoch(date):
    return calendar.timegm(ephem.Date(date).datetime().timetuple())
