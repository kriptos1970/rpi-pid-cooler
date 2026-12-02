ARG BUILD_FROM
FROM ${BUILD_FROM} AS build

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        build-essential \
        python3 \
        python3-dev \
        python3-setuptools \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --depth 1 --branch v79 https://github.com/joan2937/pigpio.git /pigpio \
    && cd /pigpio \
    && find . -type f -exec sed -i -re 's#/dev/pig(pio|out|err)#/tmp/pig\1#g' {} \; \
    && make \
    && make install

FROM ${BUILD_FROM}

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 \
        python3-venv \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /usr/local/lib/libpigpio* /usr/local/lib/
COPY --from=build /usr/local/bin/pig* /usr/local/bin/

RUN echo "/usr/local/lib" > /etc/ld.so.conf.d/pigpio.conf && ldconfig

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r /app/requirements.txt

COPY controller /app/controller
COPY root /

RUN chmod +x \
    /etc/s6-overlay/s6-rc.d/pigpiod/run \
    /etc/s6-overlay/s6-rc.d/controller/run

ENTRYPOINT ["/init"]
CMD []
