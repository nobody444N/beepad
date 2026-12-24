ARG BUILD_IMAGE=debian:bookworm
ARG RUN_IMAGE=debian:bookworm-slim
FROM ${BUILD_IMAGE} AS build
ARG CMAKE_FLAGS=""
ARG BUILD_PACKAGES=""      # Intel/AMD GPU: "libvulkan-dev glslc"
ARG WHISPER_REF=v1.7.5
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake git ca-certificates ${BUILD_PACKAGES} \
    && rm -rf /var/lib/apt/lists/*
COPY --from=certs . /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates
RUN git clone --depth 1 --branch ${WHISPER_REF} https://github.com/ggml-org/whisper.cpp /src
WORKDIR /src
RUN cmake -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF ${CMAKE_FLAGS} \
    && cmake --build build -j"$(nproc)" --target whisper-server

FROM ${RUN_IMAGE}
# CPU by default (light image). Intel/AMD GPU: RUN_PACKAGES="curl ca-certificates libgomp1 libvulkan1 mesa-vulkan-drivers"
ARG RUN_PACKAGES="curl ca-certificates libgomp1"
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends ${RUN_PACKAGES} \
    && rm -rf /var/lib/apt/lists/*
COPY --from=certs . /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates
COPY --from=build /src/build/bin/whisper-server /usr/local/bin/whisper-server
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
EXPOSE 9000
ENTRYPOINT ["/entrypoint.sh"]
