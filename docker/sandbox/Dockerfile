# Code-run sandbox image: Python (with pytest) and Node in one image.
# Build once (network chahiye): docker build -t speaking-agent-sandbox:latest docker/sandbox
# Run ke waqt container ka network band hota hai, toh jo libraries chahiye wo yahin install hoti hain.
FROM node:22-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pytest \
    && rm -rf /var/lib/apt/lists/*

# node image ka built-in user 'node' uid 1000 hai, sandbox `--user 1000:1000` se isi ke naam se chalta hai
USER 1000:1000
WORKDIR /work