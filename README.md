# SaveLink

Paste a link from YouTube, TikTok, Instagram, X, Facebook or 1,000+ other sites, and SaveLink gives you the video or the audio. It's free and open source, with no ads, no analytics and no sign-up.

## What you can do

- Save a video as MP4, at the best quality or one you pick (up to 4K).
- Save only the audio as MP3.
- Save a playlist, or a post with several videos, as one zip file (first 25 items).
- Use it in English, Arabic, French, Spanish, Portuguese, Turkish, Indonesian or Urdu. The page picks a language from your country first, then from your device.

## Run it

You need [Docker](https://docs.docker.com/get-docker/).

```bash
docker run -d -p 8000:8000 --name savelink ghcr.io/mohamedsawahzc/savelink:latest
```

Open http://localhost:8000.

To run it from source, use Python 3.12+ with `ffmpeg` and `deno` on your PATH:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --reload --no-access-log
.venv/bin/pytest
```

## Deploy it free on Render

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/MohamedSawahZC/savelink)

Or, in the Render dashboard, choose **New → Blueprint** and pick this repo. `render.yaml` sets up a free web service in Frankfurt that redeploys on every push to `main`.

The free plan sleeps after 15 minutes with no visitors, and the next visit takes about a minute to wake it. It has 512 MB of RAM, so `render.yaml` allows 2 downloads at once.

## Host it for others

Put the container behind a reverse proxy with HTTPS (Caddy, Nginx or Cloudflare).

| Setting | What it does |
|---|---|
| `TRUST_PROXY=1` | Rate-limit by the address your proxy saw: `CF-Connecting-IP`, or the last `X-Forwarded-For` entry. Turn it on only behind a proxy you control. |
| `MAX_CONCURRENT_DOWNLOADS` | Downloads the server runs at once. Default `4`. |
| `CF-IPCountry` header | Sets the default language from the visitor's country. Cloudflare adds it for you. |

Limits: 10 downloads and 30 link checks per visitor a minute, one running download per visitor, 2 GB per download, 25 items per playlist. Live streams are refused.

The server sends nothing until the whole file is ready. Raise your proxy's read timeout to at least 10 minutes (`proxy_read_timeout 600s;` in Nginx). Cloudflare's free plan cuts requests at 100 seconds, so serve downloads on a hostname that skips the Cloudflare proxy.

SaveLink refuses links to private addresses and only uses yt-dlp's site-specific extractors, never its generic one. For a public server, also block the container's outbound traffic to private ranges with your firewall.

YouTube blocks many datacenter IPs. If downloads from your server fail, run SaveLink on a home connection or your own machine.

## How it works

```
app/
  main.py      API routes: /api/info, /api/download, /api/locale
  media.py     the only file that talks to yt-dlp
  guard.py     link checks and rate limiting
  static/      the page: index.html, css/, js/, locales/
tests/         pytest suite
```

[yt-dlp](https://github.com/yt-dlp/yt-dlp) detects the site from the link, so SaveLink has no code for any single site. When a site changes, update the `yt-dlp` pin in `requirements.txt`.

The server downloads each file into a temp folder, sends it to you and deletes the folder. It keeps no database, writes no access log in Docker and silences yt-dlp's output, so the links you paste are never logged. Thumbnails load straight from the source site.

## Add a language

1. Copy `app/static/locales/en.json` to `<code>.json` and translate the values.
2. Add the code to `LANGUAGES` in `app/static/js/i18n.js`, with `dir: "rtl"` for right-to-left scripts.
3. Map its countries in `COUNTRY_LANG` in the same file.

## Fair use

Only save content you own or have permission to download. Respect each site's terms.

## License

MIT. Powered by [Mohamed Sawah](https://github.com/MohamedSawahZC).
