# The first deployment

Only the builder does this, in their own terminal. Never paste a secret into a chat, an issue or a command line. Do the steps in order, and stop if a result is not what this page says.

Menu names in Neon, Render and Cloudflare may differ slightly from the ones here.

## Before you start

- The branch is merged into `main`, and every check on that commit is green. The `container` job is the first real test of the image.
- You have accounts at Neon, Render and Cloudflare, with two-step sign-in turned on.
- `make setup && make check` passes on your computer.

Choose where the secrets go. This must be outside the repository:

```bash
mkdir -p -m 700 ~/.config/niyam
export NIYAM_SECRETS_FILE="$HOME/.config/niyam/production"
```

Set `NIYAM_SECRETS_FILE` again in each new terminal.

## 1. Create the database

In Neon, create a project with **Postgres 18** in **AWS Singapore**. Open the connection details, turn **connection pooling off**, and copy the owner's connection string. The host name must not contain `-pooler`.

**Expect:** a string that starts with `postgresql://`. It goes into step 2 only: never into Render, a file or a command.

## 2. Prepare the database

```bash
make production-database
```

Paste the string when it asks. Nothing appears while you type.

**Expect:** five steps, each with a result. The fourth says `refused, as it must be`. The last says `done, with mode 600`. Afterwards, clear your clipboard.

**If it fails:** it says what has changed and how to start again. Running it again is safe before the site is live. On a live site, see "Change the database password" below.

## 3. Start the API on Render

1. In Render, choose **New > Blueprint** and connect this repository only. Render reads `render.yaml`.
2. Render asks for `DATABASE_URL`, `EDGE_SIGNING_KEY`, `WORKERS_AI_ACCOUNT_ID` and `WORKERS_AI_TOKEN`. The last two come from step 1 of "Add the Ask page to a live site" below. For the others, open the secrets file in a **graphical text editor** and copy each whole value, without its name and the `=`. Don't copy from `nano`: it hides the end of a long line, so the copy is cut off.
3. Check the end of `DATABASE_URL`. This shows only its length and what follows the last slash, never the password:

   ```bash
   awk '/^DATABASE_URL=/ { value = substr($0, 14); parts = split(value, part, "/")
     print length(value) " characters"
     print (parts == 4 ? "the end: /" part[4] : "there is no database name: the file is wrong") }' "$NIYAM_SECRETS_FILE"
   ```

   In Render, show the value and go to its end. **Expect:** exactly the same end, down to the last letter.
4. Apply, and wait for the build.

**Expect:** the service `niyam-rules-api` is live, on the free plan in Singapore. Note its address, such as `https://niyam-rules-api.onrender.com`. Render may add letters to the name.

**If it doesn't start:**

- **The service stops at once.** The log names a bad setting, but never shows its value.
- **The API is live, but signed requests return 503.** The API is awake and can't use its database. `make smoke` says so, and the site shows "unavailable", not "waking up". This happened on the first deployment, because `DATABASE_URL` had been cut off when it was copied. Compare its end again, as in step 3. Copy it again if it differs, save, and deploy.

## 4. Deploy the site to Cloudflare

First open **Workers & Pages** in Cloudflare's dashboard and choose your `workers.dev` subdomain, if you have none. Then:

```bash
make cloudflare-login
```

Open the link that it prints, in a browser on the same computer. **Expect:** a page that asks for access to your account and Workers only, then `Successfully logged in`.

```bash
make deploy-edge API_ORIGIN=https://niyam-rules-api.onrender.com DRY_RUN=1
make deploy-edge API_ORIGIN=https://niyam-rules-api.onrender.com
```

**Expect:** the first ends with `--dry-run: exiting now`. The second prints the site's address, such as `https://niyam.<your-subdomain>.workers.dev`. If your login has several accounts, set `CLOUDFLARE_ACCOUNT_ID` first.

## 5. Check the live site

```bash
make smoke SITE=https://niyam.<your-subdomain>.workers.dev API=https://niyam-rules-api.onrender.com
```

**Expect:** `Every check passed.` The API may need up to two minutes to wake.

Then leave the site alone for 20 minutes, so that the API falls asleep, and open the page. **Expect:** "waking up", then "working", within 90 seconds.

## 6. Tidy up

```bash
make cloudflare-logout
```

Keep the secrets file: `make deploy-edge` and `make smoke` need it. Don't put it in a synced folder.

## Add the Ask page to a live site

Do this once, in this order. The site is down between steps 3 and 6. Questions stay off at the end: they need a release in the production database, and no command puts one there yet.

