"""Alt surec yonetimi ve ses hatti.

AudioPipeline, kaynak surecten (rtl_fm) gelen ham PCM'i okur; susturucu
kapaliyken ya da yeniden ayarlanirken araya sessizlik doldurur, boylece MP3
kodlayici ve tarayicidaki oynatici hic kopmaz.
"""
import collections
import logging
import os
import queue
import select
import signal
import subprocess
import threading
import time
import wave

log = logging.getLogger("hub.proc")


class Proc:
    """Kendi surec grubunda calisan, stderr'i saklanan alt surec."""

    def __init__(self, name, argv, stdin=None, stdout=subprocess.PIPE, on_line=None, env=None):
        self.name = name
        self.argv = [str(a) for a in argv]
        self.stderr_tail = collections.deque(maxlen=40)
        self._on_line = on_line
        log.info("baslat %s: %s", name, " ".join(self.argv))
        self.p = subprocess.Popen(
            self.argv, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE,
            start_new_session=True, env=env, bufsize=0,
        )
        threading.Thread(target=self._drain_stderr, daemon=True, name=f"{name}-err").start()

    def _drain_stderr(self):
        for raw in iter(self.p.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if not line:
                continue
            self.stderr_tail.append(line)
            if self._on_line:
                try:
                    self._on_line(line)
                except Exception:  # satir isleyici hatasi sureci dusurmesin
                    log.exception("%s stderr isleyicisi", self.name)

    def alive(self):
        return self.p.poll() is None

    def returncode(self):
        return self.p.poll()

    def error_text(self):
        return " | ".join(list(self.stderr_tail)[-6:])

    def stop(self, timeout=3.0):
        if self.p.poll() is None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.p.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    self.p.wait(timeout=timeout)
                    break
                except subprocess.TimeoutExpired:
                    continue
        for fh in (self.p.stdin, self.p.stdout):
            try:
                if fh:
                    fh.close()
            except OSError:
                pass


def line_reader(proc, callback, name):
    """proc.stdout satirlarini callback'e veren arka plan is parcacigi."""
    def run():
        try:
            for raw in iter(proc.p.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line:
                    try:
                        callback(line)
                    except Exception:
                        log.exception("%s satir isleyicisi", name)
        except (OSError, ValueError):
            pass
    t = threading.Thread(target=run, daemon=True, name=name)
    t.start()
    return t


def _set_nonblocking(fh):
    os.set_blocking(fh.fileno(), False)


def _write_all(fh, data, deadline=0.5):
    """Bloklamayan boruya yazar; alici takilirsa veriyi dusurur (False doner)."""
    view = memoryview(data)
    end = time.monotonic() + deadline
    while view:
        try:
            n = os.write(fh.fileno(), view)
            view = view[n:]
        except BlockingIOError:
            if time.monotonic() > end:
                return False
            select.select([], [fh], [], 0.05)
        except (BrokenPipeError, OSError, ValueError):
            return False
    return True


def peak_level(pcm):
    """s16le PCM icin 0..1 arasi tepe degeri (seyrek ornekleyerek)."""
    n = len(pcm) // 2
    if n == 0:
        return 0.0
    samples = memoryview(pcm[: n * 2]).cast("h")
    step = max(1, n // 256)
    return min(1.0, max(abs(samples[i]) for i in range(0, n, step)) / 32768.0)


class AudioPipeline:
    GAP = 0.15  # bu kadar sure veri gelmezse sessizlik doldur
    MAX_WAV_BYTES = 1_000_000_000

    def __init__(self, rate, mp3=True, bitrate="96k"):
        self.rate = rate
        self.source = None
        self.taps = []          # PCM'i stdin'den alan cozuculer
        self.encoder = None
        self.listeners = set()
        self.level = 0.0
        self.squelch_open = False
        self.last_audio = 0.0
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wav = None
        self._wav_bytes = 0
        self.recording = None
        self._pump = None
        if mp3:
            self.encoder = Proc("ffmpeg", [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
                "-f", "s16le", "-ar", rate, "-ac", 1, "-i", "pipe:0",
                "-ar", 44100 if rate < 44100 else 48000,
                "-c:a", "libmp3lame", "-b:a", bitrate, "-flush_packets", 1,
                "-f", "mp3", "pipe:1",
            ], stdin=subprocess.PIPE)
            _set_nonblocking(self.encoder.p.stdin)
            threading.Thread(target=self._fanout, daemon=True, name="mp3-fanout").start()

    # --- kaynak -----------------------------------------------------------
    def set_source(self, name, argv):
        """Kaynagi (rtl_fm) baslatir ya da degistirir; kodlayici ayakta kalir."""
        with self._lock:
            old, self.source = self.source, None
        if old:
            old.stop()
        src = Proc(name, argv)
        _set_nonblocking(src.p.stdout)
        with self._lock:
            self.source = src
        if not self._pump:
            self._pump = threading.Thread(target=self._run, daemon=True, name="pcm-pump")
            self._pump.start()
        return src

    def add_tap(self, name, argv, on_stdout=None, on_stderr=None):
        tap = Proc(name, argv, stdin=subprocess.PIPE, on_line=on_stderr)
        _set_nonblocking(tap.p.stdin)
        if on_stdout:
            line_reader(tap, on_stdout, f"{name}-out")
        self.taps.append(tap)
        return tap

    # --- pompa ------------------------------------------------------------
    def _run(self):
        chunk_bytes = int(self.rate * 0.02) * 2  # 20 ms
        silence = bytes(chunk_bytes)
        last_data = time.monotonic()
        last_fill = last_data
        while not self._stop.is_set():
            with self._lock:
                src = self.source
            data = b""
            if src and src.alive():
                try:
                    ready, _, _ = select.select([src.p.stdout], [], [], 0.02)
                    if ready:
                        data = os.read(src.p.stdout.fileno(), 16384) or b""
                except (OSError, ValueError):
                    data = b""
            else:
                time.sleep(0.02)
            now = time.monotonic()
            if data:
                if len(data) % 2:
                    data = data[:-1]
                last_data = last_fill = now
                self.level = peak_level(data)
                self.squelch_open = True
                self.last_audio = time.time()
                self._emit(data)
            elif now - last_data > self.GAP:
                self.level = 0.0
                self.squelch_open = False
                due = int((now - last_fill) / 0.02)
                if due > 0:
                    last_fill += due * 0.02
                    self._emit(silence * min(due, 25))

    def _emit(self, pcm):
        if self.encoder and self.encoder.alive():
            _write_all(self.encoder.p.stdin, pcm)
        for tap in self.taps:
            if tap.alive():
                _write_all(tap.p.stdin, pcm, deadline=0.2)
        wav = self._wav
        if wav:
            try:
                wav.writeframes(pcm)
                self._wav_bytes += len(pcm)
            except (OSError, ValueError):
                self.stop_recording()
            if self._wav_bytes > self.MAX_WAV_BYTES:  # unutulan kayit diski doldurmasin
                self.stop_recording()

    # --- MP3 dagitimi -----------------------------------------------------
    def _fanout(self):
        out = self.encoder.p.stdout
        while not self._stop.is_set():
            try:
                data = out.read(4096)
            except (OSError, ValueError):
                break
            if not data:
                break
            for q in list(self.listeners):
                try:
                    q.put_nowait(data)
                except queue.Full:  # yavas dinleyici: eskiyi at, gec kalmasin
                    try:
                        q.get_nowait()
                        q.put_nowait(data)
                    except (queue.Empty, queue.Full):
                        pass
        for q in list(self.listeners):
            try:
                q.put_nowait(None)
            except queue.Full:
                pass

    def listen(self):
        """HTTP yaniti icin MP3 parcaciklari ureten jenerator."""
        q = queue.Queue(maxsize=256)
        self.listeners.add(q)
        try:
            while True:
                try:
                    data = q.get(timeout=10)
                except queue.Empty:
                    return
                if data is None:
                    return
                yield data
        finally:
            self.listeners.discard(q)

    # --- kayit ------------------------------------------------------------
    def start_recording(self, path):
        self.stop_recording()
        wav = wave.open(path, "wb")
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(self.rate)
        self.recording = {"path": path, "since": time.time()}
        self._wav_bytes = 0
        self._wav = wav

    def stop_recording(self):
        wav, self._wav = self._wav, None
        info, self.recording = self.recording, None
        if wav:
            try:
                wav.close()
            except OSError:
                pass
        return info

    def stop(self):
        self._stop.set()
        self.stop_recording()
        with self._lock:
            src, self.source = self.source, None
        for p in [src, *self.taps, self.encoder]:
            if p:
                p.stop()
        self.taps = []
