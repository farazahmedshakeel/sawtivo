# Sawtivo user guide

Sawtivo is a second pair of ears during a call. It listens to the sound coming out of your
speakers, keeps the last 35 seconds in memory, and drafts a short reply the moment you ask.
It never opens your microphone, and it never saves audio to disk.

The same guide opens inside the app: **Settings, About, How to use Sawtivo**, or right click the
main window and choose **How to use Sawtivo**.

---

## 1. What it is and what it is not

- Listens to **speaker output only**: the customer, a video, a voice note, a softphone.
- Keeps a rolling 35 second buffer **in RAM**. Older audio is overwritten constantly.
- Sends nothing anywhere until you press **Get Answer** or **Ctrl + Shift + A**.
- Treats your knowledge base as the **authority for company facts**: prices, policies, delivery times, refund windows. When it covers the question, those facts are used word for word.
- Every reply is **written by the model for the question it just heard**. When the knowledge base does not cover a question, the answer comes from general support knowledge instead of a fixed line.
- Never invents a company figure. If a price, destination, payment method, or policy line is missing, it gives the guidance it can support and says the exact detail will be confirmed.
- It is not a recorder, not a note taker, and not a microphone app.

## 2. Before your first call

1. **Connection**: paste a Groq API key, then press **Test connection** until every row is green.
   Gladia is optional and only there as an alternative speech to text route.
2. **Capture**: confirm the output device listed is the one your calls play through, usually your
   speakers or headset. Press **Refresh devices** after plugging anything in.
3. **Knowledge base**: paste your real facts, one line each. Delivery times, return window, prices,
   opening hours, warranty length. This text is the source of truth for company facts. Anything
   outside it still gets a real answer from general support knowledge, so add the facts you want
   quoted exactly: if it says you deliver to the EU and UK only, that list is what the reply uses.
4. **Answer**: keep the shortcut at **Ctrl + Shift + A**. Pick **Short** if you read replies aloud
   fast, **Balanced** for normal calls, **Detailed** when the customer needs a next step.

## 3. During a call

1. Let the customer finish the question.
2. Press **Get Answer**, or the global **Ctrl + Shift + A** from inside your CRM.
3. Read the reply out, press the copy button and paste it into the chat, or press the speaker
   button to hear it first. The same speaker button stops the reading.
4. Press **Ctrl + Shift + P** to pause listening while you talk privately; the same shortcut resumes.
5. Press **What it heard** to see the exact words that produced the reply.
6. Use the arrow buttons in the reply card to walk back through earlier answers from the same call.
7. Press the save button to keep a reply, its transcript, and the model name as a text file on
   your own computer. Nothing is saved unless you press it.

## 4. Where it works

Any audio your speakers play:

- Snapchat, WhatsApp, Telegram, Discord calls
- Teams, Zoom, Meet, Webex
- CRM softphones and browser dialers
- YouTube, recorded voicemails, training videos

Headphones work too: Sawtivo follows the default output device automatically. If a call goes silent
after you switch devices, open **Capture** and press **Refresh devices**.

## 5. Tips that make answers better

- Keep the knowledge base short and factual. One clear line per policy beats a long page.
- Wait for the question to end. A long question needs the full buffer.
- **No reply yet** means the buffer is still filling. Give it a few seconds of speech.
- Press **Get Answer** again after the customer adds detail. It always uses the newest audio.
- If the answer is close but missing a fact, add that fact to the knowledge base and save it.
- Pin the window so it stays above your CRM, and lower opacity if it covers a form.
- If an answer arrives while you are mid sentence, keep talking: the reply stays on screen.

## 6. If something looks wrong

| What you see | What to do |
| --- | --- |
| Level meter stays flat | Wrong output device, or nothing is playing. Refresh devices in Capture. |
| `Add your API key first` | Open Settings, Connection and paste the key, then Test connection. |
| `Only a moment of audio is buffered` | Wait until the customer has spoken for a few seconds. |
| Answers feel generic | The exact fact is missing from the knowledge base. Add it and save. |
| Reply says a detail will be confirmed | That fact is not in the knowledge base. Add it and save. |
| Window is faded or in the way | Settings, Answer, set opacity back to 100 percent. |
| A shortcut does nothing | Another app owns it. Change it in Settings, Answer. |

## 7. Privacy in one paragraph

Audio is captured from the speakers, converted to mono 16 kHz, and held in a memory ring buffer
that overwrites itself. Nothing is written to disk, no temporary files are created, and no request
leaves your computer while Sawtivo is only listening. When you press Get Answer, that one buffer is
sent as an in memory WAV to your chosen speech to text and language model endpoints, and the answer
comes back to the window. Closing the app clears the buffer.
