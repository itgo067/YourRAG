# Global build args (must precede the first FROM to be visible in every stage)
ARG NODE_IMAGE=node:18-alpine
ARG PYTHON_IMAGE=python:3.11-slim

# Build Stage
FROM ${NODE_IMAGE} AS frontend-builder
WORKDIR /app/web
COPY web/package*.json ./
RUN npm config set registry https://registry.npmmirror.com
RUN npm ci
COPY web/ .
RUN mkdir -p public
RUN npm run build

# Runtime Stage
FROM ${PYTHON_IMAGE}

WORKDIR /app

# Install system dependencies and Node.js
RUN sed -i 's|deb.debian.org|mirrors.aliyun.com|g; s|security.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y \
    curl \
    nodejs \
    npm \
    && rm -rf /var/lib/apt/lists/*

RUN npm config set registry https://registry.npmmirror.com

RUN pip config set global.index-url https://mirrors.aliyun.com/pypi/simple/ \
    && pip config set global.trusted-host mirrors.aliyun.com

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy Prisma schema and generate client
COPY prisma/ ./prisma/
RUN prisma generate

# Copy backend code
COPY *.py ./
COPY routes ./routes
COPY web/server.js ./web/server.js

# Copy frontend build
COPY --from=frontend-builder /app/web/.next/standalone ./web/standalone
COPY --from=frontend-builder /app/web/.next/static ./web/standalone/.next/static
COPY --from=frontend-builder /app/web/public ./web/standalone/public
# The custom server calls next(), which loads webpack hooks through dynamic
# requires that standalone tracing misses. Keep Next's vendored runtime helpers
# version-aligned with the build output.
COPY --from=frontend-builder /app/web/node_modules/next/dist/compiled ./web/standalone/node_modules/next/dist/compiled
# Custom server.js is copied after the Next build, so its proxy dependency is
# not part of Next standalone tracing.
COPY --from=frontend-builder /app/web/node_modules/http-proxy ./web/standalone/node_modules/http-proxy
COPY --from=frontend-builder /app/web/node_modules/eventemitter3 ./web/standalone/node_modules/eventemitter3
COPY --from=frontend-builder /app/web/node_modules/follow-redirects ./web/standalone/node_modules/follow-redirects
COPY --from=frontend-builder /app/web/node_modules/requires-port ./web/standalone/node_modules/requires-port

# Environment variables
ENV PYTHONPATH=/app
ENV PORT=8000
ENV NODE_ENV=production

# Start script
COPY start.sh .
RUN chmod +x start.sh

EXPOSE 8000 3000

CMD ["./start.sh"]
