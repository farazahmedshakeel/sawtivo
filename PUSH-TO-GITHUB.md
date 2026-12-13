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

## 1. The repository

The repository is public and its name is `sawtivo`, under `farazahmedshakeel`. The branch is `main`. The first push is done.

## 2. Push a change

Open a terminal in `Sawtivo-Next` and push. Git asks for a user name and a password. The password is a personal access token, not the account password. Make one at Settings, Developer settings, Personal access tokens. Give it this one repository and set **Contents** to Read and write.

```
git add .
git commit -m "What changed"
git push
```

The commit carries `Faraz Ahmed` and the GitHub no reply email only. No second author is added.

## 3. The sign in

Sawtivo Studio and the website admin ask for the same email and password before they open. The first pair is:

```
Email:    Frazahmed463@gmail.com
Password: Bigdaddy69@@
```

On the **Email and password** page you can set a new pair. The old password is not asked for, because the panel already proves who you are. Studio keeps only a hash, in `%APPDATA%\SawtivoStudio\signin.json`.

The Worker keeps its own copy in Cloudflare KV, so a new pair works on the site at once and survives a deploy.

## 4. Connect Cloudflare to the repository

The workflow in `.github/workflows/deploy.yml` sends the Worker and the site to Cloudflare on every push to `main`. It needs two repository secrets.

1. Open the repository on GitHub.
2. Go to **Settings**, then **Secrets and variables**, then **Actions**.
3. Press **New repository secret** and add `CLOUDFLARE_API_TOKEN` with your Cloudflare API token.
4. Press **New repository secret** again and add `CLOUDFLARE_ACCOUNT_ID` with your account id.

Both secrets are already set on the repository, and one run has finished green. From now on, a push to `main` that touches `website/` or `worker/` deploys by itself. The run shows under the **Actions** tab. You can also press **Run workflow** there to deploy without a new commit.

`python tools/set_actions_secrets.py` sets both secrets again from the sealed Studio settings. `python tools/deploy_now.py` deploys from this PC instead.

The token needs these rights:

- **Account**, **Workers Scripts**, **Edit**
- **Account**, **Workers KV Storage**, **Edit**
- **Zone**, **Cache Purge**, **Purge** when you have a domain on Cloudflare

## 5. The live site

The site is at `https://sawtivo.obiz.workers.dev`. The editor is at `/admin`.

To deploy from this computer instead, without GitHub:

```
cd worker
CLOUDFLARE_API_TOKEN=your_token CLOUDFLARE_ACCOUNT_ID=your_account npx wrangler deploy
```

The Worker holds three secrets, set once with `npx wrangler secret put`:

- `SESSION_KEY`, a long random text that signs the admin cookie
- `CLOUDFLARE_TOKEN`, used to clear the cache after a save
- `GITHUB_TOKEN`, used to commit `website/content.json`

No key is typed on the admin page.

## 6. Edit the words

Open `/admin`, sign in, change a field and press **Save changes to GitHub**. The save is a commit, and the site reads that file within a minute, so the change shows without a new deploy.

Studio also has a **Website** page for the same file, for the PC that builds the product. The page has five tabs:

- **Connection**: the repository, the address and the two tokens
- **Words and pictures**: the words on the home page
- **Live admin**: sign in to the live admin page and send the words with no build
- **Publish**: send the site files and clear the cache
- **Downloads**: the build files on the release

The sidebar keeps every page in four groups: **Start**, **Words and files**, **Release** and **Settings**.

## 7. The download button and the build files

All the build files sit on one GitHub release, tag `app`. Studio makes the release the first time it sends a build.

| File | Who uses it |
| --- | --- |
| `SawtivoSetup.exe` | The customer. The only file the public site links to. |
| `Sawtivo.exe` | The app without an install. |
| `SawtivoStudio.exe` | The creator panel. Admin only. |
| `Sawtivo-Everything.zip` | All three, for a new PC. |

The addresses never change:

- Setup: `https://github.com/farazahmedshakeel/sawtivo/releases/latest/download/SawtivoSetup.exe`
- Every file: `https://github.com/farazahmedshakeel/sawtivo/releases/latest`

To send a build, open **Website** in Studio and press **Send the build files**. Studio zips the three files, replaces the old copies and keeps the addresses. The same page has **Take a copy of the setup**, **Take a copy of Studio** and **Take all three**, so the app can come back on any PC.

The browser admin page lists the same files under **Files to download**, so you can take them on a computer that has no Studio and no token.

From a terminal: `python tools/publish_release.py`.

The setup file is not in the repository, because it is a build result.

## Notes

- The admin page keeps a signed cookie on that computer. Use it on a computer you trust.
- Studio builds the packages. It does not install anything.
- `seed/` holds the files Studio puts in a package. Run `python tools/make_seed.py` before a Studio build.
