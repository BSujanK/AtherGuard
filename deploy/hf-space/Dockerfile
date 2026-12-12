# The AetherGuard dashboard as a private Hugging Face Space: the API (aetherguard.serve.api) serving the built dashboard,
# reading the live runs that the live-daily workflow pushes to the private state dataset.
FROM node:22-slim AS web
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
ARG AETHERGUARD_REF=main
RUN git clone --depth 1 --branch ${AETHERGUARD_REF} https://github.com/BSujanK/AtherGuard.git /src
WORKDIR /src/dashboard
RUN npm ci && npm run build && rm -rf node_modules

FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
COPY --from=web --chown=user /src /app
WORKDIR /app
RUN pip install --no-cache-dir -e ".[serve,cloud]"
COPY --chown=user sync.py start.sh /app/space/
COPY --chown=user static /app/space/static
USER user
ENV HOME=/home/user PYTHONUNBUFFERED=1 HF_HUB_DISABLE_PROGRESS_BARS=1
EXPOSE 7860
CMD ["bash", "/app/space/start.sh"]
