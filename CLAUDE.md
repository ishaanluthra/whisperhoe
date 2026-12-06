# whisperhoe

Local Hinglish voice dictation and rule-based voice commands, with a Jarvis-style orb overlay. No AI in the command path (yet): vocabulary sets plus fuzzy matching.

Run with `whisperhoe` (launcher `~/.local/bin/whisperhoe` -> `uv run whisperhoe`). `whisperhoe stop` quits it. Flags: `--no-ui` (headless), `--model <name>`, `--file <16k mono wav>`. Tests: `uv run python -m unittest tests.test_parser`.

## Behaviour
- Hands-free (`listen.py`): wake name "yoyo" (config `wake_name`): ambient utterances cut at pauses, Spotter (Whisper tiny.en CPU, example-sentence prompt) gates, main model confirms via `starts_with_name` before acting (false alarms ignored silently). Optional openWakeWord model via `wake_word`. Then then an energy end-pointer captures until a pause. Listener modes wake/capture/hold; it holds while we speak, transcribe or a hotkey owns the mic (`App._arm` decides). Sessions (dictation, grid, numbers) keep capturing without the wake word.
- Safety: `App.source` is hotkey|voice per utterance. Voice-started shell/power set `pending_needs_key`: only Right Alt + yes confirms (`handsfree_risky` overrides). Dictation capture has `dictation_idle_s` timeout and never sends Return to a terminal (`inject.is_terminal`). Keep these when changing the flow.
- Audio in: `echo.py` loads PipeWire `libpipewire-module-echo-cancel` (WebRTC, monitor.mode, owned by a pw-cli child) and the recorder reads source `whisperhoe_aec` via PULSE_SOURCE + device "pulse" (measured ~18 dB less speaker leak). Pauses: command 1.4 s, dictation 1.2 s. Conversation mode types utterances that aren't commands.
- Output language: everything shown or spoken is English (user speaks Hinglish). Keep new Action descs and messages English; failures start with "Couldn't find" (learn.failed).
- Caps Lock (hold with left pinky) = dictate: speech is pasted into the focused window (Ctrl+V, Ctrl+Shift+V in terminals), clipboard restored.
- Right Alt = command: speech is parsed into an action. Safe actions run at once; risky ones (shell, close window/app, power) show the exact action on the orb and wait for "haan"/"nahi" spoken with the command key (times out after 20 s).
- Both keys are single keys, one hand each: hold to talk, or tap quickly to toggle. Caps Lock stops toggling caps (use Shift). Change via `hotkey_dictate` / `hotkey_command` in config (X keysym names; Ctrl+Alt+Space is taken by another app here).
- Overlay: always on top, never takes focus, drag to move (position saved), hover shows a close x, right-click -> Quit. Idle = small dim orb; grows while active.

## Stack
- Python 3.12 pinned via uv (system 3.14 lacks wheels).
- STT: faster-whisper `large-v3-turbo`, language `hi` + Roman Hinglish prompt (keeps output in Roman letters, English words intact). Devanagari that still appears is romanized (`commands/text.py`). GTX 1650 4 GB, RAM tight. Do not put command-like sentences in the prompt, whisper echoes it on weak audio.
- Silence guards in `stt.py`: peak gate and hallucination list ("Hmm.", "Thank you."). Long speech is cut at pauses into <=20 s pieces decoded independently (whisper loops into gibberish past ~60 s otherwise), with temperature fallback and a repeat collapser. `app.py` has a decode watchdog and a 300 s auto-stop so it can never stay deaf.
- Hotkeys: python-xlib XGrabKey (X11/dwm only).
- Overlay perf: adaptive frame rate (50 ms settled idle, 20 ms while active), dirty-rect repaints, cached glow/core sprites, cached tick paths, conical-gradient sweeps. Idle ~4% of a core, whole app ~740 MB RSS. Keep it that way: benchmark before adding draw calls.
- Overlay: PySide6 QPainter, main thread. Backend (asyncio) runs in a thread and talks through `Bridge` signals. Window is override-redirect so dwm ignores it. No compositor on this machine, so it is a masked dark disc; with a compositor it becomes translucent automatically.

## Feel (`persona.py`, overlay)
- Persona: varied short English replies per action (spoken + shown), time-of-day greeting, context follow-ups ("phir se" repeats last safe command, "isko band karo" closes last opened app, still confirmed).
- Orb: dark glass lens with an additive aura of three drifting colour blobs (cached sprites, palette cross-fade per state), vignette, glass highlight, rim light. Voice line while listening/speaking, comet arc while thinking, amber ring while confirming. Minimal caption pill with typewriter text. Voice placement: "center me aao", "bottom left corner jao" glides to an anchor (overlay.json fx/fy); dragging switches back to free position.
- Budget: settled idle ~2% CPU, active ~19%. Benchmark (Bridge + Overlay, process_time per state) before adding draw calls.
- Voice (`voice.py`): piper `en_GB-alan-medium` from ~/.local/share/whisperhoe/voices, ~0.1 s synth, phrase cache, interrupted by any hotkey press. Replies are short English lines (persona); user speaks Hinglish. State `speaking` drives the orb with TTS levels.

