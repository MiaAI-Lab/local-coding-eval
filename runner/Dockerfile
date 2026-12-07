FROM node:22-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip python3-pytest python3-venv git curl && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/node_deps
RUN npm init -y && npm install jsdom
ENV NODE_PATH=/opt/node_deps/node_modules
WORKDIR /work
