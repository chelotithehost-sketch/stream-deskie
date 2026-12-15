FROM filebrowser/filebrowser:v2 AS fb

FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      nginx supervisor openssl gettext-base procps ca-certificates \
      xvfb x11vnc openbox tint2 xterm \
      novnc websockify \
      chromium fonts-dejavu fonts-freefont-ttf fonts-noto-color-emoji \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -m -u 1000 -s /bin/sh desk

# Streamlit only (lite-mode packages are not needed here)
RUN pip install --no-cache-dir "streamlit>=1.37"

COPY --from=fb /bin/filebrowser /usr/local/bin/filebrowser
COPY nginx.conf.template /etc/nginx/nginx.conf.template
COPY supervisord.conf /etc/supervisord.conf
COPY openbox/ /etc/xdg/openbox/
COPY browser /usr/local/bin/browser
COPY streamlit_app.py /app/streamlit_app.py
COPY .streamlit /app/.streamlit
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh /usr/local/bin/browser /etc/xdg/openbox/autostart

WORKDIR /app
ENV DISPLAY=:1 \
    HOME=/home/desk \
    PORT=8080 \
    FULL_DESKTOP=1

EXPOSE 8080
CMD ["/entrypoint.sh"]
