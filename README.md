# Sawtivo

A live call assistant for Windows. It listens to your speakers, keeps the last 35 seconds of
audio in memory, and drafts a short spoken-friendly answer when you press a shortcut.

Owner and author: **Faraz Ahmed Shakeel**
Coded and developed by Faraz Ahmed Shakeel. Do not claim work that is not yours.
Version 1.0.0. Licence: Sawtivo Personal Use License 1.0.

## What it does

- Captures the audio your speakers play through Windows WASAPI loopback. Your microphone is
  never opened.
- Holds that audio in a fixed circular buffer in RAM. Audio older than the buffer window is
  overwritten as the call continues. No audio file is created at any point.
- Sends nothing while it listens. The network is used only when you press **Get Answer** or
  the global shortcut (`Ctrl + Shift + A` by default).
- Transcribes the buffer with Groq Whisper (`whisper-large-v3-turbo`) or Gladia, then asks a
  Groq hosted model for a two sentence answer that follows your house style.
- Shows the answer in a compact always-on-top window with a status bar, a memory meter, a
  transcript toggle, a copy button, a save button, and a read-aloud button.

The reply pipeline runs in the background, so the window never freezes. Typical measured
round trip on this machine: 0.67 s transcription, 0.53 s answer, about 1.2 s in total.

## Read, save, and copy

- **Read aloud** (speaker button) speaks the reply with the voice already installed in
  Windows, so you can hear the wording before saying it. The same button stops a reading,
  and **Settings, Answer, Read each reply aloud automatically** does it on every answer.
- **Save reply** writes the reply, the words Sawtivo heard, and the model name to a text
  file you choose. Nothing is written unless you press it.
- **Copy reply** puts the reply on the clipboard, and the right click menu also has
  **Copy what it heard** for the transcript.

## How to use it

Open the in-app handbook first: **Settings, About, How to use Sawtivo**, or right click the main
window and choose **How to use Sawtivo**. The same material lives in [GUIDE.md](GUIDE.md), with
setup steps, call flow, where it works, and the tips that make answers better.

## Install

**Option 1, setup wizard (recommended)**

1. Build the app and the setup wizard (commands below).
2. Run `dist\SawtivoSetup.exe`. Windows asks for administrator permission.
3. Read the three documents on the Agreements page and tick all three checkmarks. Setup
   cannot continue until all three are accepted.
4. Choose the install folder (default `C:\Program Files\Sawtivo`) and options.
5. Launch Sawtivo and add your API key in **Settings, Connection**, then press
   **Test connection**.

Setup writes the program files, the three legal documents, a sample knowledge base, an
uninstaller, a Start menu shortcut, and an entry in **Add or remove programs**.
Setup also writes `C:\ProgramData\Sawtivo\install_consent.json` so the app knows which
documents you accepted and when.

**Option 2, run from source**

```bat
python -m pip install -r requirements.txt
python sawtivo.py
```

The first launch opens setup inside the app: consent, then a key, then a live test.

## Add your API keys

Sawtivo needs a Groq API key for speech to text and for the answer model. A Gladia key
is optional and only used when you switch the speech to text provider to Gladia.

Ways to set a key:

- In the app: **Settings, Connection**, paste the key, press **Save changes**, then
  **Test connection**.
- From a terminal: `python sawtivo.py --set-key groq=gsk_...`
- Environment variable: `GROQ_API_KEY` is used when no key is stored.

Keys are encrypted with the Windows Data Protection API and bound to your Windows account.
They never appear in the source, in a log, or in the knowledge base.

## Where files live

| Path | Content |
| --- | --- |
| `%APPDATA%\Sawtivo\config.json` | Settings. Keys are DPAPI encrypted inside this file. |
| `%APPDATA%\Sawtivo\knowledge_base.txt` | The facts Sawtivo may use. |
| `%APPDATA%\Sawtivo\consent.json` | Which legal documents you accepted, and when. |
| `C:\Program Files\Sawtivo` | Program files after setup. |

No audio is ever written to any of these paths or to a temporary folder.

## Build the desktop app

The icon and logo lockups are generated from one geometry definition in `sawtivo.py`, so the
window mark, the monogram and the packaged icon always match.

```bat
python -m pip install -r requirements.txt -r requirements-build.txt
python tools\make_brand.py
pyinstaller --noconsole --onefile --name Sawtivo --icon assets\sawtivo.ico --add-data "assets;assets" --collect-submodules pynput sawtivo.py
```

