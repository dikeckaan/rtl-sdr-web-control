# SDR Hub: portal + tum yerel SDR modlari tek imajda.
# Derleme baglami: depo koku (docker compose -f hub/docker-compose.yml build)

FROM debian:trixie-slim AS build
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake git pkg-config ca-certificates \
        librtlsdr-dev libusb-1.0-0-dev libglib2.0-dev libsqlite3-dev \
        zlib1g-dev libxml2-dev libcjson-dev \
    && rm -rf /var/lib/apt/lists/*

# Surumler sabit: yeniden derlemeler ayni sonucu versin.
ARG LIBACARS_REF=v2.2.3
ARG DUMPVDL2_REF=v2.7.0
ARG ACARSDEC_REF=v4.7
ARG AISCATCHER_REF=v0.71

RUN git clone --depth 1 --branch ${LIBACARS_REF} https://github.com/szpajder/libacars /src/libacars \
    && cmake -S /src/libacars -B /src/libacars/build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /src/libacars/build -j"$(nproc)" \
    && cmake --install /src/libacars/build && ldconfig

RUN git clone --depth 1 --branch ${DUMPVDL2_REF} https://github.com/szpajder/dumpvdl2 /src/dumpvdl2 \
    && cmake -S /src/dumpvdl2 -B /src/dumpvdl2/build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /src/dumpvdl2/build -j"$(nproc)" \
    && cmake --install /src/dumpvdl2/build

RUN git clone --depth 1 --branch ${ACARSDEC_REF} https://github.com/f00b4r0/acarsdec /src/acarsdec \
    && cmake -S /src/acarsdec -B /src/acarsdec/build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /src/acarsdec/build -j"$(nproc)" \
    && cmake --install /src/acarsdec/build

RUN git clone --depth 1 --branch ${AISCATCHER_REF} https://github.com/jvde-github/AIS-catcher /src/aiscatcher \
    && cmake -S /src/aiscatcher -B /src/aiscatcher/build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /src/aiscatcher/build -j"$(nproc)" \
    && install -m755 /src/aiscatcher/build/AIS-catcher /usr/local/bin/AIS-catcher


FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends \
        rtl-sdr rtl-433 multimon-ng direwolf ffmpeg gr-gsm \
        python3 python3-flask python3-waitress python3-ephem \
        docker-cli docker-compose \
        libglib2.0-0t64 libsqlite3-0 libxml2 libcjson1 zlib1g \
        ca-certificates tzdata procps \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /usr/local/ /usr/local/
RUN ldconfig

WORKDIR /opt/hub
COPY hub/app/ /opt/hub/
EXPOSE 8091
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python3 -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8091/healthz',timeout=4).status==200 else 1)"
CMD ["python3", "-u", "server.py"]
