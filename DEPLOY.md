# Putting Timber online

Free, with no credit card: **Render** runs the app and **Neon** holds the database. You get a link like
`https://timber-xxxx.onrender.com` that works from any browser.

What free means here:
- The site **sleeps after 15 minutes** with no visitors. The next visit takes about a minute while it wakes up.
  Before a demo, open it a minute early.
- Uploaded PDFs are kept in the database (`FILE_STORAGE=db`), because Render's free disk is wiped on every restart.
- Render's free tier blocks Gmail's SMTP ports, so email goes through **Brevo** (free, 300 a day) instead.
  Email is optional: everything else works without it. Without it there are no email alerts, and the
  password-reset page says plainly that reset links aren't available (Google sign-in still works).

Everything below happens in your browser or in PowerShell in `C:\projects\clearbank` (the folder keeps its
old name; only the public name is Timber).

## 1. Put the code on GitHub (private)

Install Git once, then close and reopen PowerShell:

```powershell
winget install --id Git.Git -e
git config --global user.name "Shivam Kumar"
git config --global user.email "you@gmail.com"
```

On github.com, create a **New repository**: name `timber`, **Private**, no README. Then:

```powershell
cd C:\projects\clearbank
git init
git add .
git status
```

Check the list before going on. It must **not** contain `.env`, `.venv`, `node_modules` or any `.db` file; the
`.gitignore` keeps them out. `.env.example` is fine (it has no secrets). Then:

```powershell
git commit -m "Timber"
git branch -M main
git remote add origin https://github.com/YOUR-NAME/timber.git
git push -u origin main
```

A browser window asks you to sign in to GitHub the first time.

## 2. Create the database on Neon

1. Sign up at neon.com (Sign in with GitHub is quickest).
2. **Create project**: name `timber`, region **AWS Asia Pacific (Singapore)**.
3. On the dashboard, **Connect**. Turn **Connection pooling off**, and copy the connection string. It looks like
   `postgresql://neondb_owner:...@ep-....ap-southeast-1.aws.neon.tech/neondb?sslmode=require`. This is a password:
   don't paste it anywhere public.

## 3. Set up the live database from your computer

In a **new** PowerShell window, so the setting disappears when you close it:

```powershell
cd C:\projects\clearbank\backend
.venv\Scripts\Activate.ps1
$env:DATABASE_URL = "paste the Neon connection string here"
$env:SEED_ADMIN_PASSWORD = "a long password only you know"
$env:SEED_AUDITOR_PASSWORD = "another long password"
python -m app.seed
python -m app.fraud.simulate --customers 40
```

`seed` creates the tables and the two staff accounts (`admin@clearbank.test`, `auditor@clearbank.test`). Use real
passwords here, not the ones from development: this site is public. The simulate line adds labelled demo
customers for the Fraud page; skip it if you don't want them. **Close this window when done**, so you don't later
run something against the live database by accident.

## 4. Deploy on Render

1. Sign up at render.com with GitHub, and allow it to see the `timber` repository.
2. **New > Blueprint**, choose `timber`. Render reads `render.yaml` and asks for the values marked secret:
   - `DATABASE_URL`: the Neon connection string.
   - `FRONTEND_URL`: put `https://timber.onrender.com` for now; you'll correct it in step 5.
   - Leave the Google, Brevo, email and Anthropic ones empty for now.
3. **Apply**. The first build takes 5 to 10 minutes (it installs scikit-learn and SHAP). When the log says
   `Application startup complete`, open the link at the top of the page.
4. Copy your real link (for example `https://timber-ab12.onrender.com`). In **Environment**, set `FRONTEND_URL` to
   it and save. Render restarts by itself.

Sign in as `admin@clearbank.test` with the password from step 3. Then open **Auditor > Generate evidence pack**: if
the PDF comes back, the whole system is working.

## 5. Google sign-in (optional)

1. console.cloud.google.com > **APIs & Services > Credentials**, open your OAuth client.
2. Under **Authorised redirect URIs** add `https://YOUR-LINK.onrender.com/api/auth/google/callback`.
   Keep the localhost one too, so your computer still works.
3. In Render > Environment set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI` (the same URL as
   in step 2).
4. While the OAuth consent screen is in **Testing**, only the test users you listed can sign in with Google.
   To let anyone, use **Publish app** (basic sign-in needs no review).
5. Sign in with Google on the live site once, then make yourself admin, from a new PowerShell window as in step 3:
   ```powershell
   $env:DATABASE_URL = "the Neon connection string"
   python -m app.make_admin you@gmail.com
   ```

## 6. Email (optional)

1. Sign up at brevo.com (free plan).
2. **Senders, domains & IPs > Senders > Add a sender** with your Gmail address, and click the link Brevo emails you.
3. **SMTP & API > API keys > Generate a new API key**.
4. In Render > Environment set `BREVO_API_KEY`, `SMTP_FROM` (the verified Gmail address) and `ALERT_EMAILS`
   (where staff alerts go).
5. **Admin > Email alerts > Send a test email.** Look in Spam the first time: mail "from" a Gmail address sent by
   another service is often filtered at first. Marking it "Not spam" helps.

## Updating the live site

```powershell
cd C:\projects\clearbank
git add .
git commit -m "What you changed"
git push
```

Render rebuilds and restarts on every push, and database migrations run by themselves at startup.

## Plan B for a demo: Cloudflare Tunnel

Runs Timber on your laptop and gives it a temporary public `https://...trycloudflare.com` link. Everything works,
including Gmail, but only while your laptop is on, and the link changes each time.

```powershell
winget install --id Cloudflare.cloudflared -e
cd C:\projects\clearbank\frontend;  npm run build
cd ..\backend;  uvicorn app.main:app      # single-server mode: site and API on http://localhost:8000
# in a second window:
cloudflared tunnel --url http://localhost:8000
```

Share the link it prints. Google sign-in won't work on it (Google needs a fixed address), so use email and password.
