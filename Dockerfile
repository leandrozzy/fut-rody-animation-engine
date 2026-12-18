# Backend Fut Rody Studio. Coloque um proxy HTTPS (Caddy/Nginx/Cloudflare Tunnel) à frente; o app de produção só aceita https.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ffmpeg curl ca-certificates xz-utils \
    libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libsm6 libgl1 libegl1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . /app
RUN tools/setup_blender.sh /opt/blender >/dev/null && ln -s /opt/blender/blender-4.2.9-linux-x64/blender /usr/local/bin/blender
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir piper-tts numpy
ENV BLENDER_BIN=/usr/local/bin/blender FUTRODY_DATA=/data FUTRODY_EXECUTOR=blender FUTRODY_PYTHON=/opt/venv/bin/python
VOLUME /data
EXPOSE 8080
CMD ["python3", "backend/server.py", "--host", "0.0.0.0", "--port", "8080"]
