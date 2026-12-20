FROM ghcr.io/astral-sh/uv:python3.14-trixie-slim

# curl for healthcheck, ffmpeg for Python package openai-whisper
RUN apt-get update && \
    apt-get install -y curl ffmpeg && \
    apt-get clean -y && \
    rm -rf /var/lib/apt/lists/*

COPY . /app
ENV UV_NO_DEV=1

WORKDIR /app
RUN uv sync --locked

CMD ["uv", "run", "main.py", "--serve", "--use-uvicorn"]

HEALTHCHECK CMD curl localhost:5000/health
