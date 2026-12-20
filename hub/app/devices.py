"""RTL-SDR dongle kesfi ve seri numarasi -> surucu indeksi cozumu.

Indeksler USB yeniden numaralandiginda degisebilir; bu yuzden her sey seri
numarasiyla sabitlenir ve indeks yalnizca bir surec baslatilmadan hemen once
cozulur.
"""
import ctypes
import ctypes.util
import glob
import os

# (vendor, product) -> RTL2832U tabanli alicilar
RTL_IDS = {("0bda", "2838"), ("0bda", "2832")}
SYSFS_GLOB = "/sys/bus/usb/devices/*"


def _read(path):
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError:
        return ""


def list_dongles(sysfs_glob=SYSFS_GLOB):
    """Takili RTL-SDR'leri sysfs'ten okur (aygiti acmadan)."""
    found = []
    for dev in sorted(glob.glob(sysfs_glob)):
        ids = (_read(os.path.join(dev, "idVendor")), _read(os.path.join(dev, "idProduct")))
        if ids not in RTL_IDS:
            continue
        found.append({
            "serial": _read(os.path.join(dev, "serial")),
            "product": _read(os.path.join(dev, "product")) or "RTL-SDR",
            "manufacturer": _read(os.path.join(dev, "manufacturer")),
            "usb_path": os.path.basename(dev),
        })
    return found


_lib = None


def _librtlsdr():
    global _lib
    if _lib is None:
        name = ctypes.util.find_library("rtlsdr")
        for cand in filter(None, [name, "librtlsdr.so.2", "librtlsdr.so.0"]):
            try:
                _lib = ctypes.CDLL(cand)
                break
            except OSError:
                continue
        else:
            raise RuntimeError("librtlsdr bulunamadi")
        _lib.rtlsdr_get_index_by_serial.argtypes = [ctypes.c_char_p]
        _lib.rtlsdr_get_index_by_serial.restype = ctypes.c_int
    return _lib


def index_of(serial):
    """Seri numarasinin o anki librtlsdr indeksi; yoksa None."""
    if not serial:
        return None
    try:
        idx = _librtlsdr().rtlsdr_get_index_by_serial(serial.encode())
    except RuntimeError:
        return None
    return idx if idx >= 0 else None


def assign_roles(dongles, adsb_serial="", mode_serial=""):
    """Hangi dongle ADS-B'ye, hangisi degisken modlara ayrilacak.

    Donus: (adsb, mode, shared). Tek dongle varsa ikisi ayni aygittir ve
    shared=True olur: ADS-B ile diger modlar ayni anda calisamaz.
    """
    serials = [d["serial"] for d in dongles]
    if not serials:
        return None, None, False
    if len(serials) == 1:
        return serials[0], serials[0], True
    adsb = adsb_serial if adsb_serial in serials else None
    mode = mode_serial if mode_serial in serials else None
    if adsb and mode == adsb:
        mode = None
    if not adsb:
        adsb = next(s for s in serials if s != mode)
    if not mode:
        mode = next((s for s in serials if s != adsb), adsb)
    return adsb, mode, adsb == mode
