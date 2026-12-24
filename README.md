# Piques

> **A job search and application tracker for Uruguay that gives you one practical tip with each listing.**

I built Piques to keep job listings, application drafts and networking contacts in one place. The initial search categories cover software development, data and automation, with editable categories and seniority rules for other roles. The interface uses Rioplatense Spanish and works on desktop and mobile browsers.

**Live demo:** [unospiques.netlify.app](https://unospiques.netlify.app/)

## How It's Made

**Tech used:** Python, Flask, Jinja, HTML, CSS, Vanilla JavaScript, Google OAuth, Google Drive API, JobSpy, Ashby, Lever, Greenhouse, Groq, openpyxl

Flask searches public Ashby, Lever and Greenhouse boards, FING calls, and JobSpy (Indeed and LinkedIn in Uruguay), normalizes and deduplicates listings, ranks them against the profile, and saves results automatically. A server-side language model can review leading and adjacent roles, explain the fit and suggest a next step. User-defined categories guide this analysis without requiring an exact category match. Google sign-in connects each user to their own JSON workspace in Drive. The demo uses fictional listings.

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
3. Open **Mi perfil** after signing in. Upload a PDF or TXT and save your profile to search automatically. You can choose multiple roles, places, modalities, and experience levels, order your place and experience preferences, set a custom range of publication dates, and add optional fields of interest. Run a fresh search from **Ofertas → Actualizar ofertas**. Piques reads the document locally and selects matching roles and skills from the catalog. On first save, it creates `Piques.json` in Drive. Existing Rumbo workspaces and Excel backups can still be opened.
4. To enable direct mail, enable the Gmail API and set `PIQUES_GMAIL_SEND=1`. Sign in again and approve the send permission. With Gmail disabled, the composer can export an email draft with its PDF attachment.

## Deploy the Flask app on Render

[Deploy Piques on Render](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2Fandresgonzalezarbildi%2FPiques)

The Blueprint creates a single **Free** Docker web service from `main`. It generates `SECRET_KEY`, sets the health check and disables demo sign-in on that service.

1. In Google Cloud, enable the Google Drive API and create a Web OAuth client. If the consent screen is in testing mode, add the Google account you plan to use as a test user.
2. Open the Render link, connect your GitHub account, and supply `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in Render's environment settings.
3. Copy the HTTPS URL assigned by Render. In the Google OAuth client, add that exact URL followed by `/oauth/callback` under **Authorized redirect URIs**. The app uses Render's public URL automatically. Set `PUBLIC_URL` explicitly when using a different public origin.
4. Open the Render URL and sign in with Google. The app can search the configured company boards and JobSpy and save results in Drive immediately. **Abrir Google** is available for a wider search on selected official sites.

### Enable AI evaluation

Create a server key at [Groq Console](https://console.groq.com/keys) and set `GROQ_API_KEY` once in the Render service's **Environment** settings. The default model is `openai/gpt-oss-20b`, configurable through `GROQ_MODEL`. Users sign in with Google and never need an LLM key. The server's Groq project supplies the quota. Without that key or if the provider fails, the app still finds and saves jobs with the local ranking.

The model receives job descriptions and categorized professional preferences for the evaluation. The CV file and full text stay outside model requests. Imports and application records use the Google Drive account connected by the user.

Piques remembers a Google session in the same browser for up to 30 days while Google's authorization is valid. It encrypts the refresh token before placing it in the HttpOnly session cookie, so Render's ephemeral filesystem can be recreated without asking the user to sign in again. Keep `SECRET_KEY` stable across deploys. For a manually created Render service, set a long random `SECRET_KEY` in its environment. The Blueprint already generates one. Your workspace stays in Google Drive.

Google OAuth projects configured as External and Testing issue refresh tokens that expire after seven days when Drive access is requested. If Google expires or revokes authorization, sign in again to reconnect.

### Use the Netlify address

The site's `netlify.toml` builds a sample-data preview from `main`. Once the Flask service is working, set `PIQUES_APP_URL` in Netlify's **build** environment to the Render HTTPS origin and redeploy. Netlify will redirect `unospiques.netlify.app` to the full app.

**Current status** — The responsive demo and workbook round-trips were exercised locally. The Google integrations were tested with simulated API responses and require your own configuration for live use.

[Google OAuth setup](https://developers.google.com/identity/protocols/oauth2/web-server) · [Groq rate limits](https://console.groq.com/docs/rate-limits) · [Gmail sending guide](https://developers.google.com/workspace/gmail/api/guides/sending)

## Uruguay discovery engine

- [JobSpy](https://github.com/speedyapply/JobSpy) (MIT, pinned at 1.5.0) searches LinkedIn and Indeed Uruguay. It uses up to eight prioritized queries (up to 18 results each); Indeed is limited to four. The list includes role aliases, relevant adjacent roles, local and remote regional searches where selected. A provider that reports an error is not queried again in the same run. The portal worker runs in a separate process with a 100-second total budget and preserves completed queries on timeout. LinkedIn descriptions are not fetched in bulk; existing descriptions and official ATS content are retained. There is no API key, login, proxy rotation or automated application. Set `PIQUES_JOBSPY_ENABLED=0` to disable portal discovery.
- For Render Free, searches are single-flight, ATS requests use at most three concurrent threads, and the web server does not import JobSpy, pandas or NumPy during startup. PDF and Excel libraries load only when needed. Search logs include RSS and child peak memory (and container usage when exposed); new run histories keep compact references instead of copies of vacancy descriptions. Existing historical snapshots and Drive data are not removed. A partial query status or unavailable source means coverage is incomplete; it does not establish that there are no vacancies.
- Public Ashby, Lever and Greenhouse feeds are scanned independently; FING calls are read from their official public listing with closing dates. FING calls without a documented publication date are excluded when a publication-date range is specified. Greenhouse publication dates use `first_published`, not `updated_at`.
- Results use original listing URLs and known official individual-job URLs when supplied by the portal. Portal-only discoveries stay **Sin verificar**; the app does not claim the underlying vacancy is still open. No automatic visits to arbitrary external apply links. Explicit geographic conflicts are discarded; unknown eligibility remains visible.
- The local shortlist keeps every related listing and all results returned by portal queries, plus up to four extra adjacent listings for the model to reconsider. Offers with uncertain fit remain visible but marked for review. The interface shows 24 cards initially, with an option to load more or open the complete, compact list. If configured, Groq reviews up to 16 candidates with structured profile preferences (not the CV or Google credentials). The remaining related listings are kept even if model quota is exhausted.
- The search history includes counts/status per source and the actual terms sent. Recent coverage is bounded by provider limits and the six-query budget; a search is not exhaustive. The Google Drive workspace schema and OAuth/session flow remain unchanged.

References: [Career Ops](https://github.com/career-ops-hq/career-ops) and [Job Assistant AI](https://github.com/AndyV01/job-assistant-ai) inspired the split between deterministic discovery and profile-based analysis. No code from those two projects is copied.

