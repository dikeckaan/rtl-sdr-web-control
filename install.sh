#!/usr/bin/env bash
# SDR Hub kurulumu: Docker disinda host'a yalnizca DVB surucu engelini yazar.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
DIR="$(pwd -P)"

command -v docker >/dev/null || { echo "Docker kurulu degil: https://docs.docker.com/engine/install/"; exit 1; }
docker compose version >/dev/null || { echo "Docker Compose eklentisi gerekli."; exit 1; }

if [ ! -f .env ]; then
    cp .env.example .env
    echo ".env olusturuldu; istasyon konumunu ve besleme anahtarlarini duzenleyebilirsin."
fi
if grep -q '^SDR_DIR=' .env; then
    sed -i "s|^SDR_DIR=.*|SDR_DIR=${DIR}|" .env
else
    echo "SDR_DIR=${DIR}" >> .env
fi

# Cekirdegin DVB-T surucusu dongle'i kaparsa SDR yazilimlari acamaz.
BL=/etc/modprobe.d/blacklist-rtlsdr.conf
if [ ! -f "$BL" ] && ! grep -rqs 'blacklist dvb_usb_rtl28xxu' /etc/modprobe.d/; then
    echo "DVB surucusu engelleniyor (sudo gerekir): $BL"
    printf 'blacklist dvb_usb_rtl28xxu\nblacklist rtl2832\nblacklist rtl2832_sdr\n' | sudo tee "$BL" >/dev/null
    sudo modprobe -r dvb_usb_rtl28xxu 2>/dev/null || true
fi

mkdir -p data
docker compose up -d --build
PORT="$(grep -E '^HUB_PORT=' .env | cut -d= -f2 | awk '{print $1}')"
echo
echo "Hazir: http://$(hostname -I 2>/dev/null | awk '{print $1}'):${PORT:-8091}"
