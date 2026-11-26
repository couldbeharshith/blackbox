FROM oven/bun:1.4.5-slim AS bun
FROM node:24.13.0-slim AS base
WORKDIR /app

FROM base AS build
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
RUN --mount=from=bun,source=/usr/local/bin/bun,target=/usr/local/bin/bun \
    --mount=type=secret,id=build_ca \
    --mount=type=cache,target=/root/.bun/install/cache \
    --mount=type=tmpfs,target=/app/node_modules \
    if [ -r /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca SSL_CERT_FILE=/run/secrets/build_ca; fi \
    && bun install --frozen-lockfile \
    && bun run build \
    && mv .next/standalone /runtime \
    && cp -a .next/static /runtime/.next/static \
    && cp -a public /runtime/public

FROM base
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node:node /runtime/ ./
USER node
EXPOSE 3000
CMD ["node", "server.js"]