1. **A token for Workers AI.** In Cloudflare, open **My Profile > API Tokens** and create a custom token with one permission: **Account > Workers AI > Read**. Under **Account Resources**, include only your account. Run `make try-workers-ai` with it. If Cloudflare refuses the calls, add **Workers AI > Edit** and nothing else. Your account ID is on the overview page of **Workers & Pages**.
2. **A Turnstile widget.** In Cloudflare, open **Turnstile** and add a widget in the mode **Managed**. Its only hostname is the site's, such as `niyam.<your-subdomain>.workers.dev`, without `https://`. Leave pre-clearance off. Note the site key and the secret key.
3. **The database.** Check out the commit that you will merge. Point `NIYAM_SECRETS_FILE` at a new file, and run `make production-database`. It adds the new tables, and makes a new password and a new signing key.
4. **Render.** Under **Environment**, set `DATABASE_URL` and `EDGE_SIGNING_KEY` from the new file, and add `WORKERS_AI_ACCOUNT_ID` and `WORKERS_AI_TOKEN`. Save. The old API ignores the last two. The new one refuses to start without them, and Render then keeps the old one.
5. **Merge into `main`.** Render deploys after every check has passed. Wait until it is live.
6. **The Worker.** Add two lines to the new secrets file, in a graphical text editor:

   ```text
   TURNSTILE_SITE_KEY=0x...
   TURNSTILE_SECRET_KEY=0x...
   ```

   Then run `make deploy-edge API_ORIGIN=https://...`.

**Expect:** `make smoke` says `Every check passed.` The page says that questions can't be asked right now, and "How it works and its limits" opens.

**When questions are on,** check these by hand, because no test can: the check against bots appears, the browser's console shows no blocked address, and one question gets an answer.

## Turn off the models or the rule text

```bash
make switch MODEL_CALLS=off
make switch RULE_TEXT=off
```

It asks for the owner's connection string from Neon, with connection pooling off. The change works at once. Use `RULE_TEXT=off` if RBI objects (LAW-05). `make switch` alone shows both.

## Roll back

**The API.** In Render, open the service's **Deploys** page and choose **Rollback** on the last good one. This also turns automatic deployments off. Turn them on again after you have fixed `main`. A rollback doesn't undo a migration.

**The Worker and the page.** Deploy the last good commit again:

```bash
git switch --detach <good-commit>
make setup
make deploy-edge API_ORIGIN=https://...
git switch main && make setup
```

This keeps the current signing key. Cloudflare's own rollback, under **Deployments**, is faster, but it can bring back the key of that older version. Don't use it after you have changed the key.

Run `make smoke` after either one.

## Change the signing key with no downtime

The API accepts two keys at once, so it learns the new key first.

1. Make a new key in a new file. The key appears nowhere on the screen:

   ```bash
   export NIYAM_SECRETS_FILE="$HOME/.config/niyam/production-2"
   (umask 077; set -C; printf 'EDGE_SIGNING_KEY=%s\n' "$(openssl rand -hex 32)" > "$NIYAM_SECRETS_FILE")
   ```

2. In Render, under **Environment**, add `EDGE_SIGNING_KEY_PREVIOUS` with the **old** key, and change `EDGE_SIGNING_KEY` to the **new** one. Save both together and deploy. Wait until it is live. The site still works, with the old key.
3. Run `make deploy-edge API_ORIGIN=https://...`. The Worker now signs with the new key.
4. Run `make smoke`. Wait five minutes, so that no older request is on its way.
5. In Render, delete `EDGE_SIGNING_KEY_PREVIOUS`, and deploy. Run `make smoke` again.
6. Delete the old line from the old file. Keep `DATABASE_URL`.

If the old key has leaked, don't wait: change `EDGE_SIGNING_KEY` in Render, without a previous key, and deploy the Worker at once. The API route is down in between.

## Change the database password

`make production-database` sets a new password at once, so the API can't reach the database until Render has the new value. Point `NIYAM_SECRETS_FILE` at a new file and run it. Put both new values in Render and deploy, then run `make deploy-edge` and `make smoke`.

## Turn the site off

1. **The site:** in Cloudflare, open the Worker `niyam`, then **Settings > Domains & Routes**, and disable the `workers.dev` address. The next `make deploy-edge` turns it on again.
2. **The API:** in Render, open the service's **Settings** and suspend it. The Worker can't do this for you: the API has its own public address, although it refuses unsigned requests.
3. **The database:** it can stay. To close it to the API as well, run this in Neon's SQL editor: `ALTER ROLE niyam_api NOLOGIN;`

**Expect:** the site's address no longer shows the page, and the API's address no longer answers with 401.
