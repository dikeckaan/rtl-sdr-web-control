#!/bin/bash
# Meteor-M LRPT canli cozme. Cikti /output altina, durum 8080'de (JSON).
# SatDump 1.2'de "server" komutu yoktur; canli kip "live"dir.
PIPE="${SATDUMP_PIPELINE:-meteor_m2-x_lrpt}"
OUT="/output/$(date +%Y-%m-%d_%H-%M)_${PIPE}"
mkdir -p "$OUT"
exec satdump live "$PIPE" "$OUT" \
    --source rtlsdr ${SDR_SERIAL:+--source_id "$SDR_SERIAL"} \
    --samplerate "${SATDUMP_SAMPLERATE:-1.024e6}" \
    --frequency "${SATDUMP_FREQ:-137.9e6}" \
    --gain "${SATDUMP_GAIN:-40}" \
    --http_server 0.0.0.0:8080
