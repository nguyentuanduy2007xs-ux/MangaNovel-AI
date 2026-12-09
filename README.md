# MangaNovel AI V2 — deployable starter

## Features
- Mobile-first Vietnamese interface for Android.
- Import TXT and paste text.
- URL import for publicly accessible HTML pages (including only chapters the server can access normally).
- Batch translation, per-chapter progress, glossary, browser/Android text-to-speech, TXT export.
- Backend serves the website and API from one HTTPS origin.
- Shared access token protects import and translation endpoints; AI provider key remains server-side.

## Deploy on Render
1. Create a private GitHub repository and upload the contents of this folder (do not upload `.env` or any API key).
2. In Render, create a new Blueprint and select that repository. Render reads `render.yaml` and builds the Docker image.
3. In the Render service Environment settings, set `AI_API_KEY` to your provider's secret key. Keep `APP_ACCESS_TOKEN` as the generated random value or replace it with a long unique password. Set `AI_BASE_URL` and `AI_MODEL` to match your provider.
4. Deploy. Open the HTTPS URL Render assigns to the service on your Android phone.
5. In Cài đặt AI, enter the access password (`APP_ACCESS_TOKEN`) and save. The server address is detected automatically when opened from the deployed website.

Blueprint is configured for Render Free where available. Free instances may sleep after inactivity and take time to wake; confirm current limits and pricing in Render before deployment. Do not commit API keys or access passwords to GitHub.

## Local run
- Python 3.10+
- `python -m venv .venv`
- Windows: `.venv\\Scripts\\activate`; macOS/Linux: `source .venv/bin/activate`
- `pip install -r requirements.txt`
- Copy `.env.example` to `.env`, then set `AI_API_KEY` and a long random `APP_ACCESS_TOKEN`.
- `uvicorn server:app --host 0.0.0.0 --port 8000`
- Open `http://127.0.0.1:8000`.

## API
- `GET /api/health`
- `POST /api/import-url` (Bearer access token)
- `POST /api/translate` (Bearer access token)

## Important limitations
- URL importer reads ordinary HTML only. It does not log in, bypass CAPTCHA, paywalls, encryption, anti-bot systems, or other access controls. Fanqie may render content with JavaScript or restrict automated access, so URL import is not guaranteed. Use TXT or text you are authorized to process when import fails.
- Translation incurs charges from the AI provider. Monitor usage and set provider-side spending limits.
- This is a personal-use starter, not a hardened multi-user SaaS. Keep the access token private, use a private GitHub repository, and do not share the website URL/password with others. Before wider public use, add per-user accounts, request quotas, robust DNS/IP-based SSRF protection, and persistent database storage.
- Book content and progress are stored in the browser's local storage, so clearing browser data can remove them. There is no cloud sync yet.
- Android speech playback uses voices available on the phone/browser. Voice quality and availability vary by device.
