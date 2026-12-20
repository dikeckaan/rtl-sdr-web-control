"""Hub'in kendi calistirdigi SDR modlari.

Her mod bir dongle'i (indeksle) alir, bir ya da birkac alt surec baslatir ve
olaylarini ctx.emit ile yayinlar. Surec yonetimi ve yeniden baslatma
manager.py'dedir; burada yalnizca "ne calisir, ciktisi nasil okunur" var.
"""
import json
import os
import shutil
import re
import time

import params as P
from i18n import M
import parsers
from proc import AudioPipeline, Proc, line_reader

GAIN = {"key": "gain", "label": "Kazanç (dB)", "type": "gain", "default": "auto"}
PPM = {"key": "ppm", "label": "PPM düzeltme", "type": "int", "default": 0, "min": -200, "max": 200}


def _gain_args(flag, gain):
    return [] if gain == "auto" else [flag, gain]


class Mode:
    id = ""
    name = ""
    category = ""
    description = ""
    audio = False
    view = "log"          # arayuzun sonuc gosterimi: log | table | map | spectrum | files
    schema = []
    presets = []
    one_shot = False

    def __init__(self, ctx):
        self.ctx = ctx
        self.pipeline = None
        self.main = None
        self.finished = False

    def catalog(self):
        return {"id": self.id, "name": self.name, "category": self.category,
                "description": self.description, "audio": self.audio, "view": self.view,
                "schema": self.schema, "presets": self.presets, "kind": "mode"}

    def clean(self, params):
        return P.clean(self.schema, params)

    def start(self, idx, params):
        raise NotImplementedError

    def retune(self, idx, params):
        """Varsayilan: tamamen yeniden baslat. Ses modlari bunu ezer."""
        self.stop()
        self.start(idx, params)

    def stop(self):
        if self.pipeline:
            self.pipeline.stop()
            self.pipeline = None
        if self.main:
            self.main.stop()
            self.main = None

    def health(self):
        """(saglikli_mi, hata_metni)."""
        proc = self.main
        if self.finished:
            return True, ""
        if proc is None:
            return False, M("süreç başlatılmadı")
        if proc.alive():
            # Cozucu ya da kodlayici olduyse mod "calisiyor" gorunmesin.
            pipe = self.pipeline
            for helper in ([*pipe.taps, pipe.encoder] if pipe else []):
                if helper and not helper.alive():
                    return False, M("{name} kapandı: {error}", name=helper.name, error=helper.error_text())
            return True, ""
        return False, proc.error_text() or M("{name} beklenmedik şekilde kapandı (kod {code})",
                                              name=proc.name, code=proc.returncode())

    def status(self):
        out = {}
        if self.main:
            out["diag"] = list(self.main.stderr_tail)[-8:]
        if self.pipeline:
            out.update(level=round(self.pipeline.level, 3),
                       squelch_open=self.pipeline.squelch_open,
                       listeners=len(self.pipeline.listeners),
                       recording=self.pipeline.recording)
        return out


# --- ses modlari ----------------------------------------------------------

DEMODS = {
    # ad: (rtl_fm -M, cikis hizi, ek argumanlar)
    "wbfm": ("wbfm", 32000, []),
    "fm": ("fm", 24000, ["-s", 24000]),
    "am": ("am", 12000, ["-s", 12000]),
    "usb": ("usb", 12000, ["-s", 12000]),
    "lsb": ("lsb", 12000, ["-s", 12000]),
}
DEMOD_OPTIONS = [
    {"value": "wbfm", "label": "Geniş FM (yayın)"},
    {"value": "fm", "label": "Dar FM"},
    {"value": "am", "label": "AM"},
    {"value": "usb", "label": "USB"},
    {"value": "lsb", "label": "LSB"},
]


def rtl_fm_argv(idx, demod, freqs_mhz, gain, ppm, squelch=0, rate=None):
    mod, out_rate, extra = DEMODS[demod]
    if rate:
        out_rate, extra = rate, ["-s", rate]
    argv = ["rtl_fm", "-d", idx, "-M", mod, *extra]
    for f in freqs_mhz:
        argv += ["-f", P.hz(f)]
    argv += _gain_args("-g", gain)
    if ppm:
        argv += ["-p", ppm]
    if squelch:
        argv += ["-l", squelch]
    return argv + ["-"], out_rate