Output: `dist\Sawtivo.exe`.

## Build the setup wizard

```bat
pyinstaller --noconsole --onefile --name SawtivoSetup --icon assets\sawtivo.ico --add-data "dist\Sawtivo.exe;payload" --add-data "assets;assets" installer.py
```

Output: `dist\SawtivoSetup.exe`. It embeds the packaged app, so you can hand out the
single setup file. If the payload is missing, setup offers to build it for you and shows the
exact command it will run.

Both commands also work without `--noconsole` while you debug. `build.bat` runs the whole
sequence.

## The website

`website/` holds the public site: a home page, the download button, the policy links and a
browser admin page. It is plain HTML, CSS and JavaScript with no build step.

- Cloudflare Pages serves the folder from your GitHub repository. Every commit starts a build.
- `website/admin.html` edits `website/content.json` through the GitHub API, then clears the
  Cloudflare cache when you ask.
- Sawtivo Studio has a **Website** page for the same two jobs. The tokens are sealed with the
  Windows Data Protection API in `%APPDATA%\SawtivoStudio\deploy.json`.
- The **Build update** page in Studio makes a versioned setup in `release/`. It never installs
  anything on the computer that runs Studio.

Deploy steps and the exact token rights are in [website/README.md](website/README.md).

## Command line

```bat
python sawtivo.py --diagnose          :: list loopback devices and key status
python sawtivo.py --test              :: run the real routes and print PASS or FAIL
python sawtivo.py --set-key groq=...  :: store a key
python sawtivo.py --set-provider gladia
python sawtivo.py --version
python installer.py --silent "D:\Apps\Sawtivo"   :: unattended install, needs admin
python installer.py --test-install "%TEMP%\sawtivo-test"  :: install into a folder, no registry
```

## How the answer is shaped

The system prompt is fixed and short. Replies stay within two short sentences or three
brief bullets, avoid em and en dashes, avoid litotes and double negatives, and never open
with an intro line.

Your knowledge base is the authority for company facts: prices, policies, delivery times,
refund windows, stock, account rules. When it covers the question, those facts are used
exactly. When it does not, the model still answers the customer's actual question from the
conversation and general product and support knowledge, and it is instructed never to
invent a company number, price, or promise. Nothing in the pipeline swaps the model's reply
for a canned sentence; if the model returns no text at all, the screen shows that error
instead of a fake answer.

A post processing step enforces the same rules on whatever the model returns, so a stray
dash and negative phrasing are corrected before the reply reaches your screen.

## Models

- Speech to text: `whisper-large-v3-turbo` on Groq, or Gladia v2 pre-recorded.
- Answers: `llama-3.3-70b-versatile` by default (the model named in the brief).

Groq moved `llama-3.3-70b-versatile` to enterprise plans in August 2026. When a key cannot
reach it, Sawtivo retries with `openai/gpt-oss-120b`, remembers the working model for the
session, and shows the model name under the reply. You can pick any model your key exposes
in **Settings, Connection, Refresh models**.

## Privacy summary

- No audio files, no temporary audio files, no recordings.
- The buffer is destroyed when the app closes.
- Audio and text leave the computer only when you ask for an answer.
- No analytics, no telemetry, no account, no server operated by the author.
- Full text in [PRIVACY_POLICY.txt](PRIVACY_POLICY.txt).

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "No speaker loopback device was found" | Connect an output device, play any sound once, then **Settings, Capture, Refresh**. |
| "The API key was rejected" | Paste a key that starts with `gsk_`, then press **Test connection**. |
| "That model is not available on this key" | Press **Refresh models** and pick a model from the list. |
| Window is behind other apps | Press the pin button, or turn on **Keep window above other apps** in Settings. |
| Shortcut does nothing | Another app may own it. Change it in **Settings, Answer, Change shortcut**. |
| Gladia says "user not found" | The Gladia key is not valid for an active workspace. Groq Whisper needs no extra setup. |

## Tests

```bat
python -m unittest discover -s tests -v
```

The suite covers the answer style rules, the RAM buffer maths, DPAPI key round trips, palette
contrast, legal document parity between the app and the installer, and a real install into a
temporary folder.

## Licence

Sawtivo is licensed, not sold, under the Sawtivo Personal Use License 1.0.
See [LICENSE.txt](LICENSE.txt).
