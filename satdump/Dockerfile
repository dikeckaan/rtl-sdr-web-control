FROM debian:bookworm-slim
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    git cmake make g++ pkg-config ca-certificates \
    librtlsdr-dev libusb-1.0-0-dev libfftw3-dev \
    libpng-dev libjpeg-dev zlib1g-dev \
    libnng-dev libcurl4-openssl-dev \
    libzstd-dev libtiff-dev \
    libvolk2-dev libarmadillo-dev \
    libsqlite3-dev libjemalloc-dev \
    && rm -rf /var/lib/apt/lists/*

# Surum sabit: ana dal 2.0 alfa oldu ve komut satiri tamamen degisti.
ARG SATDUMP_REF=1.2.2
RUN git clone --depth 1 --branch ${SATDUMP_REF} https://github.com/SatDump/SatDump.git /tmp/satdump && \
    cd /tmp/satdump && mkdir build && cd build && \
    cmake .. \
        -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_GUI=OFF \
        -DCMAKE_INSTALL_PREFIX=/usr \
        -DPLUGIN_SCRIPTING=OFF && \
    make -j$(nproc) && \
    make install && \
    rm -rf /tmp/satdump

RUN mkdir -p /output /root/.config/satdump

EXPOSE 8080
COPY start.sh /usr/local/bin/start-satdump.sh
CMD ["/usr/local/bin/start-satdump.sh"]