class Radio(Mode):
    id = "radio"
    name = "Radyo alıcı"
    category = "Dinle"
    description = "FM yayın, hava bandı, amatör, deniz ve PMR: tek frekansı canlı dinle."
    audio = True
    view = "audio"
    schema = [
        {"key": "freq", "label": "Frekans (MHz)", "type": "freq", "default": 93.3},
        {"key": "demod", "label": "Kip", "type": "choice", "default": "wbfm", "options": DEMOD_OPTIONS},
        GAIN,
        {"key": "squelch", "label": "Susturucu", "type": "int", "default": 0, "min": 0, "max": 1000},
        PPM,
    ]
    presets = [
        {"group": "FM yayın", "label": "TRT FM", "params": {"freq": 93.3, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "Radyo Eksen", "params": {"freq": 96.2, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "Joy Türk", "params": {"freq": 97.4, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "Kral FM", "params": {"freq": 92.0, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "Power FM", "params": {"freq": 100.0, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "NTV Radyo", "params": {"freq": 102.8, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "Süper FM", "params": {"freq": 90.8, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "Radyo D", "params": {"freq": 98.8, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "Slow Türk", "params": {"freq": 95.3, "demod": "wbfm"}},
        {"group": "FM yayın", "label": "TRT Radyo 1", "params": {"freq": 95.6, "demod": "wbfm"}},
        {"group": "Hava bandı", "label": "Acil 121.5", "params": {"freq": 121.5, "demod": "am"}},
        {"group": "Hava bandı", "label": "İstanbul Kule", "params": {"freq": 118.1, "demod": "am"}},
        {"group": "Hava bandı", "label": "İstanbul Yaklaşma", "params": {"freq": 120.9, "demod": "am"}},
        {"group": "Hava bandı", "label": "İstanbul Yer", "params": {"freq": 119.1, "demod": "am"}},
        {"group": "Amatör", "label": "2 m çağrı", "params": {"freq": 145.5, "demod": "fm"}},
        {"group": "Amatör", "label": "2 m simpleks", "params": {"freq": 145.2, "demod": "fm"}},
        {"group": "Amatör", "label": "70 cm çağrı", "params": {"freq": 433.5, "demod": "fm"}},
        {"group": "Amatör", "label": "70 cm simpleks", "params": {"freq": 433.4, "demod": "fm"}},
        {"group": "Uydu", "label": "ISS ses / SSTV", "params": {"freq": 145.8, "demod": "fm"}},
        {"group": "Deniz", "label": "Kanal 16 (acil)", "params": {"freq": 156.8, "demod": "fm"}},
        {"group": "PMR446", "label": "PMR 1", "params": {"freq": 446.00625, "demod": "fm"}},
    ]

    def _source(self, idx, p):
        return rtl_fm_argv(idx, p["demod"], [p["freq"]], p["gain"], p["ppm"], p["squelch"])

    def start(self, idx, params):
        argv, rate = self._source(idx, params)
        self.pipeline = AudioPipeline(rate)
        self.rate = rate
        self.main = self.pipeline.set_source("rtl_fm", argv)

    def retune(self, idx, params):
        argv, rate = self._source(idx, params)
        if not self.pipeline or rate != self.rate:
            return super().retune(idx, params)
        # Yalnizca rtl_fm degisir; kodlayici ve dinleyiciler kopmaz.
        self.main = self.pipeline.set_source("rtl_fm", argv)


PMR = [round(446.00625 + 0.0125 * n, 5) for n in range(16)]


class Scanner(Radio):
    id = "scanner"
    name = "Frekans tarayıcı"
    category = "Dinle"
    description = "Bir frekans listesini susturucuyla tarar; konuşma olan kanalda durur."
    schema = [
        {"key": "freqs", "label": "Frekanslar (MHz, virgülle)", "type": "freqlist",
         "default": [121.5, 118.1, 120.9, 119.1], "max_items": 32},
        {"key": "demod", "label": "Kip", "type": "choice", "default": "am",
         "options": [o for o in DEMOD_OPTIONS if o["value"] != "wbfm"]},
        GAIN,
        {"key": "squelch", "label": "Susturucu", "type": "int", "default": 60, "min": 1, "max": 1000},
        PPM,
    ]
    presets = [
        {"key": "airband", "group": "Hazır listeler", "label": "İstanbul hava bandı",
         "params": {"freqs": [121.5, 118.1, 120.9, 119.1], "demod": "am", "squelch": 60}},
        {"key": "pmr", "group": "Hazır listeler", "label": "PMR446 (16 kanal)",
         "params": {"freqs": PMR, "demod": "fm", "squelch": 50}},
        {"key": "2m", "group": "Hazır listeler", "label": "Amatör 2 m",
         "params": {"freqs": [145.5, 145.2, 145.225, 145.25, 145.275, 145.3], "demod": "fm", "squelch": 50}},
        {"key": "marine", "group": "Hazır listeler", "label": "Deniz VHF",
         "params": {"freqs": [156.8, 156.3, 156.65, 156.4, 156.6], "demod": "fm", "squelch": 50}},
    ]

    def _source(self, idx, p):
        return rtl_fm_argv(idx, p["demod"], p["freqs"], p["gain"], p["ppm"], p["squelch"])


class Pager(Mode):
    id = "pager"
    name = "Çağrı cihazı (POCSAG/FLEX)"
    category = "Veri çöz"
    description = "Çağrı cihazı mesajlarını çözer."
    audio = True
    schema = [{"key": "freq", "label": "Frekans (MHz)", "type": "freq", "default": 153.35}, GAIN, PPM]
    presets = [{"group": "Frekans", "label": "153.350", "params": {"freq": 153.35}},
               {"group": "Frekans", "label": "466.075", "params": {"freq": 466.075}}]

    def start(self, idx, params):
        argv, rate = rtl_fm_argv(idx, "fm", [params["freq"]], params["gain"], params["ppm"], rate=22050)
        self.pipeline = AudioPipeline(rate)
        self.pipeline.add_tap("multimon-ng", [
            "multimon-ng", "-q", "-t", "raw", "-a", "POCSAG512", "-a", "POCSAG1200",
            "-a", "POCSAG2400", "-a", "FLEX", "-f", "alpha", "-",
        ], on_stdout=self._line)
        self.main = self.pipeline.set_source("rtl_fm", argv)

    def _line(self, line):
        msg = parsers.parse_multimon(line)
        if msg:
            self.ctx.emit(msg)


# Ag portlarini (AGW/KISS) acma: yalnizca cozucu olarak kullaniliyor.
DIREWOLF_CONF = "ADEVICE stdin null\nCHANNEL 0\nMYCALL N0CALL\nMODEM 1200\nAGWPORT 0\nKISSPORT 0\n"


class Aprs(Mode):
    id = "aprs"
    name = "APRS"
    category = "Veri çöz"
    description = "Amatör paket radyo konum ve mesajlarını çözer (144,800 MHz)."
    audio = True
    view = "map"
    schema = [{"key": "freq", "label": "Frekans (MHz)", "type": "freq", "default": 144.8}, GAIN, PPM]
    presets = [{"group": "Frekans", "label": "Avrupa 144.800", "params": {"freq": 144.8}},
               {"group": "Frekans", "label": "ISS 145.825", "params": {"freq": 145.825}}]

    def start(self, idx, params):
        conf = os.path.join(self.ctx.tmp_dir, "direwolf.conf")
        with open(conf, "w") as fh:
            fh.write(DIREWOLF_CONF)
        argv, rate = rtl_fm_argv(idx, "fm", [params["freq"]], params["gain"], params["ppm"], rate=24000)
        self.pipeline = AudioPipeline(rate)
        self.pipeline.add_tap("direwolf", [
            "direwolf", "-c", conf, "-r", rate, "-n", 1, "-b", 16, "-t", 0, "-q", "hd", "-",
        ], on_stdout=self._line)
        self.main = self.pipeline.set_source("rtl_fm", argv)

    def _line(self, line):
        pkt = parsers.parse_aprs(line)
        if pkt:
            self.ctx.emit(pkt)


# --- dongle'i dogrudan kullanan cozuculer ---------------------------------

class JsonLineMode(Mode):
    """stdout'a satir satir JSON yazan cozuculer icin ortak govde."""

    def argv(self, idx, params):
        raise NotImplementedError

    def transform(self, obj):
        return obj

    def start(self, idx, params):
        self.main = Proc(self.id, self.argv(idx, params))
        line_reader(self.main, self._line, f"{self.id}-out")

    def _line(self, line):
        if not line.startswith("{"):
            return
        try:
            obj = json.loads(line)
        except ValueError:
            return
        obj = self.transform(obj)
        if obj:
            self.ctx.emit(obj)


class Ais(JsonLineMode):
    id = "ais"
    name = "AIS gemi takip"
    category = "Takip et"
    description = "Gemilerin konum yayınlarını çözer ve haritada gösterir (161,975 / 162,025 MHz)."
    view = "map"
    schema = [GAIN, PPM]

    def argv(self, idx, p):
        argv = ["AIS-catcher", f"-d:{idx}", "-o", 5]
        if p["gain"] != "auto":
            argv += ["-gr", "TUNER", p["gain"], "RTLAGC", "off"]
        if p["ppm"]:
            argv += ["-p", p["ppm"]]
        return argv

    def transform(self, obj):
        return parsers.parse_ais(obj)


class Ism(JsonLineMode):
    id = "ism"
    name = "Kablosuz sensörler"
    category = "Veri çöz"
    description = "Hava istasyonu, lastik basıncı, kapı zili, kumanda gibi 433/868 MHz cihazları çözer."
    view = "table"
    schema = [
        {"key": "band", "label": "Bant", "type": "choice", "default": "433", "options": [
            {"value": "433", "label": "433.92 MHz"},
            {"value": "868", "label": "868.3 MHz"},
            {"value": "both", "label": "433 + 868 (sırayla)"},
            {"value": "315", "label": "315 MHz"},
        ]},
        GAIN, PPM,
    ]

    def argv(self, idx, p):
        freqs = {"433": ["433.92M"], "868": ["868.3M"], "315": ["315M"],
                 "both": ["433.92M", "868.3M"]}[p["band"]]
        argv = ["rtl_433", "-d", idx, "-F", "json", "-M", "level", "-M", "time:iso"]
        for f in freqs:
            argv += ["-f", f]
        if len(freqs) > 1:
            argv += ["-H", 30]
        if p["ppm"]:
            argv += ["-p", p["ppm"]]
        return argv + _gain_args("-g", p["gain"])

    def transform(self, obj):
        return parsers.parse_rtl433(obj)


class Acars(JsonLineMode):
    id = "acars"
    name = "ACARS"
    category = "Havacılık"
    description = "Uçak-yer veri mesajlarını çözer (VHF, 131 MHz)."
    view = "table"
    schema = [
        {"key": "freqs", "label": "Frekanslar (MHz)", "type": "freqlist",
         "default": [131.525, 131.725, 131.825], "max_items": 8, "max_span": 2.0},
        GAIN, PPM,
    ]

    def argv(self, idx, p):
        argv = ["acarsdec", "-e", "--output", "json:file", "--rtlsdr", idx]
        argv += _gain_args("-g", p["gain"])
        if p["ppm"]:
            argv += ["-p", p["ppm"]]
        return argv + [f"{f:.3f}" for f in p["freqs"]]

    def transform(self, obj):
        return parsers.parse_acars(obj)


class Vdl2(JsonLineMode):
    id = "vdl2"
    name = "VDL Mode 2"
    category = "Havacılık"
    description = "Uçakların sayısal veri bağlantısını çözer (136,975 MHz ve çevresi)."
    view = "table"
    schema = [
        {"key": "freqs", "label": "Frekanslar (MHz)", "type": "freqlist",
         "default": [136.975, 136.875, 136.775, 136.725], "max_items": 8, "max_span": 2.0},
        {"key": "gain", "label": "Kazanç (dB)", "type": "float", "default": 40, "min": 0, "max": 50},
        PPM,
    ]

    def argv(self, idx, p):
        argv = ["dumpvdl2", "--output", "decoded:json:file:path=-", "--rtlsdr", idx,
                "--gain", p["gain"]]
        if p["ppm"]:
            argv += ["--correction", p["ppm"]]
        return argv + [P.hz(f) for f in p["freqs"]]

    def transform(self, obj):
        return parsers.parse_vdl2(obj)


class Spectrum(Mode):
    id = "spectrum"
    name = "Spektrum tarama"
    category = "İncele"
    description = "Bir bandı sürekli tarar: güç grafiği, şelale ve en güçlü sinyaller."
    view = "spectrum"
    schema = [
        {"key": "start", "label": "Başlangıç (MHz)", "type": "freq", "default": 87.5},
        {"key": "end", "label": "Bitiş (MHz)", "type": "freq", "default": 108.0},
        {"key": "bin", "label": "Çözünürlük (kHz)", "type": "float", "default": 50, "min": 1, "max": 2000},
        GAIN, PPM,
    ]
    presets = [
        {"group": "Bantlar", "label": "FM yayın", "params": {"start": 87.5, "end": 108, "bin": 50}},
        {"group": "Bantlar", "label": "Hava bandı", "params": {"start": 118, "end": 137, "bin": 25}},
        {"group": "Bantlar", "label": "2 m amatör", "params": {"start": 144, "end": 146, "bin": 5}},
        {"group": "Bantlar", "label": "Deniz VHF", "params": {"start": 156, "end": 163, "bin": 12.5}},
        {"group": "Bantlar", "label": "433 ISM", "params": {"start": 432, "end": 436, "bin": 10}},
        {"group": "Bantlar", "label": "PMR446", "params": {"start": 446, "end": 446.2, "bin": 2}},
        {"group": "Bantlar", "label": "GSM 900", "params": {"start": 925, "end": 960, "bin": 100}},
        {"group": "Bantlar", "label": "DCS 1800", "params": {"start": 1805, "end": 1880, "bin": 200}},
        {"group": "Bantlar", "label": "Hidrojen çizgisi", "params": {"start": 1419, "end": 1422, "bin": 5}},
        {"group": "Bantlar", "label": "Genel bakış 50–1000", "params": {"start": 50, "end": 1000, "bin": 500}},
    ]
    MAX_BINS = 8000

    def clean(self, params):
        p = super().clean(params)
        if p["end"] <= p["start"]:
            raise P.ParamError(M("Bitiş frekansı başlangıçtan büyük olmalı"))
        bins = (p["end"] - p["start"]) * 1000 / p["bin"]
        if bins > self.MAX_BINS:
            raise P.ParamError(M("Çok fazla nokta ({n}); çözünürlüğü büyüt ya da aralığı daralt", n=int(bins)))
        return p

    def start(self, idx, params):
        span = params["end"] - params["start"]
        argv = ["rtl_power", "-d", idx,
                "-f", f"{P.hz(params['start'])}:{P.hz(params['end'])}:{int(params['bin'] * 1000)}",
                "-i", 2 if span <= 30 else 5, "-c", "20%"]
        argv += _gain_args("-g", params["gain"])
        if params["ppm"]:
            argv += ["-p", params["ppm"]]
        self.acc = parsers.SweepAccumulator()
        self.main = Proc("rtl_power", argv + ["-"])
        line_reader(self.main, self._line, "rtl_power-out")

    def _line(self, line):
        sweep = self.acc.feed(line)
        if sweep:
            sweep["peaks"] = parsers.find_peaks(sweep)
            self.ctx.emit(sweep)


class IqCapture(Mode):
    id = "iq"
    name = "Ham IQ kaydı"
    category = "İncele"
    description = "Seçilen frekanstan ham IQ örnekleri kaydeder (inspectrum, URH, GNU Radio için)."
    view = "files"
    one_shot = True
    schema = [
        {"key": "freq", "label": "Merkez frekans (MHz)", "type": "freq", "default": 433.92},
        {"key": "rate", "label": "Örnekleme hızı", "type": "choice", "default": 1024000, "options": [
            {"value": 250000, "label": "250 kS/s"}, {"value": 1024000, "label": "1.024 MS/s"},
            {"value": 2048000, "label": "2.048 MS/s"}, {"value": 2400000, "label": "2.4 MS/s"}]},
        {"key": "seconds", "label": "Süre (sn)", "type": "int", "default": 10, "min": 1, "max": 60},
        GAIN, PPM,
    ]

    def start(self, idx, params):
        name = "iq_{}_{:.4f}MHz_{}sps.cu8".format(
            time.strftime("%Y%m%d_%H%M%S"), params["freq"], params["rate"])
        self.path = os.path.join(self.ctx.rec_dir, name)
        need = params["rate"] * params["seconds"] * 2
        if shutil.disk_usage(self.ctx.rec_dir).free < need + 2_000_000_000:
            raise RuntimeError(M("Diskte yeterli boş yer yok; eski kayıtları sil."))
        argv = ["rtl_sdr", "-d", idx, "-f", P.hz(params["freq"]), "-s", params["rate"],
                "-n", params["rate"] * params["seconds"]]
        argv += _gain_args("-g", params["gain"])
        if params["ppm"]:
            argv += ["-p", params["ppm"]]
        self.finished = False
        self.main = Proc("rtl_sdr", argv + [self.path], stdout=None)
        self.ctx.emit({"text": M("Kayıt başladı: {name}", name=name)})

    def health(self):
        if self.main and not self.main.alive() and not self.finished:
            ok = self.main.returncode() == 0 and os.path.exists(self.path) \
                and os.path.getsize(self.path) > 0
            if not ok:
                return False, self.main.error_text() or M("kayıt başarısız")
            self.finished = True
            self.ctx.emit({"text": M("Kayıt tamamlandı: {name} ({mb} MB)", name=os.path.basename(self.path),
                                     mb=round(os.path.getsize(self.path) / 1e6, 1)), "done": True})
        return True, ""


class DongleTest(Mode):
    id = "test"
    name = "Alıcı testi"
    category = "İncele"
    description = "Örnek kaybını ve kristal sapmasını (PPM) ölçer; birkaç dakika çalıştır."
    schema = []

    def start(self, idx, params):
        self.main = Proc("rtl_test", ["rtl_test", "-d", idx, "-p"],
                         on_line=lambda l: self.ctx.emit({"text": l}))
        line_reader(self.main, lambda l: self.ctx.emit({"text": l}), "rtl_test-out")


class Gsm(Mode):
    id = "gsm"
    name = "GSM baz istasyonu tarama"
    category = "İncele"
    description = ("Çevredeki GSM hücrelerinin açık yayın bilgisini listeler: kanal, güç, "
                   "operatör, hücre kimliği. Görüşme içeriği çözülmez.")
    view = "table"
    one_shot = True
    schema = [
        {"key": "band", "label": "Bant", "type": "choice", "default": "GSM900", "options": [
            {"value": "GSM900", "label": "GSM 900"}, {"value": "DCS1800", "label": "DCS 1800"}]},
        {"key": "gain", "label": "Kazanç (dB)", "type": "float", "default": 40, "min": 0, "max": 50},
        PPM,
    ]

    def start(self, idx, params):
        self.finished = False
        self.found = 0
        argv = ["grgsm_scanner", "-b", params["band"], f"--args=rtl={idx}", "-g", params["gain"],
                "-p", params["ppm"]]
        self.main = Proc("grgsm_scanner", argv)
        line_reader(self.main, self._line, "grgsm-out")
        self.ctx.emit({"text": M("{band} taranıyor; birkaç dakika sürebilir.", band=params["band"])})

    def _line(self, line):
        cell = parsers.parse_gsm(line)
        if cell:
            self.found += 1
            self.ctx.emit(cell)

    def health(self):
        if self.main and not self.main.alive() and not self.finished:
            if self.main.returncode() != 0 and not self.found:
                return False, self.main.error_text() or M("tarama başarısız")
            self.finished = True
            self.ctx.emit({"text": M("Tarama bitti: {n} hücre bulundu.", n=self.found), "done": True})
        return True, ""


ALL = [Radio, Scanner, Ais, Acars, Vdl2, Aprs, Pager, Ism, Gsm, Spectrum, IqCapture, DongleTest]
