# ZoneScope as a website. Visitors log in with their own Upstox account.
# Set UPSTOX_API_KEY, UPSTOX_API_SECRET and UPSTOX_REDIRECT_URI as secrets on your host.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SITE_MODE=public \
    HOST=0.0.0.0 \
    PORT=8010

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
COPY .env.example ./

RUN useradd --create-home zonescope && mkdir -p .cache && chown zonescope .cache
USER zonescope

EXPOSE 8010
CMD ["python", "-m", "app"]
