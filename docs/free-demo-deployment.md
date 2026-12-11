# Free demo deployment (no credit card)

A read-only demo of the platform with the Dresden and Dhaka data you already analysed.

| Part | Where | Free tier |
|---|---|---|
| Web app | Vercel | yes |
| API | Render (free web service, Docker) | yes, 512 MB RAM |
| Database (PostGIS) | Neon | yes, 0.5 GB (the demo uses about 80 MB) |

Limits of the demo: no new analyses or downloads of satellite data (the API has no worker). Logins, sign-up, PDF reports and
the data downloads for the existing analyses work. The API sleeps after 15 minutes without visits and Neon after 5 minutes of
inactivity, so the first request after a pause takes up to a minute.

Because the API is reached through Vercel (`frontend/vercel.json` forwards `/api`), no CORS setup is needed.

## 1. Database (Neon)

1. Sign up at neon.tech (GitHub or Google login), create a project, region **Frankfurt**.
2. Copy the connection string (`postgresql://…?sslmode=require`).
3. Copy your local data into it:

   ```bash
   deploy/demo/load_db.sh "postgresql://USER:PASSWORD@HOST/neondb?sslmode=require"
   ```

   Your local accounts (including your admin) are copied, so you can log in with the same password.

## 2. API (Render)

1. Sign up at render.com with GitHub. The code must be on GitHub (this repository: Mahbubenvit/geoheat-intelligenc).
2. Run `deploy/demo/collect_data.sh` once and commit `deploy/demo/data` (about 19 MB: AI reports, history, analysis runs for the downloads).
3. In Render: **New → Blueprint**, choose the repository. Render reads `render.yaml` and creates the service **geoheat-api** on the **Free** plan.
4. When asked, set `GEOHEAT_DATABASE_URL` to your Neon connection string. `GEOHEAT_SECRET_KEY` is generated automatically.
5. Wait for the build (about 5–10 minutes). `https://geoheat-api.onrender.com/api/health` must show `"status":"ok"`
   (the address is shown at the top of the service page).

The free service sleeps after 15 minutes without visits; the first request afterwards takes about 30–60 seconds.

## 3. Web app (Vercel)

1. In `frontend/vercel.json` replace `YOUR-SERVICE.onrender.com` with your Render address (`geoheat-api.onrender.com`).
2. Deploy:

   ```bash
   cd frontend
   npx vercel login
   npx vercel --prod
   ```
   Accept the defaults (Vite is detected). The command prints the public address.

## Updating later

- New code: push to GitHub (Render redeploys automatically); run `npx vercel --prod` for the frontend.
- New data (e.g. after more satellite passes): run `load_db.sh` again into an empty database, then `collect_data.sh`, commit and push.
