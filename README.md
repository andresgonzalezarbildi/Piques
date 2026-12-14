# Piques

> **A job search and application tracker for Uruguay that gives you one practical tip with each listing.**

I built Piques to keep job listings, application drafts and networking contacts in one place. The initial search categories cover software development, data and automation, with editable categories and seniority rules for other roles. The interface uses Rioplatense Spanish and works on desktop and mobile browsers.

**Live demo:** [unospiques.netlify.app](https://unospiques.netlify.app/)

## How It's Made

**Tech used:** Python, Flask, Jinja, HTML, CSS, Vanilla JavaScript, Google OAuth, Google Drive API, Gemini, openpyxl

Users can open a regular Google search without an API key. Gemini can also discover listings with source links using the signed-in user's own API key. Flask renders the dashboard and handles profile imports, saved searches, application drafts and Excel import and export. Google sign-in connects the account to its own JSON workspace in Drive. The demo uses fictional listings and runs without API credentials.

The listings show the source, workplace arrangement, location and any published closing date. Each card includes an actionable tip based on the listing and available profile information. The interface uses custom CSS, a midnight blue and porcelain palette with vermilion actions, and locally hosted Plus Jakarta Sans and Inter fonts.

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
3. Open **Nueva búsqueda** after signing in. Use **Buscar en Google** or enter your personal key from [Google AI Studio](https://aistudio.google.com/apikey) to use Gemini. On first save, the app creates `Piques.json` in Drive. Existing Rumbo workspaces and Excel backups can still be opened.
4. To enable direct mail, enable the Gmail API and set `PIQUES_GMAIL_SEND=1`. Sign in again and approve the send permission. With Gmail disabled, the composer can export an email draft with its PDF attachment.

## Deploy the Flask app on Render

[Deploy Piques on Render](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2Fandresgonzalezarbildi%2FPiques)

The Blueprint creates a single **Free** Docker web service from `main`. It generates `SECRET_KEY`, sets the health check and disables demo sign-in on that service.

1. In Google Cloud, enable the Google Drive API and create a Web OAuth client. If the consent screen is in testing mode, add the Google account you plan to use as a test user.
2. Open the Render link, connect your GitHub account, and supply `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in Render's environment settings.
3. Copy the HTTPS URL assigned by Render. In the Google OAuth client, add that exact URL followed by `/oauth/callback` under **Authorized redirect URIs**. The app uses Render's public URL automatically. Set `PUBLIC_URL` explicitly when using a different public origin.
4. Open the Render URL and sign in with Google. Drive stores the workspace. **Buscar en Google** opens ordinary results in another tab, and users can paste listing links back into Piques. Automated search and AI drafts use each user's personal Gemini key, entered in **Nueva búsqueda**. Google Search grounding through the selected model requires a billing-enabled Gemini project.

Piques keeps the Gemini key in server memory for that login, for up to 12 hours. Signing out, removing the key, or restarting the server clears access to it. Drive, Excel exports, browser cookies, and search history never store it. A previously configured shared `GEMINI_API_KEY` is ignored by the app.

Render's Free service can sleep and uses an ephemeral filesystem. After a restart or redeploy, you may need to sign in again. Your synced workspace stays in Google Drive. For a host with persistent disk, mount a private writable path for the instance directory and set `PIQUES_INSTANCE_PATH` to that absolute path.

### Use the Netlify address

The site's `netlify.toml` builds a sample-data preview from `main`. Once the Flask service is working, set `PIQUES_APP_URL` in Netlify's **build** environment to the Render HTTPS origin and redeploy. Netlify will redirect `unospiques.netlify.app` to the full app.

**Current status** — The responsive demo and workbook round-trips were exercised locally. The Google integrations were tested with simulated API responses and require your own configuration for live use.

[Google OAuth setup](https://developers.google.com/identity/protocols/oauth2/web-server) · [Gemini Search grounding](https://ai.google.dev/gemini-api/docs/google-search) · [Gmail sending guide](https://developers.google.com/workspace/gmail/api/guides/sending)
