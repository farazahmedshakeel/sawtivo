# Put Sawtivo on GitHub, then on Cloudflare

The repository holds the whole product: the Windows app, the installer, Sawtivo Studio, the website and the Worker.

```
sawtivo/
  sawtivo.py            the Windows app
  installer.py          the setup program
  studio.py             the creator panel
  deploy.py             GitHub and Cloudflare calls
  website/              the public site and the browser admin page
  worker/               the Cloudflare Worker that serves the site
  .github/workflows/    the deploy that runs on every push
```

## 1. Make the repository

On GitHub, press **New repository**. Name it `sawtivo`. Keep it private or public, your choice. Do not add a README, because the folder already has one.

## 2. Push the files

The folder is already a git repository with one commit under your name. Open a terminal in `Sawtivo-Next` and add the address, then push. Replace the path if your repository name is different.

```bat
git remote add origin https://github.com/farazahmedshakeel/Farazahmed.git
git push -u origin main
```

Git asks for a user name and a password. The password is a personal access token, not your account password. Make one at Settings, Developer settings, Personal access tokens, Fine grained tokens. Give it this one repository and set **Contents** to Read and write.

The commit carries `Faraz Ahmed` and the GitHub no reply email only. No second author is added.

## The sign in

Sawtivo Studio asks for a user name and a password before it opens. The first pair is `Bigdaddy69` for both boxes. On the **Sign in & access** page you can set a new pair, and the old password is not asked for. Only a hash is kept, in `%APPDATA%\SawtivoStudio\signin.json`.

The website admin at `/admin` uses the same first pair. There you change it under **User name and password**.

## 3. Connect Cloudflare to the repository

The workflow in `.github/workflows/deploy.yml` sends the Worker and the site to Cloudflare on every push to `main`. It needs two repository secrets.

1. Open the repository on GitHub.
2. Go to **Settings**, then **Secrets and variables**, then **Actions**.
3. Press **New repository secret** and add `CLOUDFLARE_API_TOKEN` with your Cloudflare API token.
4. Press **New repository secret** again and add `CLOUDFLARE_ACCOUNT_ID` with your account id.

From then on, a push to `main` deploys by itself. The run shows under the **Actions** tab. You can also press **Run workflow** there to deploy without a new commit.

The token needs these rights:

- **Account**, **Workers Scripts**, **Edit**
- **Account**, **Workers KV Storage**, **Edit** when you add storage later
- **Zone**, **Cache Purge**, **Purge** when you have a domain on Cloudflare

## 4. The first deploy

Push once, then open the **Actions** tab and wait for the green mark. The Worker address is `https://sawtivo.<your-subdomain>.workers.dev`. The site is at that address and the editor is at `/admin`.

To deploy from this computer instead, without GitHub:

```bat
cd worker
npx wrangler deploy
```

## 5. Fill in the two panels

Open `https://your-address/admin` and paste:

- repository: `OWNER/sawtivo`
- branch: `main`
- folder: `website`
- site address: `https://your-address`
- GitHub token
- Cloudflare zone id and token, when you have a domain on Cloudflare

Press **Save changes to GitHub** after an edit. That commit is the deploy, and the workflow sends it to Cloudflare.

In Sawtivo Studio, open the **Website** page and press **Paste a code** after copying the connection on the admin page. Both panels then hold the same details.

## 6. The download button

The button points at `https://github.com/OWNER/sawtivo/releases/latest/download/SawtivoSetup.exe`.

1. Open **Releases**, then **Draft a new release**, tag `v1.0.0`.
2. Upload `release/SawtivoSetup-1.0.0.exe` and rename it to `SawtivoSetup.exe` in the upload box.
3. Publish the release.

The address then always serves the newest upload. The setup file is not in the repository, because it is a build result.

## Notes

- The admin page keeps the tokens in the browser on that computer. Use it on a computer you trust.
- The Worker needs no secrets. It only reads the files it serves.
- Studio builds the packages. It does not install anything.
