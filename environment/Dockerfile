FROM python:3.13-slim-bookworm

WORKDIR /app

# Required by the agent runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tmux \
        asciinema \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir pytest==8.3.3 pytest-json-ctrf==0.5.3

COPY miniinit.py /app/miniinit.py
COPY services/ /app/services/
COPY units/ /app/units/

RUN chmod +x /app/services/*.sh

ENV MINIINIT_RUNTIME_DIR=/run/miniinit
