"""Hazir uygulamalari baslatmadan once yapilandirmalarini secilen dongle'a gore ayarlar."""
import json
import logging
import os
import re
import shutil

log = logging.getLogger("hub.prepare")


def _openwebrx(base, cfg, env):
    """Calisma kopyasindaki RTL-SDR aygitlarini secilen indekse baglar.

    Depodaki settings.json yalnizca baslangic sablonudur; OpenWebRX'in kendi
    yazdigi ayarlar (kullanicilar, yer imleri) runtime/ altinda kalir.
    """
    folder = os.path.join(base, "openwebrx")
    runtime = os.path.join(folder, "runtime")
    path = os.path.join(runtime, "settings.json")
    os.makedirs(runtime, exist_ok=True)
    if not os.path.exists(path):
        shutil.copyfile(os.path.join(folder, "openwebrx", "settings.json"), path)
    with open(path) as fh:
        data = json.load(fh)
    changed = False
    for sdr in (data.get("sdrs") or {}).values():
        if sdr.get("type") == "rtl_sdr" and sdr.get("device") != str(env["SDR_INDEX"]):
            sdr["device"] = str(env["SDR_INDEX"])
            changed = True
    if changed:
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh, indent=4)
        os.replace(tmp, path)


def _radiosonde(base, cfg, env):
    """station.cfg yoksa ornekten uretir; konum ve dongle'i her seferinde gunceller."""
    folder = os.path.join(base, "radiosonde")
    path = os.path.join(folder, "station.cfg")
    fresh = not os.path.exists(path)
    with open(os.path.join(folder, "station.cfg.example") if fresh else path) as fh:
        text = fh.read()
    if fresh:
        # Varsayilan: hicbir yere veri/konum gonderme. Isteyen station.cfg'de acar.
        text = re.sub(r"(?m)^(sondehub_enabled|station_beacon_enabled)\s*=.*$", r"\1 = False", text)
    # Seri "00000001" gibi tamamen rakamsa araclar onu indeks sanar; indeksi ver.
    values = {"device_idx": env["SDR_INDEX"], "station_lat": cfg["lat"], "station_lon": cfg["lon"],
              "station_alt": cfg["alt"]}
    for key, value in values.items():
        text = re.sub(rf"(?m)^{key}\s*=.*$", f"{key} = {value}", text)
    with open(path, "w") as fh:
        fh.write(text)
    os.makedirs(os.path.join(folder, "log"), exist_ok=True)


HOOKS = {"openwebrx": _openwebrx, "radiosonde": _radiosonde}


def run(stack, cfg, env):
    hook = HOOKS.get(stack.get("prepare") or stack["id"])
    if not hook:
        return
    try:
        hook(cfg["base_dir"], cfg, env)
    except (OSError, ValueError, KeyError) as exc:
        # Ayar yazilamazsa uygulama varsayilan dongle'la yine de acilir.
        log.warning("%s on hazirlik basarisiz: %s", stack["id"], exc)
