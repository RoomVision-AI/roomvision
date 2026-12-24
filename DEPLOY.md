# Putting RoomVision online (free) and updating it later

One server on Render runs everything: the API and the web app, at one address with HTTPS
(so it installs on an iPhone). The database stays on Supabase, as now. Store images and
what users make (room photos, paint) live in a **private** Supabase Storage bucket, never in Git.

After the first setup, **every `git push` to `main` updates the live app by itself** (Render
rebuilds in about 5 minutes). Keep working on the laptop as usual.

Never paste keys or passwords in chat or in the code: only in `backend/.env` (laptop) and in
Render's settings.

## 0. Once: make the GitHub repository private
The repository holds store and dataset pictures. GitHub → RoomVision-AI/roomvision → Settings →
bottom of the page → Change visibility → Private. Render can still read it (step 3 asks for access).

## 1. Once: a private bucket in Supabase
1. Supabase → your project → **Storage** → New bucket → name `roomvision-private`, **Public bucket OFF**.
2. Supabase → Project Settings → **API Keys**: copy the **Project URL** and the **secret key**
   (`sb_secret_...`, or the legacy `service_role` key).
3. Add three lines to `backend/.env` on the laptop:
   ```
   SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
   SUPABASE_SERVICE_KEY=the-secret-key
   RV_BUCKET=roomvision-private
   ```

## 2. Send the laptop's pictures to the bucket
From `C:\roomvision\backend` (with `.venv` active):
```
python -m app.storage_sync upload
```
It sends the product cutouts and your existing rooms' photos, paint and renders.
Run it again whenever you import new products and make new cutouts.

## 3. Once: create the server on Render
1. https://render.com → sign up with GitHub (free, no card for the free plan).
2. Dashboard → **New** → **Blueprint** → allow access to `RoomVision-AI/roomvision` → choose it.
   Render reads `render.yaml` and asks for four values. Copy them from `backend/.env`:
   * `DATABASE_URL`: the Supabase **Session pooler** string, starting `postgresql+psycopg://`
     (Supabase → Connect → Session pooler; the direct one does not work from Render).
   * `ACCESS_CODES`: the invite codes, as in `.env`.
   * `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`: as in step 1.
3. **Apply**. The first build takes 5–10 minutes. Then open the address Render shows
   (like `https://roomvision.onrender.com`), log in with an invite code.
4. iPhone: open it in Safari → Share → **Add to Home Screen**.

## Updating later
* Change code on the laptop, test, then `git add`, `git commit`, `git push`: Render deploys it.
* New database migration: run `alembic upgrade head` on the laptop **before** pushing
  (both use the same database).
* New products: import + cutouts on the laptop, then `python -m app.storage_sync upload`.
  Render picks the new cutouts up at its next start (Manual Deploy → Restart, or the next push).
* Rooms made on the phone: to see their photos on the laptop, `python -m app.storage_sync download`.
* Something broke after a push: Render → the service → **Events** → pick the last good
  deploy → **Rollback**.

## Good to know (free plan)
* The server **sleeps after 15 minutes** without visitors; the next visit waits about a minute.
  Open the app a few minutes before presenting.
* **Snap a piece** matches by colour and shape online. AI matching needs more memory than the
  free plan's 512 MB is likely to allow; to try it, set `RV_CLIP` to `on` in Render →
  Environment (the server then downloads the model at start). If the server restarts with
  "out of memory", set it back to `off`.
* Invite codes stay on: the store pictures are for the demo only, not for the public.
* Deleting a room removes it from the app; its files stay in the bucket (clean-up is a later task).
