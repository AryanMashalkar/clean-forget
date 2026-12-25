# Meko built from yugabyte/meko at the revision this project is tested with.
FROM node:22-bookworm AS build
COPY --from=golang:1.26-bookworm /usr/local/go /usr/local/go
ENV PATH=/usr/local/go/bin:$PATH
ARG MEKO_REF=073f3bb88f9d5321cc33baf302eb79e0045c0c16
RUN git init /meko-src && cd /meko-src \
 && git remote add origin https://github.com/yugabyte/meko.git \
 && git fetch --depth 1 origin "$MEKO_REF" && git checkout FETCH_HEAD
RUN cd /meko-src/src/meko && make build context_engine web_ui

FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=build /meko-src/src/meko /opt/meko
RUN useradd --uid 10001 --create-home meko10001 && mkdir -p /meko/.meko /shared/tmp && chown -R 10001 /meko /shared
ENV HOME=/meko MEKO_HOME=/meko/.meko MEKO_PORT=7777 MEKO_CALL_HOME=false
USER 10001
CMD ["/opt/meko/bin/meko", "serve"]
