# SDR Hub: a web control panel for RTL-SDR, in Docker

**English** · [Türkçe](README.tr.md)

SDR Hub turns one or two RTL-SDR dongles and a Raspberry Pi (or any Linux
box) into a self-hosted radio station you drive from a browser. Click a band
on the spectrum dial and the hub starts the right decoder on the right
dongle, restarts it if it crashes, and comes back in the same mode after a
reboot.

![SDR Hub web UI: spectrum dial, FM band sweep and waterfall](docs/sdr-hub-spectrum.png)

One `docker compose up`. No build step for the UI, no cloud account, receive only.

## What it does

| Mode | What you get | Decoder |
|------|--------------|---------|
| Radio receiver | Wide FM, narrow FM, AM, USB, LSB; live MP3 stream in the browser, WAV recording | rtl_fm |
| Frequency scanner | Squelch scanning of a frequency list: airband, PMR446, marine VHF, 2 m | rtl_fm |
| ADS-B aircraft tracking | tar1090 map, feeds FlightAware and Flightradar24 | ultrafeeder (readsb) |
| AIS ship tracking | Ships on a map | AIS-catcher |
| ACARS | Air-to-ground data messages | acarsdec |
| VDL Mode 2 | Aircraft digital data link | dumpvdl2 |
| APRS | Amateur packet positions and messages, on a map | Dire Wolf |
| Pagers | POCSAG 512/1200/2400, FLEX | multimon-ng |
| Wireless sensors | 315/433/868 MHz weather stations, TPMS, doorbells, remotes | rtl_433 |
| GSM base station scan | Public broadcast info of nearby cells: ARFCN, power, MCC/MNC, LAC, cell ID | gr-gsm |
| Spectrum sweep | Power plot, waterfall, strongest signals; click a peak to listen | rtl_power |
| Raw IQ capture | `.cu8` files for inspectrum, URH, GNU Radio | rtl_sdr |
| Receiver test | Sample loss and PPM offset | rtl_test |
| Satellite passes | ISS and Meteor-M pass predictions for your location | PyEphem |

The hub also starts and stops these full applications for you, each from its
own `docker-compose.yml`, and hands them the dongle you picked:

| Application | Folder |
|-------------|--------|
| OpenWebRX | `openwebrx/` |
| SDR++ in the browser (noVNC, with audio) | `sdrpp-server/` |
| PhantomSDR | `phantomsdr/` |
| ShinySDR | `shinysdr/` |
| SatDump, Meteor-M LRPT weather satellite images | `satdump/` |
| Radiosonde tracking (radiosonde_auto_rx) | `radiosonde/` |

![Listening to FM broadcast in the radio receiver](docs/sdr-hub-radio.png)

## Install

You need Docker with the Compose plugin and at least one RTL-SDR (RTL2832U)
dongle. Tested on a Raspberry Pi 5 (arm64) with Nooelec NESDR SMArt dongles;
any arm64 or amd64 Linux host should work.

```bash
git clone https://github.com/dikeckaan/rtl-sdr-web-control.git sdr
```

```bash
cd sdr && ./install.sh
```

The script creates `.env`, blacklists the kernel DVB-T driver so SDR software
can claim the dongle (the only step that asks for `sudo`), then builds and
starts the hub. The first build takes 10 to 15 minutes on a Raspberry Pi 5.

Open `http://<device>:8091`.

Station position, feeder keys and the portal password live in `.env`. After
editing it:

```bash
docker compose up -d
```

## Languages

The interface ships in 14 languages: English, Türkçe, Deutsch, Français,
Español, Italiano, Português, Nederlands, Polski, Русский, Українська, 日本語,
简体中文 and 한국어. It follows the browser language; change it from the menu
in the top right corner, or link straight to one with `?lang=de`. Set the
fallback with `HUB_LANG` in `.env`.

To add a language, copy `hub/app/locales/en.json` to `<code>.json`, translate
the values and check it:

```bash
python3 hub/tools/i18n_keys.py
```

## One dongle or two

- **Two dongles:** one stays on ADS-B around the clock, the other moves
  between modes. They are pinned by serial number (`ADSB_SDR_SERIAL`,
  `MODE_SDR_SERIAL` in `.env`), so USB re-enumeration cannot swap them.
