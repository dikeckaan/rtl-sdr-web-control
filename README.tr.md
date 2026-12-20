# SDR Hub

[English](README.md) · **Türkçe**

![SDR Hub: spektrum kadranı ve FM bandı taraması](docs/sdr-hub-spectrum-tr.png)

Bir ya da iki RTL-SDR dongle'ı tek bir web portalından yöneten, tamamen Docker
tabanlı SDR istasyonu. Portaldaki spektrum kadranından bir banda tıklarsın;
hub doğru çözücüyü doğru dongle'da başlatır, çökerse yeniden kaldırır,
yeniden başlatmada kaldığı yerden devam eder.

RTL-SDR yalnızca alıcıdır: bu projede verici özelliği yoktur.

## Kurulum

Gerekenler: Docker ve Docker Compose eklentisi, en az bir RTL-SDR (RTL2832U).

```bash
git clone https://github.com/dikeckaan/rtl-sdr-web-control.git sdr
```

```bash
cd sdr && ./install.sh
```

Betik `.env` dosyasını oluşturur, `SDR_DIR` yolunu yazar, çekirdeğin DVB-T
sürücüsünü engeller (dongle'ı SDR yazılımlarına bırakması için; yalnızca bu
adım `sudo` ister) ve hub'ı derleyip başlatır. İlk derleme Raspberry Pi 5'te
10-15 dakika sürer.

Portal: `http://<cihaz>:8091`

İstasyon konumu, besleme anahtarları ve portal şifresi `.env` içindedir.
Değiştirdikten sonra:

```bash
docker compose up -d
```

## Diller

Arayüz 14 dilde: Türkçe, English, Deutsch, Français, Español, Italiano,
Português, Nederlands, Polski, Русский, Українська, 日本語, 简体中文, 한국어.
Dil tarayıcıdan kendiliğinden seçilir; sağ üstteki menüden değiştirilir ya
da `?lang=de` ile bağlantıya eklenir. Varsayılan `.env` içinde `HUB_LANG`.

Yeni dil eklemek: `hub/app/locales/en.json` dosyasını `<kod>.json` olarak
kopyala, değerleri çevir, `python3 hub/tools/i18n_keys.py` ile denetle.

## Portlar

| Port | Ne |
|------|----|
| 8091 | Portal (`HUB_PORT`) |
| 8090 | O an açık olan hazır uygulama: OpenWebRX, SDR++ vb. (`WEB_PORT`) |
| 8092 | ADS-B haritası, tar1090 (`ADSB_PORT`) |
| 8754 | Flightradar24 besleyici durumu |

## Bir dongle, iki dongle

- **İki dongle:** biri sürekli ADS-B'de kalır, diğeri modlar arasında gezer.
  `.env` içinde `ADSB_SDR_SERIAL` ve `MODE_SDR_SERIAL` ile seri numarasına
  sabitlenir; USB yeniden numaralansa da karışmaz.
- **Tek dongle:** bir mod başlattığında ADS-B duraklar, modu durdurduğunda
  kendiliğinden geri gelir.

Seri numaraları portalın sağ üstündeki alıcı kutularında (üstüne gelince)
ya da `rtl_test -t` çıktısında görünür.

## Modlar

Hub'ın kendi imajında çalışanlar:

| Mod | Ne yapar | Araç |
|-----|----------|------|
| Radyo alıcı | Geniş FM, dar FM, AM, USB, LSB; canlı MP3 akışı, WAV kaydı | rtl_fm |
| Frekans tarayıcı | Susturuculu çok frekans tarama (hava bandı, PMR446, deniz, 2 m) | rtl_fm |
| AIS gemi takip | Gemileri haritada gösterir | AIS-catcher |
| ACARS | Uçak-yer veri mesajları | acarsdec |
| VDL Mode 2 | Uçak sayısal veri bağlantısı | dumpvdl2 |
| APRS | Amatör konum paketleri, harita | direwolf |
| Çağrı cihazı | POCSAG 512/1200/2400, FLEX | multimon-ng |
| Kablosuz sensörler | 315/433/868 MHz cihazlar | rtl_433 |
| GSM baz istasyonu tarama | Hücrelerin açık yayın bilgisi: ARFCN, güç, MCC/MNC, LAC, hücre kimliği | gr-gsm |
| Spektrum tarama | Güç grafiği, şelale, en güçlü sinyaller | rtl_power |
| Ham IQ kaydı | inspectrum / URH / GNU Radio için `.cu8` | rtl_sdr |
| Alıcı testi | Örnek kaybı ve PPM sapması | rtl_test |

Hub'ın başlatıp durdurduğu hazır uygulamalar (her biri kendi klasöründe bir
`docker-compose.yml`):

