# whisperhoe

Local voice dictation and voice commands for Linux, in Hinglish (Hindi + English), with a glowing orb overlay that listens, thinks and talks back. Everything runs on your machine: no cloud, no account, no AI API.

- **Hands-free conversation**: say **"Yoyo"** or **"Wake up yoyo"** and it keeps listening and doing every command you say until you say **"bye-bye"**. No keys are grabbed, so all your keyboard shortcuts keep working (optional hotkeys: `hotkey_dictate = "Caps_Lock"`, `hotkey_command = "Alt_R"`).
- **Hears you, not your computer**: PipeWire's echo canceller removes whatever your speakers play (videos, music, its own voice) from the mic (`echo_cancel = true`). In conversation mode, anything that isn't a command is typed.
- **Timers and reminders**: "10 minute ka timer", "remind me in 20 minutes to drink water", "5 baje yaad dilana meeting", "timer kitna bacha", "timer cancel karo".
- **Quick answers**: "battery kitni hai", "cpu kitna use ho raha", "delhi ka weather", "kaunsa gaana chal raha hai", "25 into 48", "15 percent of 200".
- **Reads to you**: highlight text and say "ye padh ke sunao"; "clipboard me kya hai". New desktop notifications are read aloud (`speak_notifications`), and it warns at 15% / 5% battery.
- **Routines**: "start recording routine work mode", say the steps, "stop recording"; then just say "work mode". "list routines", "delete routine work mode". Risky steps are never replayed.
- **Type by voice**: "Yoyo, type see you at 5" types it; "Yoyo, type" then speak types your next sentence.
- **Dictation mode**: "start dictation" types everything you say until "stop dictation". "new line", "full stop", "delete last word" and "galat" (undo) edit as you go.
- **Click anything, in any app**: say what it says ("click subscribe", "play bugatti vs tesla", "skip intro dabao"), or its position ("teesra video", "last movie"). "show numbers" puts a number on every text, picture and icon on screen ("7"); "show grid" gives a zoomable 3x3 grid for anything else.
- **Keyboard and windows**: "press control shift t", "alt tab", "workspace 3", "next window", "window maximize karo", "chrome pe jao".
- **Undo**: "galat" / "undo that" reverses the last action where possible (closes the tab or app it opened, deletes text it typed, puts the volume back).
- **Do things by voice**:
  - `chrome kholo`, `youtube pe lofi lagao`, `python tutorial search karo`
  - `naya tab`, `neeche scroll karo`, `volume badhao`, `agla gaana`
  - `subscribe dabao`, `teesra connect pe click karo` (reads the screen and clicks the text you name)
  - `chrome band karo`, `run ls -la`, `computer band karo` (risky actions ask first; answer `haan` / `nahi`)
  - `center me aao`, `bottom left corner jao` (moves the orb)
  - `phir se` repeats the last command; `isko band karo` closes the app it just opened
- **Talks back in English** with a local neural voice (you can speak Hinglish), and stops the moment you start speaking.
- **Learns from you**: if a phrase fails and you rephrase it, the original phrase works next time. Names you use often are recognised better.

## How it works

