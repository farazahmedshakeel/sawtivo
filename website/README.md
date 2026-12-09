# The Sawtivo website

Static files. No build step, no framework, no server of its own. Cloudflare Pages serves them straight from the repository.

| File | Purpose |
| --- | --- |
| `index.html` | Home page and download |
| `styles.css` | The whole look, using the app palette |
| `app.js` | Fills the page from `content.json` |
| `content.json` | Every editable word on the page |
| `admin.html` | Browser editor for `content.json` |
| `admin.js` | GitHub and Cloudflare calls for the editor |
| `_headers` | Security and cache headers for Cloudflare |
| `404.html` | The page for a wrong address |
| `assets/` | The mark and the icon, copied from the app |

## Put it online

1. Put this folder in the GitHub repository you want to use, at `website/` next to the app source, and push it.
2. Open the Cloudflare dashboard, then **Workers and Pages**, then **Create**, then **Pages**, then **Connect to Git**.
3. Pick the repository. Set **Framework preset** to None, leave **Build command** empty, and set **Build output directory** to `website`.
4. Press **Save and Deploy**. Cloudflare gives you a `*.pages.dev` address in about a minute.
5. Add your own domain under **Custom domains** if you have one.

Every later commit on that branch starts a new build by itself. There is nothing else to run.

## Tokens

**GitHub, fine grained.** Settings, Developer settings, Personal access tokens, Fine grained tokens. Give it access to this one repository and set **Contents** to Read and write. Nothing else is needed.

**Cloudflare, cache only.** My Profile, API Tokens, Create Token, Custom token. Allow **Zone**, **Cache Purge**, **Purge**. Limit it to your zone. The zone id sits on the zone Overview page, in the right column.

Both tokens are stored in one of two places, and never in the site:

- In the browser on the admin page, in local storage on that computer.
- In Sawtivo Studio, sealed with the Windows Data Protection API in `%APPDATA%\SawtivoStudio\deploy.json`.

Use the admin page only on a computer you trust, and remove the tokens from local storage when you are done on a shared machine.

## One connection, two places

The admin page and Sawtivo Studio hold the same seven details: repository, branch, folder, site address, GitHub token, zone id and Cloudflare token.

- In Studio, the **Website** page has **Copy the connection code** and **Paste a code**.
- In the browser admin page, the same two buttons sit in **Where the site goes**.

Paste the code on the other side and both use the same credentials. The code holds the tokens, so treat it like a password and do not post it anywhere.

## Edit the words

Open `https://your-site/admin.html`, paste the repository, the branch, the folder, the GitHub token, the zone id and the Cloudflare token, then press **Load the current file**. Change any field and press **Save changes to GitHub**. The commit is the deploy.

The page also clears the Cloudflare cache, which is only needed when a visitor still sees an old copy.

## The download button

`content.json` holds the address in `hero.primaryUrl` and `release.downloadUrl`. Point both at the setup file.

A GitHub release keeps one address that always serves the newest file:

1. Releases, Draft a new release, tag `v1.0.0`.
2. Upload the file as **`SawtivoSetup.exe`**, not with the version in the name.
3. Publish the release.

The address `https://github.com/OWNER/REPO/releases/latest/download/SawtivoSetup.exe` then serves the newest upload. If you upload with the version in the file name, use that full name in the address.

## From Studio

The **Website** page in Sawtivo Studio asks for the same details once. After that:

- **Publish the website now** commits every file in this folder to the branch.
- **Clear the Cloudflare cache** purges the zone.
- **Open the website** and **Open the admin page** open the browser.

Studio builds release packages. It does not install anything.

## Wording rules for this site

Plain sentences. No em dashes or en dashes. No numbered steps in the public copy. No double negatives. Headings carry no full stop. Say what the app does and what it needs, and leave the praise out.
