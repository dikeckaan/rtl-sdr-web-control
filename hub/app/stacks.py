"""Hazir (ucuncu taraf) SDR uygulamalari: her biri kendi docker-compose dosyasi.

Hub bunlari baslatir/durdurur ve hangi dongle'i kullanacaklarini ortam
degiskenleriyle bildirir: SDR_SERIAL, SDR_INDEX, WEB_PORT.
"""
import json
import logging
import os
import subprocess
import threading
import time

from i18n import M

log = logging.getLogger("hub.stacks")

STACKS = [
    {"id": "adsb", "name": "ADS-B uçak takip", "category": "Takip et", "dir": "ultrafeeder",
     "containers": ["ultrafeeder", "piaware", "fr24feed"], "main": "ultrafeeder", "role": "adsb",
     "description": "tar1090 haritası; FlightAware ve Flightradar24'e besleme."},
    {"id": "openwebrx", "name": "OpenWebRX", "category": "Tam alıcılar", "dir": "openwebrx",
     "containers": ["openwebrx"], "main": "openwebrx", "prepare": "openwebrx",
     "description": "Tarayıcıda çok kullanıcılı alıcı: şelale, sayısal kipler, hazır profiller."},
    {"id": "sdrpp", "name": "SDR++", "category": "Tam alıcılar",
     "dir": "sdrpp-server", "containers": ["sdrpp-novnc"], "main": "sdrpp-novnc",
     "description": "SDR++ masaüstü arayüzü tarayıcıda, sesiyle birlikte."},
    {"id": "phantomsdr", "name": "PhantomSDR", "category": "Tam alıcılar", "dir": "phantomsdr",
     "containers": ["phantomsdr"], "main": "phantomsdr",
     "description": "Hafif, çok kullanıcılı web şelalesi."},
    {"id": "shinysdr", "name": "ShinySDR", "category": "Tam alıcılar", "dir": "shinysdr",
     "containers": ["shinysdr"], "main": "shinysdr",
     "description": "GNU Radio tabanlı web alıcı."},
    {"id": "satdump", "name": "SatDump", "category": "Uydu", "dir": "satdump",
     "containers": ["satdump"], "main": "satdump",
     "description": ("Meteor-M LRPT yayınını canlı çözer (137,9 MHz). Görüntüler "
                     "satdump/output klasörüne yazılır; açılan sayfa çözücü durumunu verir.")},
    {"id": "radiosonde", "name": "Radyosonda takip", "category": "Takip et", "dir": "radiosonde",
     "containers": ["radiosonde"], "main": "radiosonde", "prepare": "radiosonde",
     "description": "Meteoroloji balonlarını kendiliğinden bulur ve izler (400–406 MHz)."},
]
BY_ID = {s["id"]: s for s in STACKS}


class Docker:
    def __init__(self, base_dir, env_file):
        self.base_dir = base_dir
        self.env_file = env_file
        self._cache = (0.0, {})
        self._lock = threading.Lock()

    def available(self, stack):
        return os.path.exists(self.compose_file(stack))

    def compose_file(self, stack):
        return os.path.join(self.base_dir, stack["dir"], "docker-compose.yml")

    def compose(self, stack, args, env=None, timeout=1800):
        cmd = ["docker", "compose", "--project-directory",
               os.path.join(self.base_dir, stack["dir"])]
        if os.path.exists(self.env_file):
            cmd += ["--env-file", self.env_file]
        cmd += ["-f", self.compose_file(stack), *args]
        full_env = dict(os.environ)
        full_env.update({k: str(v) for k, v in (env or {}).items()})
        log.info("compose %s %s", stack["id"], " ".join(args))
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=full_env)
        except subprocess.TimeoutExpired:
            return False, M("zaman aşımı")
        self._cache = (0.0, {})
        tail = "\n".join((res.stderr or res.stdout).strip().splitlines()[-8:])
        return res.returncode == 0, tail

    def ps(self, max_age=2.0):
        """{konteyner_adi: {"state","status","health"}}; kisa sureli onbellekli."""
        with self._lock:
            stamp, data = self._cache
            if time.monotonic() - stamp < max_age:
                return data
            try:
                res = subprocess.run(
                    ["docker", "ps", "-a", "--format", "{{json .}}"],
                    capture_output=True, text=True, timeout=10)
                data = {}
                for line in res.stdout.splitlines():
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    status = row.get("Status", "")
                    health = "unhealthy" if "unhealthy" in status else \
                        "healthy" if "healthy" in status else \
                        "starting" if "health: starting" in status else ""
                    data[row.get("Names", "")] = {
                        "state": row.get("State", ""), "status": status, "health": health}
            except (OSError, subprocess.TimeoutExpired):
                data = {}
            self._cache = (time.monotonic(), data)
            return data

    def stack_state(self, stack):
        """'running' | 'starting' | 'stopped' | 'error' ve aciklama."""
        ps = self.ps()
        rows = [ps.get(name) for name in stack["containers"]]
        main = ps.get(stack["main"])
        if not main:
            return "stopped", ""
        if main["state"] == "running":
            if main["health"] == "unhealthy":
                return "error", M("{name} sağlıksız", name=stack["main"])
            bad = [n for n, r in zip(stack["containers"], rows) if r and r["state"] != "running"]
            if bad:
                return "error", M("{name} çalışmıyor", name=", ".join(bad))
            return ("starting" if main["health"] == "starting" else "running"), main["status"]
        if main["state"] in ("restarting", "dead"):
            return "error", f"{stack['main']}: {main['status']}"
        if main["state"] == "exited":
            return "error", M("{name} kapandı ({status})", name=stack["main"], status=main["status"])
        return "starting", main["status"]

    def logs(self, container, lines=6):
        try:
            res = subprocess.run(["docker", "logs", "--tail", str(lines), container],
                                 capture_output=True, text=True, timeout=10)
            return (res.stdout + res.stderr).strip()[-1500:]
        except (OSError, subprocess.TimeoutExpired):
            return ""
