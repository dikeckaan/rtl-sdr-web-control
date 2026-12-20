"""Saf mantik testleri: donanim ve Docker gerektirmez.

    python3 -m unittest discover -s hub/tests
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))

import devices  # noqa: E402
import i18n  # noqa: E402
import i18n_keys  # noqa: E402
import params as P  # noqa: E402
import parsers  # noqa: E402
import modes  # noqa: E402
from proc import peak_level  # noqa: E402


class ParamTests(unittest.TestCase):
    schema = modes.Radio.schema

    def test_defaults_fill_in(self):
        p = P.clean(self.schema, {})
        self.assertEqual(p["freq"], 93.3)
        self.assertEqual(p["gain"], "auto")
        self.assertEqual(p["squelch"], 0)

    def test_comma_decimal_and_strings(self):
        self.assertEqual(P.clean(self.schema, {"freq": "100,5"})["freq"], 100.5)

    def test_rejects_out_of_range_and_garbage(self):
        for bad in (5, 5000, "abc", "1e999", "nan", True, "93.3; rm -rf /"):
            with self.assertRaises(P.ParamError, msg=repr(bad)):
                P.clean(self.schema, {"freq": bad})

    def test_rejects_unknown_choice(self):
        with self.assertRaises(P.ParamError):
            P.clean(self.schema, {"demod": "-h"})

    def test_gain_bounds(self):
        self.assertEqual(P.clean(self.schema, {"gain": "38.6"})["gain"], 38.6)
        with self.assertRaises(P.ParamError):
            P.clean(self.schema, {"gain": 99})

    def test_freqlist_span_limit(self):
        schema = modes.Acars.schema
        self.assertEqual(P.clean(schema, {"freqs": "131.525, 131.725"})["freqs"], [131.525, 131.725])
        with self.assertRaises(P.ParamError):
            P.clean(schema, {"freqs": [131.5, 136.9]})
        with self.assertRaises(P.ParamError):
            P.clean(schema, {"freqs": []})

    def test_spectrum_limits(self):
        mode = modes.Spectrum(None)
        with self.assertRaises(P.ParamError):
            mode.clean({"start": 100, "end": 90})
        with self.assertRaises(P.ParamError):
            mode.clean({"start": 50, "end": 1000, "bin": 1})
        for preset in mode.presets:
            mode.clean(preset["params"])

    def test_all_presets_validate(self):
        for cls in modes.ALL:
            mode = cls(None)
            mode.clean({})
            for preset in mode.presets:
                mode.clean(preset["params"])

    def test_argv_contains_only_validated_values(self):
        p = P.clean(self.schema, {"freq": 121.5, "demod": "am", "gain": 40, "squelch": 50, "ppm": -3})
        argv, rate = modes.rtl_fm_argv(1, p["demod"], [p["freq"]], p["gain"], p["ppm"], p["squelch"])
        self.assertEqual(rate, 12000)
        self.assertEqual(argv, ["rtl_fm", "-d", 1, "-M", "am", "-s", 12000, "-f", 121500000,
                                "-g", 40.0, "-p", -3, "-l", 50, "-"])


class ParserTests(unittest.TestCase):
    def test_pocsag(self):
        m = parsers.parse_multimon("POCSAG1200: Address: 1234567  Function: 3  Alpha:   TEST MESAJ<NUL>")
        self.assertEqual((m["proto"], m["address"], m["text"]), ("POCSAG1200", "1234567", "TEST MESAJ"))
        tone = parsers.parse_multimon("POCSAG512: Address:  100  Function: 0")
        self.assertEqual(tone["kind"], "Ton")
        self.assertIsNone(parsers.parse_multimon("multimon-ng 1.3.1"))

    def test_flex(self):
        m = parsers.parse_multimon("FLEX|2026-01-01 10:00:00|1600/2/K/A|05.031|001234567|ALN|Merhaba")
        self.assertEqual((m["address"], m["kind"], m["text"]), ("001234567", "ALN", "Merhaba"))

    def test_aprs_position(self):
        p = parsers.parse_aprs("[0.3] TA1ABC-9>APRS,WIDE1-1,WIDE2-1:!4101.50N/02858.30E>test")
        self.assertEqual(p["src"], "TA1ABC-9")
        self.assertEqual(p["path"], "WIDE1-1,WIDE2-1")
        self.assertAlmostEqual(p["lat"], 41.025, places=3)
        self.assertAlmostEqual(p["lon"], 28.9717, places=3)

    def test_aprs_without_position_and_noise(self):
        p = parsers.parse_aprs("[0] TA2XYZ>APRS:>durum metni")
        self.assertNotIn("lat", p)
        self.assertIsNone(parsers.parse_aprs("Dire Wolf version 1.7"))

    def test_aprs_southern_western(self):
        p = parsers.parse_aprs("[0] VK2ABC>APRS:!3351.00S/15112.00W-")
        self.assertLess(p["lat"], 0)
        self.assertLess(p["lon"], 0)

    def test_ais(self):
        s = parsers.parse_ais({"mmsi": 271000001, "type": 1, "lat": 41.01, "lon": 29.0,
                               "speed": 12.3, "heading": 511, "course": 360, "shipname": "DENEME  "})
        self.assertEqual(s["key"], "271000001")
        self.assertEqual(s["name"], "DENEME")
        self.assertNotIn("heading", s)
        self.assertNotIn("course", s)
        self.assertNotIn("lat", parsers.parse_ais({"mmsi": 1, "lat": 91, "lon": 181}))
        self.assertIsNone(parsers.parse_ais({"class": "AIS"}))

    def test_rtl433(self):
        e = parsers.parse_rtl433({"time": "t", "model": "Acurite", "id": 5, "channel": "A",
                                  "temperature_C": 21.5, "rssi": -3.1})
        self.assertEqual(e["key"], "Acurite/5/A")
        self.assertEqual(e["fields"], {"temperature_C": 21.5})
        self.assertIsNone(parsers.parse_rtl433({"time": "t"}))

    def test_acars_and_vdl2(self):
        a = parsers.parse_acars({"freq": 131.725, "tail": ".TC-JRE", "flight": "TK1234",
                                 "label": "H1", "text": " deneme "})
        self.assertEqual((a["tail"], a["text"]), ("TC-JRE", "deneme"))
        v = parsers.parse_vdl2({"vdl2": {"freq": 136975000, "sig_level": -20.1, "avlc": {
            "src": {"addr": "4BA9C9", "type": "Aircraft"}, "dst": {"addr": "10920A"},
            "acars": {"reg": ".TC-LLA", "flight": "TK0001", "label": "Q0", "msg_text": ""}}}})
        self.assertEqual((v["freq"], v["src"], v["kind"], v["tail"]), (136.975, "4BA9C9", "ACARS", "TC-LLA"))
        self.assertIsNone(parsers.parse_vdl2({"other": 1}))

    def test_gsm(self):
        c = parsers.parse_gsm("ARFCN:   12, Freq:  937.4M, CID: 12345, LAC:  5432, MCC: 286, MNC:   1, Pwr: -31")
        self.assertEqual((c["arfcn"], c["freq"], c["operator"], c["level"]), (12, 937.4, "Turkcell", -31))
        self.assertIsNone(parsers.parse_gsm("gr-osmosdr 0.2.0.0"))

    def test_sweep_joins_hops_and_emits_on_wrap(self):
        acc = parsers.SweepAccumulator()
        self.assertIsNone(acc.feed("2026-12-20, 10:00:00, 100000000, 101000000, 500000, 8, -30, -20"))
        self.assertIsNone(acc.feed("2026-12-20, 10:00:00, 101000000, 102000000, 500000, 8, -10, nan"))
        sweep = acc.feed("2026-12-20, 10:00:02, 100000000, 101000000, 500000, 8, -31, -21")
        self.assertEqual(sweep["db"], [-30, -20, -10, parsers.FLOOR_DB])
        self.assertEqual((sweep["start"], sweep["step"]), (100000000, 500000))
        self.assertIsNone(acc.feed("bozuk satir"))

    def test_sweep_single_line_per_pass(self):
        acc = parsers.SweepAccumulator()
        acc.feed("d, t, 100, 200, 10, 1, -5, -6")
        self.assertEqual(acc.feed("d, t, 100, 200, 10, 1, -7, -8")["db"], [-5, -6])

    def test_sweep_downsamples_keeping_peaks(self):
        acc = parsers.SweepAccumulator()
        values = ["-50"] * 4000
        values[1234] = "-5"
        acc.feed("d, t, 0, 1, 10, 1, " + ", ".join(values))
        sweep = acc.feed("d, t, 0, 1, 10, 1, -50")
        self.assertLessEqual(len(sweep["db"]), 1024)
        self.assertEqual(max(sweep["db"]), -5)

    def test_peaks(self):
        sweep = {"start": 100e6, "step": 1e6, "db": [-50, -50, -10, -50, -50, -30, -50, -50]}
        peaks = parsers.find_peaks(sweep)
        self.assertEqual([p["mhz"] for p in peaks], [102.5, 105.5])
        self.assertEqual(parsers.find_peaks({"start": 0, "step": 1, "db": [-50] * 20}), [])


class DeviceTests(unittest.TestCase):
    def _fake(self, root, name, vendor, product, serial):
        d = os.path.join(root, name)
        os.makedirs(d)
        for key, value in (("idVendor", vendor), ("idProduct", product), ("serial", serial),
                           ("product", "NESDR"), ("manufacturer", "Nooelec")):
            with open(os.path.join(d, key), "w") as fh:
                fh.write(value + "\n")

    def test_list_filters_non_rtl(self):
        with tempfile.TemporaryDirectory() as root:
            self._fake(root, "3-2.1", "0bda", "2838", "00000001")
            self._fake(root, "3-2", "05e3", "0610", "")
            found = devices.list_dongles(os.path.join(root, "*"))
        self.assertEqual([d["serial"] for d in found], ["00000001"])

    def test_roles(self):
        two = [{"serial": "A"}, {"serial": "B"}]
        self.assertEqual(devices.assign_roles([]), (None, None, False))
        self.assertEqual(devices.assign_roles([{"serial": "A"}], "A", "B"), ("A", "A", True))
        self.assertEqual(devices.assign_roles(two, "B", ""), ("B", "A", False))
        self.assertEqual(devices.assign_roles(two, "", "A"), ("B", "A", False))
        self.assertEqual(devices.assign_roles(two, "A", "A"), ("A", "B", False))
        self.assertEqual(devices.assign_roles(two, "yok", "yok"), ("A", "B", False))


class AudioTests(unittest.TestCase):
    def test_peak_level(self):
        self.assertEqual(peak_level(b""), 0.0)
        self.assertEqual(peak_level(bytes(200)), 0.0)
        self.assertAlmostEqual(peak_level((16384).to_bytes(2, "little", signed=True) * 100), 0.5)
        self.assertEqual(peak_level((-32768).to_bytes(2, "little", signed=True) * 3 + b"\x01"), 1.0)


class PipelineTests(unittest.TestCase):
    """Gercek alt sureclerle ses hatti: kaynak sustugunda akis kesilmemeli."""
    RATE = 8000
    BURSTY = ("import sys,time\n"
              "o=sys.stdout.buffer\n"
              "for _ in range(3):\n"
              "    for _ in range(10):\n"   # 0.2 sn ses, gercek zamanli
              "        o.write((1000).to_bytes(2,'little')*160); o.flush(); time.sleep(0.02)\n"
              "    time.sleep(0.4)\n")

    def _record(self, source_argv, seconds):
        import time
        import wave
        from proc import AudioPipeline
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "out.wav")
            pipe = AudioPipeline(self.RATE, mp3=False)
            try:
                pipe.start_recording(path)
                pipe.set_source("kaynak", source_argv)
                time.sleep(seconds)
                self.assertIsNotNone(pipe.stop_recording())
            finally:
                pipe.stop()
            with wave.open(path) as wav:
                return wav.readframes(wav.getnframes())

    def test_gaps_are_filled_with_silence(self):
        pcm = self._record([sys.executable, "-c", self.BURSTY], 1.7)
        seconds = len(pcm) / 2 / self.RATE
        # 3 x 0.2 sn ses + aralar: sessizlik doldurulmasa toplam ~0.6 sn olurdu.
        self.assertGreater(seconds, 1.3)
        self.assertLess(seconds, 2.0)
        samples = memoryview(pcm).cast("h")
        self.assertIn(1000, samples)
        self.assertIn(0, samples)

    def test_dead_source_still_produces_stream(self):
        pcm = self._record([sys.executable, "-c", "pass"], 0.8)
        self.assertGreater(len(pcm) / 2 / self.RATE, 0.4)
        self.assertEqual(set(pcm), {0})

    def test_source_can_be_swapped_without_restarting_sinks(self):
        import time
        from proc import AudioPipeline
        pipe = AudioPipeline(self.RATE, mp3=False)
        try:
            first = pipe.set_source("a", [sys.executable, "-c", "import time; time.sleep(5)"])
            second = pipe.set_source("b", [sys.executable, "-c", "import time; time.sleep(5)"])
            time.sleep(0.2)
            self.assertFalse(first.alive())
            self.assertTrue(second.alive())
        finally:
            pipe.stop()
        self.assertFalse(second.alive())


class I18nTests(unittest.TestCase):
    def test_message_is_turkish_text_and_translates_with_arguments(self):
        msg = i18n.M("{label}: sayı olmalı", label="Frekans (MHz)")
        self.assertEqual(msg, "Frekans (MHz): sayı olmalı")
        self.assertEqual(i18n.text(msg, "en"), "Frequency (MHz): must be a number")
        self.assertEqual(i18n.text(msg, "tr"), "Frekans (MHz): sayı olmalı")

    def test_nested_messages_and_exceptions_stay_translatable(self):
        err = i18n.of(P.ParamError(i18n.M("Bilinmeyen mod")))
        note = i18n.M("Hata, {label}: {error}", label=i18n.M("Durduruluyor"), error=err)
        self.assertEqual(i18n.render({"log": [{"text": note}]}, "en"),
                         {"log": [{"text": "Error, Stopping: Unknown mode"}]})
        self.assertEqual(i18n.of(RuntimeError("rtl_fm: usb_open error")), "rtl_fm: usb_open error")

    def test_language_choice(self):
        self.assertEqual(i18n.pick("tr", "en-US,en;q=0.9"), "tr")
        self.assertEqual(i18n.pick("", "tr-TR,tr;q=0.9,en;q=0.8"), "tr")
        self.assertEqual(i18n.pick("xx", "en-GB;q=0.7,tr;q=0.2"), "en")
        self.assertEqual(i18n.pick("", "tlh"), "en")

    def test_catalog_is_translated_but_keeps_ids_and_preset_keys(self):
        item = i18n.catalog([modes.Scanner(None).catalog()], "en")[0]
        self.assertEqual((item["id"], item["name"]), ("scanner", "Frequency scanner"))
        self.assertEqual([p["key"] for p in item["presets"]], ["airband", "pmr", "2m", "marine"])
        self.assertEqual(item["presets"][0]["label"], "Istanbul airband")

    def test_every_locale_is_complete(self):
        keys = i18n_keys.all_keys()
        locales = i18n_keys.load_locales()
        self.assertIn("en", locales)
        problems = [p for code, table in locales.items() for p in i18n_keys.check(code, table, keys)]
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
