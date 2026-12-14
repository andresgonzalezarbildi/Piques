# Piques

> **A job search and application tracker for Uruguay that gives you one practical tip with each listing.**

I built Piques to keep job listings, application drafts and networking contacts in one place. The initial search categories cover software development, data and automation, with editable categories and seniority rules for other roles. The interface uses Rioplatense Spanish and works on desktop and mobile browsers.

**Live demo:** [unospiques.netlify.app](https://unospiques.netlify.app/)

## How It's Made

**Tech used:** Python, Flask, Jinja, HTML, CSS, Vanilla JavaScript, Google OAuth, Google Drive API, Gemini, openpyxl

Gemini uses Google Search to discover listings with source links. Flask renders the dashboard and handles profile imports, saved searches, application drafts and Excel import and export. Google sign-in connects the account to its own JSON workspace in Drive. The demo uses fictional listings and runs without API credentials.

The listings show the source, workplace arrangement, location and any published closing date. Each card includes an actionable tip based on the listing and available profile information. The interface uses custom CSS, an Atlantic blue and warm stone palette, and locally hosted Plus Jakarta Sans and Inter fonts.

## Engineering Approach

Source links remain attached to listings throughout the workflow. Pay can be shown as published, estimated with a source, a wage-floor reference or unavailable. The dashboard calculates a weighted profile match from textual evidence, and the listing detail keeps individual requirements visible for review.

Listings are deduplicated by normalized URL. The app keeps the search prompts and filters with each run, and restores offers, drafts, profiles and tracking records from XLSX. It also imports the original Networking and HITLIST workbook format.

For email applications, the listing can provide the recipient and exact subject. The composer starts from the saved draft and lets the user attach the PDF they want to send. It can download an `.eml` file or send through Gmail when enabled and expressly confirmed in the composer.

## Lessons Learned

The hardest part of a shortlist is knowing which details deserve attention. A question about onsite days or a suggestion about what to highlight in a CV gives a candidate a concrete next step. Keeping source evidence alongside the tip makes both easier to review.

## Running Locally

Requires Python 3.11 or newer. On Windows, run these commands in PowerShell from the project folder.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `python3 -m venv .venv` and `.venv/bin/python` for the last two commands. Open <http://localhost:5000> and choose **Entrar a la demo**.

### Connect Google services

1. Copy `.env.example` to `.env` and enable the Google Drive API in your Google Cloud project.
2. Create a Web OAuth client. Add `http://localhost:5000/oauth/callback` as an authorized redirect URI and set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Add your account as a test user if the OAuth app is in testing mode.
3. Set `GEMINI_API_KEY`. The configured model must support Google Search grounding and structured output. On first save, the app creates `Piques.json` in Drive. Existing Rumbo workspaces and Excel backups can still be opened.
4. To enable direct mail, enable the Gmail API and set `PIQUES_GMAIL_SEND=1`. Sign in again and approve the send permission. With Gmail disabled, the composer can export an email draft with its PDF attachment.

## Deploy from GitHub

Connect this repository to the existing Netlify site with **main** as the production branch. The root `netlify.toml` renders and publishes a static demo to `dist/` on each push. It includes sample offers, filters and listing details. Netlify builds the demo with Python and serves the resulting files.

To host the full app, deploy the repository as a Docker web service using the included `Dockerfile`. It runs Waitress on `PORT` (default `8000`). Configure `PUBLIC_URL` with the actual HTTPS address of the Flask service and register its `/oauth/callback` URL in Google Cloud. Set a stable random `SECRET_KEY` and keep the instance directory on a private writable persistent volume. Set `PIQUES_INSTANCE_PATH` if the volume is mounted outside `/app/instance`. Configure Google credentials and the Gemini API key on that service.

To use the Netlify address as the entry point for the full app, set `PIQUES_APP_URL` in Netlify's build environment to the HTTPS origin of the Flask service and rebuild. Netlify will redirect requests there. The app uses a single Flask server instance.

**Current status** — The responsive demo and workbook round-trips were exercised locally. The Google integrations were tested with simulated API responses and require your own configuration for live use.

[Google OAuth setup](https://developers.google.com/identity/protocols/oauth2/web-server) · [Gemini Search grounding](https://ai.google.dev/gemini-api/docs/google-search) · [Gmail sending guide](https://developers.google.com/workspace/gmail/api/guides/sending)
