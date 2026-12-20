"""SDR Hub web sunucusu: portal, API ve canli ses akisi."""
import hmac
import logging
import os
import sys

from flask import Flask, Response, jsonify, request, send_file, send_from_directory
from waitress import serve

import i18n
import sat
from manager import Busy, Hub
from params import ParamError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                    stream=sys.stdout)
log = logging.getLogger("hub.http")


def _float(value, default):
    try:
        return float(str(value).lower().replace("m", "").strip())
    except (TypeError, ValueError):
        return default


def load_config(env=os.environ):
    base = env.get("SDR_DIR", "/opt/sdr")
    return {
        "base_dir": base,
        "env_file": os.path.join(base, ".env"),
        "data_dir": env.get("HUB_DATA_DIR", os.path.join(base, "data")),
        "adsb_serial": env.get("ADSB_SDR_SERIAL", "").strip(),
        "mode_serial": env.get("MODE_SDR_SERIAL", "").strip(),
        "adsb_port": int(env.get("ADSB_PORT", "8092")),
        "web_port": int(env.get("WEB_PORT", "8090")),
        "adsb_autostart": env.get("ADSB_AUTOSTART", "1") not in ("0", "false", "no"),
        "lat": _float(env.get("STATION_LAT"), 41.0),
        "lon": _float(env.get("STATION_LON"), 29.0),
        "alt": _float(env.get("STATION_ALT"), 50.0),
        "user": env.get("HUB_USER", "admin"),
        "password": env.get("HUB_PASSWORD", ""),
        "lang": env.get("HUB_LANG", "").strip().lower() or i18n.DEFAULT,
    }


def create_app(hub, cfg):
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.json.ensure_ascii = False

    def lang():
        """Istegin dili: arayuzun sectigi (X-Lang), yoksa tarayicinin tercihi."""
        return i18n.pick(request.headers.get("X-Lang") or request.args.get("lang"),
                         request.headers.get("Accept-Language"), cfg["lang"])

    def say(value):
        return i18n.render(value, lang())

    @app.before_request
    def guard():
        if request.path == "/healthz":
            return None
        if cfg["password"]:
            auth = request.authorization
            ok = auth and auth.type == "basic" \
                and hmac.compare_digest(auth.username or "", cfg["user"]) \
                and hmac.compare_digest(auth.password or "", cfg["password"])
            if not ok:
                return Response(i18n.text(i18n.M("Giriş gerekli"), lang()), 401, {"WWW-Authenticate": 'Basic realm="SDR Hub"'})
        # Baska sitelerden form ile tetiklenmesin: degistiren istekler JSON olmali.
        if request.method not in ("GET", "HEAD") and not request.is_json:
            return jsonify(error=say(i18n.M("JSON bekleniyor"))), 415
        return None

    @app.errorhandler(ParamError)
    def bad_param(exc):
        return jsonify(error=say(i18n.of(exc))), 400

    @app.errorhandler(Busy)
    def busy(exc):
        return jsonify(error=say(i18n.of(exc))), 409

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html", max_age=0)

    @app.get("/api/i18n")
    def strings():
        code = lang()
        table = {} if code == i18n.SOURCE else {k: v for k, v in i18n.table(code).items()
                                                 if not k.startswith("_")}
        return jsonify(lang=code, languages=i18n.languages(), strings=table)

    @app.get("/api/catalog")
    def catalog():
        return jsonify(items=i18n.catalog(hub.catalog(), lang()))

    @app.get("/api/state")
    def state():
        return jsonify(say(hub.snapshot()))

    @app.post("/api/start")
    def start():
        body = request.get_json(silent=True) or {}
        hub.request_start(str(body.get("id", "")), body.get("params"))
        return jsonify(ok=True)

    @app.post("/api/stop")
    def stop():
        hub.request_stop()
        return jsonify(ok=True)

    @app.post("/api/adsb")
    def adsb():
        hub.request_adsb(bool((request.get_json(silent=True) or {}).get("on")))
        return jsonify(ok=True)

    @app.get("/api/events")
    def events():
        since = request.args.get("since", 0, type=int)
        with hub._ev_lock:
            evs = [e for e in hub.events if e["seq"] > since]
            sweep = hub.sweep if hub.sweep and hub.sweep["seq"] > since else None
            return jsonify(seq=hub.seq, events=say(evs[-200:]), sweep=sweep)

    @app.get("/api/entities")
    def entities():
        with hub._ev_lock:
            return jsonify(items=say(list(hub.entities.values())))

    @app.get("/stream.mp3")
    def stream():
        pipe = hub.mode.pipeline if hub.mode else None
        if not pipe or not pipe.encoder:
            return jsonify(error=say(i18n.M("Ses akışı yok"))), 404
        return Response(pipe.listen(), mimetype="audio/mpeg",
                        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/record")
    def record():
        on = bool((request.get_json(silent=True) or {}).get("on"))
        return jsonify(file=hub.record(on))

    @app.get("/api/recordings")
    def recordings():
        return jsonify(items=hub.recordings())

    @app.get("/recordings/<name>")
    def recording(name):
        return send_file(hub.recording_path(name), as_attachment=True)

    @app.delete("/api/recordings/<name>")
    def delete_recording(name):
        os.remove(hub.recording_path(name))
        return jsonify(ok=True)

    @app.get("/api/passes")
    def passes():
        return jsonify(say(sat.passes(cfg["lat"], cfg["lon"], cfg["alt"],
                                      os.path.join(cfg["data_dir"], "tle.json"))))

    return app


def main():
    cfg = load_config()
    os.makedirs(cfg["data_dir"], exist_ok=True)
    hub = Hub(cfg)
    hub.boot()
    if not cfg["password"]:
        log.warning("HUB_PASSWORD bos: portal sifresiz. Disariya acacaksan .env icinde ayarla.")
    serve(create_app(hub, cfg), host="0.0.0.0", port=int(os.environ.get("HUB_PORT", "8091")),
          threads=32, channel_timeout=120, ident="sdr-hub")


if __name__ == "__main__":
    main()