| Uygulama | Klasör |
|----------|--------|
| ADS-B: ultrafeeder + PiAware + Flightradar24 | `ultrafeeder/` |
| OpenWebRX | `openwebrx/` |
| SDR++ (tarayıcıda, noVNC) | `sdrpp-server/` |
| PhantomSDR | `phantomsdr/` |
| ShinySDR | `shinysdr/` |
| SatDump (Meteor-M LRPT) | `satdump/` |
| Radyosonda takip (radiosonde_auto_rx) | `radiosonde/` |

Portalın alt kısmında ISS ve Meteor-M geçiş tahminleri, kayıtlar ve hub
günlüğü bulunur.

### Bilerek olmayanlar

- **GSM görüşme/SMS içeriği çözme:** yasa dışı dinlemedir, eklenmedi. GSM
  modu yalnızca baz istasyonlarının herkese açık yayın bilgisini listeler.
- **NOAA APT:** NOAA-15/18/19 2025'te hizmet dışı kaldı. Uydu görüntüsü için
  SatDump ile Meteor-M kullanılır.
- **HF (30 MHz altı):** bu dongle'lar yukarı çevirici ya da doğrudan
  örnekleme değişikliği olmadan HF almaz.
- **DAB+, DMR/P25/TETRA sayısal ses:** hub'da ayrı mod olarak yok.
  OpenWebRX bir kısmını kendi içinde çözer.

## Mimari

```
tarayıcı ──► hub (8091)
              ├─ kendi modları: rtl_fm / rtl_433 / AIS-catcher / ... alt süreçleri
              │    └─ ses: rtl_fm → PCM pompası (sessizlik doldurur) → ffmpeg → MP3
              └─ docker compose ile hazır uygulamalar (8090) ve ADS-B (8092)
```

- `hub/app/manager.py`: geçişler (tek kilit altında, arka planda), dongle
  rolleri, çöken modu en fazla 3 kez yeniden başlatan gözetim, durumun
  `data/hub_state.json` içinde saklanması.
- `hub/app/modes.py`: her modun parametre şeması ve komut satırı.
- `hub/app/params.py`: girdi doğrulama. Kullanıcı girdisi kabuğa gitmez;
  sayıya çevrilip sınırlandıktan sonra argüman listesine konur.
- `hub/app/proc.py`: alt süreçler ve ses hattı. Frekans değişince yalnızca
  `rtl_fm` yeniden başlar; kodlayıcı ve dinleyiciler kopmaz.
- `hub/app/parsers.py`: çözücü çıktılarını arayüz için sadeleştirir.
- `hub/app/stacks.py`, `prepare.py`: hazır uygulamaların listesi ve seçilen
  dongle'a göre yapılandırılması.
- `hub/app/i18n.py`, `locales/`: çeviri. Kaynak dil Türkçedir; günlük ve
  hata iletileri dilden bağımsız saklanır, yanıt verilirken çevrilir.
- `hub/app/static/`: arayüz (derleme adımı yok; düz HTML, CSS, JS).

Hub, diğer compose dosyalarını yönetmek için Docker soketine bağlanır. Bu,
portala erişen herkesin host üzerinde fiilen yönetici olması demektir:
portalı internete açacaksan `.env` içinde `HUB_PASSWORD` belirle ve bir ters
vekilin (Cloudflare Tunnel, Caddy vb.) arkasına koy.

## Geliştirme

Donanım gerektirmeyen mantık testleri:

```bash
python3 -m unittest discover -s hub/tests
```

Hub'ı değişikliklerle yeniden derlemek:

```bash
docker compose up -d --build
```

Tüm hazır imajları güncellemek:

```bash
for d in ultrafeeder openwebrx phantomsdr radiosonde; do docker compose -f $d/docker-compose.yml pull; done
```

## Sorun giderme

- **Portalda "Alıcı bulunamadı":** `lsusb | grep 0bda` çıktısına bak. Dongle
  listede yoksa USB tarafındadır. `dmesg | tail` içinde `error -71` ya da
  `not accepting address` görüyorsan güç yetmiyordur: dongle'ları kendi
  adaptörü olan bir USB hub'a tak.
- **`usb_claim_interface error -6`:** dongle'ı başka bir süreç tutuyor.
  `docker ps` ile hub dışında başlatılmış bir SDR konteyneri var mı bak.
- **Çözücü çalışıyor ama veri yok:** çoğu zaman antendir. Spektrum taramada
  ilgili bandı aç; gürültü tabanının üstünde sinyal görünmüyorsa çözücü de
  bir şey çözemez.

## Lisans ve üçüncü taraflar

Arayüz Archivo yazı tipini (SIL OFL 1.1) ve Leaflet'i (BSD-2-Clause)
`hub/app/static/vendor/` altında barındırır. Çözücüler kendi lisanslarıyla
imaj derlenirken kaynaklarından alınır.