| Part | Tech |
|---|---|
| Wake word | "yoyo": utterances cut at pauses, checked by Whisper `tiny.en` on CPU, confirmed by the main model. Optional [openWakeWord](https://github.com/dscripka/openWakeWord) model (`wake_word = "hey_jarvis"`) |
| Speech to text | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) `large-v3-turbo` (GPU, CPU fallback), long speech split at pauses |
| Commands | Rule-based Hinglish parser with fuzzy and phonetic matching (no LLM) |
| Screen clicks | Accessibility tree (AT-SPI) first: instant, exact, knows icon names; [RapidOCR](https://github.com/RapidAI/RapidOCR) text + OpenCV tile/icon detection as fallback. Chromium-based browsers need `--force-renderer-accessibility` |
| Brain (optional) | Any OpenAI-compatible chat API with tool calling (default Groq `openai/gpt-oss-120b`), planning with whisperhoe's own actions |
| Voice | [Piper](https://github.com/OHF-Voice/piper1-gpl) TTS, `en_GB-alan-medium` |
| Overlay | PySide6 (Qt), cached sprites, adaptive frame rate (~2% CPU idle) |
| Hotkeys / input | X11 `XGrabKey`, `xdotool`, `xclip` |

## Requirements

- Linux with **X11** (Wayland is not supported yet)
- `xdotool`, `xclip`, `ffmpeg`, PipeWire or PulseAudio (`pactl`)
- [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you)
- NVIDIA GPU recommended (works on a 4 GB GTX 1650); CPU works but is slower

## Install

```bash
git clone https://github.com/ishaanluthra/whisperhoe.git
cd whisperhoe
uv sync
mkdir -p ~/.local/share/whisperhoe/voices
uv run python -m piper.download_voices en_GB-alan-medium --data-dir ~/.local/share/whisperhoe/voices
```

The Whisper model (~1.6 GB) downloads on first start.

## Use

```bash
uv run whisperhoe            # start (orb appears, voice greets you)
uv run whisperhoe stop       # quit (or right-click the orb, or hover it and click x)
uv run whisperhoe --no-ui    # headless
uv run whisperhoe learned    # what it has learned
uv run whisperhoe forget all # forget it
```

Say "Yoyo" and speak; a short pause ends the command. Or hold a hotkey to talk, or tap it once to start and again to stop.

## Configure

Create `~/.config/whisperhoe/config.toml`; any field of `Config` in [`src/whisperhoe/config.py`](src/whisperhoe/config.py) can be set:

```toml
hotkey_dictate = "Caps_Lock"
hotkey_command = "Alt_R"
wake = true
wake_name = "yoyo"         # your wake word
wm_mod = "alt"             # your window manager modifier (dwm default)
plain_text = true          # typed text lowercase, no punctuation
model = "large-v3-turbo"   # "small" for low VRAM
voice = true
voice_name = "en_GB-alan-medium"
```

## See what it's doing

- **Activity panel**: a card on the right lists every action, brain step, answer, timer and notification as it happens, only when you ask: "show activity" / "hide activity" (`activity_panel = "off" | "auto" | "always"`, default off: the feed lives in fullscreen mode).
- **Fullscreen mode**: "fullscreen mode" / "jarvis mode" turns the screen into the assistant view (big orb, caption, clock, full activity feed); "exit fullscreen" or right-click to leave. It steps aside on its own whenever it needs to click or type in your apps. Long brain answers (summaries, lists) appear here and in the panel.

## The brain (optional, online)

Requests the local rules don't understand, and long or multi-step ones, can go to an online model that plans them with whisperhoe's own actions: "open youtube, search lofi and play the third video", "reply that I'll be there by 8", "summarise this page", "france ki capital kya hai", "make this more polite".

1. Create a free API key at https://console.groq.com/keys (or use any OpenAI-compatible API via `brain_url` / `brain_model`).
2. Save it so only you can read it:
   ```bash
   mkdir -p ~/.config/whisperhoe && install -m 600 /dev/null ~/.config/whisperhoe/brain_key && nano ~/.config/whisperhoe/brain_key
   ```
   (or set `GROQ_API_KEY` in your environment)
3. Restart whisperhoe.

What is sent: only those requests, plus the focused window's title, visible labels, readable text and selected text (`brain_screen = false` to stop sending screen text). Plans that would send, submit, delete or buy something ask you first; the brain can never run shell, power or close commands.

## Safety

The wake word can be triggered by any voice near the mic, including a video or a call. So:

- Shell commands, shutdown/restart and Enter in a terminal are **refused by voice** by default. Set `hotkey_command = "Alt_R"` to allow them with Right Alt + "yes", or `handsfree_risky = true` to allow a spoken "yes" (anyone near the mic could give it).
- In conversation mode everything heard is treated as a command until "bye-bye", including speech from videos; misheard chatter is shown but not spoken back.
- Closing apps or windows asks first and accepts a spoken "yes" / "haan".
- Pressing Enter (or Ctrl+M / Ctrl+J) in a terminal by voice also needs Right Alt + "yes", so typed text can't be run by someone else's voice. Hands-free dictation ends after 90 s of silence. If the focused window can't be identified it is treated as a terminal; add others with `terminal_classes = ["myterm"]`.

## Privacy

The mic is always open for the wake word, but audio never leaves your computer. The learning files in `~/.local/share/whisperhoe/` hold command history (never dictated text), learned phrases and frequent names. They are plain JSON, readable only by you.

## Tests

```bash
uv run python -m unittest tests.test_parser tests.test_learn tests.test_persona tests.test_listen tests.test_sessions tests.test_brain
```

## License

[GPL-3.0](LICENSE)
