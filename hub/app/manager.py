"""Hub durumu: hangi dongle'da ne calisiyor, gecisler ve gozetim.

Kurallar:
  * Gecisler tek bir kilit altinda, arka planda yapilir; istekler beklemez.
  * Iki dongle varsa ADS-B kendi dongle'inda surekli calisir, digeri modlar
    arasinda gecer. Tek dongle varsa ADS-B baska bir mod baslarken duraklar,
    mod durunca geri gelir.
  * Cokmus bir mod birkac kez yeniden baslatilir; duzelmezse hata olarak
    gosterilir (sessizce "calisiyor" gorunmez).
"""
import collections
import json
import logging
import os
import threading
import time

import devices
import i18n
import modes
import prepare
import stacks
from i18n import M
from params import ParamError

log = logging.getLogger("hub")

MAX_RESTARTS = 3
RESTART_WINDOW = 300


class Busy(Exception):
    pass


class Context:
    def __init__(self, hub):
        self._hub = hub
        self.rec_dir = hub.rec_dir
        self.tmp_dir = "/tmp"

    def emit(self, obj):
        self._hub.emit(obj)


class Hub:
    def __init__(self, cfg):
        self.cfg = cfg
        self.rec_dir = os.path.join(cfg["data_dir"], "recordings")
        os.makedirs(self.rec_dir, exist_ok=True)
        self.state_file = os.path.join(cfg["data_dir"], "hub_state.json")
        self.docker = stacks.Docker(cfg["base_dir"], cfg["env_file"])
        self.ctx = Context(self)
        self.modes = {cls.id: cls for cls in modes.ALL}
        self.oplock = threading.Lock()
        self.switching = None
        self.active = None            # {"kind","id","params","since","status","error"}
        self.mode = None              # calisan Mode nesnesi
        self.adsb_paused = False      # tek dongle'da bir mod icin durduruldu
        self.adsb_wanted = cfg["adsb_autostart"]
        self._restarts = collections.deque(maxlen=MAX_RESTARTS)
        self._ev_lock = threading.Lock()
        self._reset_events()
        self.log = collections.deque(maxlen=200)

    # --- olaylar ----------------------------------------------------------
    def _reset_events(self):
        with self._ev_lock:
            self.seq = getattr(self, "seq", 0)
            self.events = collections.deque(maxlen=500)
            self.entities = {}
            self.sweep = None

    def emit(self, obj):
        with self._ev_lock:
            self.seq += 1
            obj = dict(obj, seq=self.seq, ts=round(time.time(), 1))
            if obj.get("type") == "sweep":
                self.sweep = obj
                return
            self.events.append(obj)
            key = obj.get("key")
            if key:
                if key not in self.entities and len(self.entities) >= 2000:
                    oldest = min(self.entities, key=lambda k: self.entities[k]["ts"])
                    del self.entities[oldest]
                ent = self.entities.setdefault(key, {"count": 0})
                count = ent["count"] + 1
                ent.update({k: v for k, v in obj.items() if v is not None})
                ent["count"] = count

    def note(self, text):
        log.info("%s", text)
        self.log.append({"ts": round(time.time(), 1), "text": text})

    # --- dongle'lar -------------------------------------------------------
    def roles(self):
        dongles = devices.list_dongles()
        adsb, mode, shared = devices.assign_roles(
            dongles, self.cfg["adsb_serial"], self.cfg["mode_serial"])
        return dongles, adsb, mode, shared

    def _index(self, serial, wait=8.0):
        """Seri numarasinin indeksini, aygit yeniden numaralaniyorsa bekleyerek bulur."""
        end = time.monotonic() + wait
        while True:
            idx = devices.index_of(serial)
            if idx is not None:
                return idx
            if time.monotonic() > end:
                raise RuntimeError(M("Alıcı bulunamadı (seri {serial}). USB bağlantısını kontrol et.", serial=serial or "?"))
            time.sleep(0.5)

    def _name(self, target_id):
        if target_id in self.modes:
            return self.modes[target_id].name
        return stacks.BY_ID.get(target_id, {}).get("name", target_id)

    # --- katalog ----------------------------------------------------------
    def catalog(self):
        items = [cls(None).catalog() for cls in modes.ALL]
        for st in stacks.STACKS:
            if st.get("role") == "adsb" or not self.docker.available(st):
                continue
            items.append({"id": st["id"], "name": st["name"], "category": st["category"],
                          "description": st["description"], "kind": "stack", "view": "link",
                          "schema": [], "presets": [], "audio": False})
        return items

    # --- genel durum ------------------------------------------------------
    def snapshot(self):
        dongles, adsb_serial, mode_serial, shared = self.roles()
        for d in dongles:
            d["role"] = "ortak" if shared else \
                "adsb" if d["serial"] == adsb_serial else \
                "mod" if d["serial"] == mode_serial else "bos"
        adsb_state, adsb_detail = self.docker.stack_state(stacks.BY_ID["adsb"])
        active = dict(self.active) if self.active else None
        if active and self.mode:
            active.update(self.mode.status())
        return {
            "dongles": dongles, "shared": shared,
            "adsb": {"state": adsb_state, "detail": adsb_detail, "port": self.cfg["adsb_port"],
                     "paused": self.adsb_paused, "wanted": self.adsb_wanted},
            "active": active, "switching": self.switching, "seq": self.seq,
            "web_port": self.cfg["web_port"], "log": list(self.log)[-30:],
        }

    # --- islemler ---------------------------------------------------------
    def _run(self, label, fn):
        """fn'i gecis kilidi altinda arka planda calistirir."""
        if not self.oplock.acquire(blocking=False):
            raise Busy(M("Başka bir geçiş sürüyor; bitince yeniden dene."))
        self.switching = {"label": label, "since": time.time()}

        def work():
            try:
                fn()
            except Exception as exc:  # gecis hatasi durumda gorunsun, hub ayakta kalsin
                log.exception("gecis hatasi: %s", label)
                self.note(M("Hata, {label}: {error}", label=label, error=i18n.of(exc)))
                if self.active and self.active.get("status") == "starting":
                    self.active.update(status="error", error=i18n.of(exc))
            finally:
                self.switching = None
                self.oplock.release()

        threading.Thread(target=work, daemon=True, name="switch").start()

    def request_start(self, target_id, raw_params):
        if target_id in self.modes:
            params = self.modes[target_id](self.ctx).clean(raw_params)
            kind = "mode"
        elif target_id in stacks.BY_ID and stacks.BY_ID[target_id].get("role") != "adsb":
            if not self.docker.available(stacks.BY_ID[target_id]):
                raise ParamError(M("Bu servis kurulu değil"))
            params, kind = {}, "stack"
        else:
            raise ParamError(M("Bilinmeyen mod"))
        # Yalnizca ses modlari kesintisiz yeniden ayarlanir; digerleri temiz baslar.
        if (kind == "mode" and self.active and self.active["id"] == target_id
                and isinstance(self.mode, modes.Radio) and self.active["status"] == "running"):
            self._run(M("{name} ayarlanıyor", name=self._name(target_id)), lambda: self._retune(params))
        else:
            self._run(M("{name} başlatılıyor", name=self._name(target_id)), lambda: self._start(kind, target_id, params))

    def request_stop(self):
        self._run(M("Durduruluyor"), lambda: (self._stop_active(), self._resume_adsb(), self._save()))

    def request_adsb(self, on):
        def go():
            self.adsb_wanted = on
            if on:
                _, _, _, shared = self.roles()
                if shared:
                    self._stop_active()
                self._start_adsb()
            else:
                self._stop_adsb()
            self._save()
        self._run(M("ADS-B başlatılıyor") if on else M("ADS-B durduruluyor"), go)

    def _retune(self, params):
        _, _, mode_serial, _ = self.roles()
        before = self.mode.pipeline
        self.mode.retune(self._index(mode_serial), params)
        self.active.update(params=params, error="")
        if self.mode.pipeline is not before:  # ornekleme hizi degisti: akis yenilendi
            self.active["since"] = time.time()
        self._save()

    def _start(self, kind, target_id, params):
        self._stop_active()
        dongles, adsb_serial, mode_serial, shared = self.roles()
        if not dongles:
            raise RuntimeError(M("Takılı RTL-SDR bulunamadı."))
        if shared and self.docker.stack_state(stacks.BY_ID["adsb"])[0] != "stopped":
            self.note(M("Tek alıcı: ADS-B duraklatılıyor"))
            self._stop_adsb()
            self.adsb_paused = True
        self._reset_events()
        self._restarts.clear()
        self.active = {"kind": kind, "id": target_id, "params": params, "since": time.time(),
                       "status": "starting", "error": "", "serial": mode_serial}
        if kind == "mode":
            self._launch_mode()
        else:
            self._launch_stack(mode_serial)
        self._save()

    def _launch_mode(self):
        a = self.active
        idx = self._index(a["serial"])
        mode = self.modes[a["id"]](self.ctx)
        self.mode = mode
        mode.start(idx, a["params"])
        time.sleep(1.5)  # aygit acilamadiysa surec bu surede cikar
        ok, err = mode.health()
        if not ok:
            mode.stop()
            self.mode = None
            raise RuntimeError(err)
        a.update(status="running", error="")
        self.note(M("{name} çalışıyor (alıcı {serial})", name=self._name(a["id"]), serial=a["serial"]))

    def _launch_stack(self, serial):
        a = self.active
        st = stacks.BY_ID[a["id"]]
        env = {"SDR_SERIAL": serial, "SDR_INDEX": self._index(serial),
               "WEB_PORT": self.cfg["web_port"]}
        prepare.run(st, self.cfg, env)
        ok, out = self.docker.compose(st, ["up", "-d", "--remove-orphans"], env)
        if not ok:
            raise RuntimeError(out or M("docker compose başarısız"))
        end = time.monotonic() + 60
        while time.monotonic() < end:
            state, detail = self.docker.stack_state(st)
            if state == "running":
                break
            if state == "error":
                raise RuntimeError(M("{detail} | {logs}", detail=detail, logs=self.docker.logs(st["main"])))
            time.sleep(2)
        a.update(status="running", error="", port=self.cfg["web_port"])
        self.note(M("{name} çalışıyor (alıcı {serial})", name=st["name"], serial=serial))

    def _stop_active(self):
        if self.mode:
            self.mode.stop()
            self.mode = None
        if self.active and self.active["kind"] == "stack":
            self.docker.compose(stacks.BY_ID[self.active["id"]], ["down"], timeout=120)
        # Hub disinda baslatilmis olabilecek digerlerini de kapat: dongle cakismasin.
        for st in stacks.STACKS:
            if st.get("role") != "adsb" and self.docker.available(st) \
                    and self.docker.stack_state(st)[0] != "stopped":
                self.docker.compose(st, ["down"], timeout=120)
        if self.active:
            self.note(M("{name} durduruldu", name=self._name(self.active["id"])))
        self.active = None

    # --- ADS-B ------------------------------------------------------------
    def _adsb_env(self):
        _, adsb_serial, _, _ = self.roles()
        return {"ADSB_SDR_SERIAL": adsb_serial or "", "ADSB_PORT": self.cfg["adsb_port"]}

    def _start_adsb(self):
        st = stacks.BY_ID["adsb"]
        ok, out = self.docker.compose(st, ["up", "-d"], self._adsb_env())
        self.adsb_paused = False
        self.note(M("ADS-B çalışıyor") if ok else M("ADS-B başlatılamadı: {error}", error=out))

    def _stop_adsb(self):
        # "down": durmus konteyner birakma, yoksa "cikti" hatasi gibi gorunur.
        self.docker.compose(stacks.BY_ID["adsb"], ["down"], timeout=120)

    def _resume_adsb(self):
        if self.adsb_paused and self.adsb_wanted:
            self.note(M("ADS-B geri açılıyor"))
            self._start_adsb()
        self.adsb_paused = False

    # --- kalicilik --------------------------------------------------------
    def _save(self):
        data = {"adsb_wanted": self.adsb_wanted, "active": None}
        if self.active and not self.modes.get(self.active["id"], modes.Mode).one_shot:
            data["active"] = {k: self.active[k] for k in ("kind", "id", "params")}
        tmp = self.state_file + ".tmp"
        try:
            with open(tmp, "w") as fh:
                json.dump(data, fh)
            os.replace(tmp, self.state_file)
        except OSError as exc:
            log.warning("durum kaydedilemedi: %s", exc)

    def boot(self):
        """Acilista onceki durumu geri yukler ve gozetimi baslatir."""
        saved = {}
        try:
            with open(self.state_file) as fh:
                saved = json.load(fh)
        except (OSError, ValueError):
            pass
        self.adsb_wanted = saved.get("adsb_wanted", self.adsb_wanted)
        prev = saved.get("active")

        def restore():
            nonlocal prev
            dongles, _, _, shared = self.roles()
            wanted = self.cfg["mode_serial"]
            if prev and wanted and wanted not in [d["serial"] for d in dongles]:
                # Modlara ayrilan alici yok: onceki modu ADS-B'nin alicisina tasima.
                self.note(M("Mod alıcısı (seri {serial}) takılı değil; önceki mod geri yüklenmedi", serial=wanted))
                prev = None
            if prev and (prev["id"] in self.modes or prev["id"] in stacks.BY_ID):
                try:
                    if prev["kind"] == "mode":
                        params = self.modes[prev["id"]](self.ctx).clean(prev.get("params"))
                    else:
                        params = {}
                    self._start(prev["kind"], prev["id"], params)
                except (ParamError, RuntimeError) as exc:
                    self.note(M("Önceki mod geri yüklenemedi: {error}", error=i18n.of(exc)))
                    self.active = None
            if self.adsb_wanted and not (shared and self.active):
                self._start_adsb()
            elif shared and self.active:
                self.adsb_paused = self.adsb_wanted

        self._run(M("Açılıyor"), restore)
        threading.Thread(target=self._watchdog, daemon=True, name="watchdog").start()

    # --- gozetim ----------------------------------------------------------
    def _watchdog(self):
        while True:
            time.sleep(2)
            if self.switching or not self.active:
                continue
            try:
                self._check()
            except Exception:
                log.exception("gozetim hatasi")

    def _check(self):
        a = self.active
        if a["kind"] == "stack":
            state, detail = self.docker.stack_state(stacks.BY_ID[a["id"]])
            if state in ("error", "stopped") and a["status"] == "running":
                a.update(status="error", error=detail or M("konteyner durdu"))
                self.note(M("{name} hatası: {error}", name=self._name(a["id"]), error=a["error"]))
            elif state == "running" and a["status"] == "error":
                a.update(status="running", error="")
            return
        mode = self.mode
        if not mode or a["status"] not in ("running", "finished"):
            return
        ok, err = mode.health()
        if ok:
            if mode.finished and a["status"] != "finished":
                a["status"] = "finished"
            return
        now = time.time()
        recent = [t for t in self._restarts if now - t < RESTART_WINDOW]
        if len(recent) >= MAX_RESTARTS:
            a.update(status="error", error=M("Art arda çöktüğü için durduruldu: {error}", error=err))
            self.note(M("{name} durduruldu: {error}", name=self._name(a["id"]), error=err))
            mode.stop()
            self.mode = None
            return
        self._restarts.append(now)
        self.note(M("{name} çöktü ({error}); yeniden başlatılıyor ({n}/{max})", name=self._name(a["id"]), error=err,
                    n=len(recent) + 1, max=MAX_RESTARTS))

        def again():
            if self.active is not a:
                return
            mode.stop()
            time.sleep(2 * (len(recent) + 1))
            a["status"] = "starting"
            self._launch_mode()
        try:
            self._run(M("{name} yeniden başlatılıyor", name=self._name(a["id"])), again)
        except Busy:
            pass

    # --- kayit ------------------------------------------------------------
    def record(self, on):
        pipe = self.mode.pipeline if self.mode else None
        if not pipe:
            raise ParamError(M("Ses kaydı yalnızca ses modlarında yapılır"))
        if on:
            a = self.active
            freq = a["params"].get("freq")
            tag = f"{freq:.4f}MHz" if isinstance(freq, float) else a["id"]
            path = os.path.join(self.rec_dir, "ses_{}_{}.wav".format(
                time.strftime("%Y%m%d_%H%M%S"), tag))
            pipe.start_recording(path)
            return os.path.basename(path)
        info = pipe.stop_recording()
        return os.path.basename(info["path"]) if info else None

    def recordings(self):
        out = []
        for name in os.listdir(self.rec_dir):
            path = os.path.join(self.rec_dir, name)
            if os.path.isfile(path):
                st = os.stat(path)
                out.append({"name": name, "size": st.st_size, "mtime": int(st.st_mtime)})
        return sorted(out, key=lambda r: r["mtime"], reverse=True)

    def recording_path(self, name):
        if not name or os.path.basename(name) != name or name.startswith("."):
            raise ParamError(M("Geçersiz dosya adı"))
        path = os.path.join(self.rec_dir, name)
        if not os.path.isfile(path):
            raise ParamError(M("Dosya yok"))
        return path