## Learning (`learn.py`, files in `~/.local/share/whisperhoe/`)
- Failed command + successful rephrase within 20 s -> alias (only used when the parser fails; risky/confirm actions never learned). Names you use feed whisper `hotwords`. `history.jsonl` logs commands only, never dictated text. `whisperhoe learned` lists, `whisperhoe forget <phrase|word|all>` removes.
- Closing windows (`commands/windows.py`) sends WM_DELETE_WINDOW via Xlib (xdotool windowquit does nothing under dwm), SIGTERM fallback. It closes every window whose class/title matches, after confirmation.

## Sessions and control
- Dictation: `parser.dictation_edit` handles whole-utterance edits (new line, full stop, galat...). Grid/numbers: `hints.py` full-screen XShape-masked layer; `parser.parse_pick` reads numbers (raw words: Hindi teen=3 vs ten=10). Keys/workspaces/windows: `r_keys`, `r_window` (dwm defaults via `wm_mod`), `r_focus`. Undo: `App._undo_action`.
- Latency: ~1.8 s per utterance is the large-v3 encoder on the GTX 1650 (fixed 30 s window), not decode settings.

## Assistant features
- `assist.py`: battery, system load, weather (wttr.in, network), safe calculator (AST, words -> ops), playerctl song, X selection/clipboard. Parser: `r_timer` (durations + clock phrases incl. baje/saade/sawa/paune), `r_ask`, `r_read` (only when nothing else named), `r_routine`. App: `_timer`/`_ring` (in-memory, call_later), routines in ~/.config/whisperhoe/routines.json (recorded from successful commands; risky/session steps skipped on replay; saying the name runs it), `notify.py` dbus-monitor watcher -> `_notified` (skips during dictation/busy, 15 s dedupe), `_battery_watch`.

## Brain (`brain.py`, optional)
- OpenAI-compatible chat API (default Groq `openai/gpt-oss-120b` (llama-3.3-70b is not offered on this account; qwen rejects forced tool_choice)), forced `act` tool returning steps from whisperhoe actions only (say/type/keys/click/open_url/open_app/command/wait). Used when the parser fails or the request is compound (`_is_compound`: >=8 words or and/then/phir). Context: window title/class, a11y labels + text, selection (`brain_screen`). `_run_plan` keeps every safety rule: confirm-required commands are skipped, terminal Enter blocked, plans that send/submit/delete/buy (`_plan_is_risky`) go through the confirm flow. Key from env or ~/.config/whisperhoe/brain_key; never written or printed by us.

## Seeing results
- `ui.log(kind, text)` -> `Bridge.log_added` feeds `panel.ActivityPanel` (right-edge card, auto/always/off) and the fullscreen view in `overlay.py` (`on_view`/`_paint_full`, ~28% CPU only while on, 30 fps dirty-rect). Kinds: heard (only with activity_show_heard), do, step, result, answer, info, error. `App._leave_fullscreen()` runs before anything that needs the real screen (`_NEEDS_SCREEN`, plan steps, sessions, typing). Brain has a `show` step for long text. `r_view` handles fullscreen/jarvis mode and activity panel; plain "full screen karo" is still the app's F11.

## Layout
- `app.py`: state machine (loading, idle, listening, thinking, confirming, error), dictate vs command flow
- `commands/parser.py`: Hinglish rules -> `Action`; `executor.py` runs them; `apps.py` indexes .desktop files; `text.py` romanize, normalise, phonetic skeleton
- `screen.py` (OCR click), `overlay.py`, `hotkey.py`, `audio.py`, `stt.py`, `inject.py`, `config.py`, `__main__.py`
- Config overrides: `~/.config/whisperhoe/config.toml` (keys = `Config` fields)

## Conventions
- Nothing blocking on the hotkey path or the Qt thread; transcription and execution use the executor.
- New command = a rule in `parser.py` + a case in `tests/test_parser.py`. Anything destructive sets `confirm=True`.
- Browser control is keyboard shortcuts on the focused browser (xdotool), not Playwright.
- Clicking (`a11y.py` + `screen.py`): `screen.locate` tries the AT-SPI accessibility tree first (~30 ms, exact names incl. icon buttons, pressed via the element's action, no mouse), OCR as fallback with word-level positions (`_word_spots`: OCR glues neighbouring buttons into one line). One match: flash outline then press; several: numbers session "which one?"; none: YouTube fallback for play. `App._screen_click` caps it at 8 s. `a11y.enable()` sets org.a11y.Status IsEnabled at startup; Chromium/Helium still need `--force-renderer-accessibility`. OCR engine stays warm (30 min).
- Screen interaction (`screen.py`): OCR text with title coverage matching, `tiles()` picture tiles (light/dark pages, ~35 ms), `icons()` unlabeled buttons for numbers mode; `r_tile` for "teesra video"; `r_play` clicks on-screen titles first, YouTube search as fallback.
- Old screen note: "subscribe dabao", "teesra connect pe click karo" OCR the active window (`screen.py`, RapidOCR on ONNX, loads on first use, unloads after 90 s), fuzzy-match the spoken text and click it. Needs visible text: video thumbnails and icons are not matched. ~2 s per command.
- Keep `PROGRESS.md` current.