- **One dongle:** starting a mode pauses ADS-B; stopping the mode brings
  ADS-B back by itself.

Serial numbers show when you hover a receiver in the top right corner of the
portal, and in `rtl_test -t`.

## Ports

| Port | What |
|------|------|
| 8091 | Portal (`HUB_PORT`) |
| 8090 | The full application that is currently running: OpenWebRX, SDR++ and so on (`WEB_PORT`) |
| 8092 | ADS-B map, tar1090 (`ADSB_PORT`) |
| 8754 | Flightradar24 feeder status |

## Left out on purpose

- **GSM call or SMS content.** That is unlawful interception. The GSM mode
  only lists what base stations broadcast publicly.
- **Transmitting.** RTL-SDR dongles are receivers.
- **NOAA APT.** NOAA-15, 18 and 19 were retired in 2025. Use SatDump with
  Meteor-M for weather satellite images.
- **HF below 24 MHz.** These dongles need an upconverter or a direct-sampling
  mod for that.
- **DAB+ and DMR/P25/TETRA digital voice.** No dedicated mode; OpenWebRX
  covers some of it.

Listening to radio traffic is regulated differently in every country. Check
what you are allowed to receive, record and share where you live.

## Security

The hub mounts the Docker socket so it can manage the other compose files.
Anyone who can reach the portal is effectively an administrator of the host.
If you expose it beyond your LAN, set `HUB_PASSWORD` in `.env` and put it
behind a reverse proxy with TLS (Cloudflare Tunnel, Caddy and so on).

User input never reaches a shell: parameters are parsed into numbers, range
checked and passed as an argument list. The UI builds the page with
`textContent` only, so text received over the air cannot inject markup.

## How it works

```
browser ──► hub (8091)
             ├─ native modes: rtl_fm / rtl_433 / AIS-catcher / ... as supervised subprocesses
             │    └─ audio: rtl_fm → PCM pump (fills silence) → ffmpeg → MP3 to every listener
             └─ docker compose for the full applications (8090) and ADS-B (8092)
```

- `hub/app/manager.py`: switching (one lock, in the background), dongle
  roles, a watchdog that restarts a crashed mode up to three times, state
  persisted in `data/hub_state.json`.
- `hub/app/modes.py`: parameter schema and command line of every mode.
- `hub/app/params.py`: input validation.
- `hub/app/proc.py`: subprocesses and the audio pipeline. Retuning restarts
  only `rtl_fm`; the encoder and the listeners stay connected.
- `hub/app/parsers.py`: turns decoder output into rows for the UI.
- `hub/app/stacks.py`, `prepare.py`: the full applications and how each is
  pointed at the chosen dongle.
- `hub/app/i18n.py`, `locales/`: translations. Log lines and errors are
  stored language-neutral and rendered in the language of each request.
- `hub/app/static/`: the UI. Plain HTML, CSS and JavaScript.

## Development

Logic tests need no hardware and no Docker:

```bash
python3 -m unittest discover -s hub/tests
```

Rebuild the hub with your changes:

```bash
docker compose up -d --build
```

Update the prebuilt images:

```bash
for d in ultrafeeder openwebrx phantomsdr radiosonde; do docker compose -f $d/docker-compose.yml pull; done
```

## Troubleshooting

- **"No receiver found" in the portal.** Run `lsusb | grep 0bda`. If the
  dongle is missing, the problem is on the USB side. `error -71` or
  `not accepting address` in `dmesg | tail` means it is not getting enough
  power: use a powered USB hub.
- **`usb_claim_interface error -6`.** Another process holds the dongle. Check
  `docker ps` for an SDR container started outside the hub.
- **The decoder runs but shows nothing.** It is usually the antenna. Open the
  band in Spectrum sweep; if nothing rises above the noise floor there, the
  decoder has nothing to decode either.

## Third-party components

The UI bundles the Archivo typeface (SIL OFL 1.1) and Leaflet (BSD-2-Clause)
under `hub/app/static/vendor/`. Decoders are fetched from their own sources,
under their own licences, when the image is built.
