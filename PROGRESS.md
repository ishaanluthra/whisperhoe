# Progress

## Done
- Dictation: hold/tap Caps Lock, `large-v3-turbo` on GPU, Hinglish (Roman output), paste into focused window
- Commands: Right Alt, rule-based Hinglish parser (34 test phrases pass): open apps and sites, YouTube/Google/Maps search, play music (YouTube search), browser tabs/scroll/back/refresh, volume, media keys, edit shortcuts, type text, time/date, shell, close app/window, power
- Confirmation flow for risky actions (spoken haan/nahi, 20 s timeout)
- Orb overlay: always on top, no focus steal, draggable, hover x and right-click Quit, `whisperhoe stop`
- Verified on this machine: GPU model load, hotkey grab via xdotool, dictation pasted end to end, overlay render (idle and listening), start/stop

- Long dictation fix: 75 s clip was gibberish after ~60 s, now clean (chunked decode, fallback, watchdog, auto-stop)
- Click by spoken name via screen OCR ("subscribe dabao", ordinals like "teesra connect"); parser tests pass, matching verified on a real screenshot, ~1.5-2.5 s
- Performance pass: idle CPU ~18% -> ~4%, lazy imports, OCR loads on demand and unloads when idle

- Self-learning: aliases from failed->worked rephrases, hotword vocabulary, command history; CLI `learned` / `forget` (unit-tested)
- Close apps rewritten to send WM_DELETE_WINDOW (verified on an xev window; not yet on a real app)

- Close apps confirmed working by user
- Orb moves by voice (center / corners / edges), glides and remembers
- Persona replies, greeting, "phir se" / "isko band karo" context (unit-tested)
- Orb redesign rendered and benchmarked (idle 4.5%, listening 21%, thinking 18%)

- Orb redesigned from scratch (glass lens + living aura), rendered and benchmarked (idle 1.8%, active ~19%)
- Spoken replies via local piper TTS with barge-in and cache (synthesis verified; playback runs on start)
- Public GitHub repo

- Hands-free: "Hey Jarvis" wake word + end-pointing (offline end-to-end verified with synthesized speech)
- Dictation mode with voice editing, grid and numbered hints, key combos, workspaces/windows, focus by name, undo (unit-tested; grid rendered live)
- All spoken and displayed text is English

- Wake word is now "yoyo" (two-stage: tiny gate + main confirm), tested with 3 synthetic voices and 8 negatives
- Click anything: title matching, Nth video/tile, play-on-screen, icons in numbers mode (tested on a real YouTube page)

- Wake latency fix: bare "yoyo" starts capture in ~150-350 ms with no second check, words said right after are kept; spotter on GPU, CT2 threads passive
- Fixed click crash "X" (negative window coordinates when the orb or a window is partly off-screen)

## Not verified yet
- Accuracy on your real Hinglish voice (only robotic espeak audio tested)
- Command mode end to end by voice (parser tested as text only)
- Confirm flow and thinking/confirming orb states visually
- CPU use of the overlay at idle; smoothness on a real session
- Overlay look with a compositor (picom) running

## Next
- Tune Hinglish accuracy on real recordings (prompt, vocabulary, beam size)
- Command phrasebook growth from real usage; per-user app/site aliases in config
- "teesra video" style ordinals on YouTube thumbnails (needs a browser extension; OCR cannot see them)
- Faster OCR (crop to the likely region, or a smaller model)
- Streaming partial transcripts
- Autostart on login
- Optional AI fallback for phrases the rules miss (decided: later)

## Open questions
- Are Caps Lock (dictate) and Right Alt (command) comfortable? Alternatives: Menu, Scroll_Lock, Pause, F9/F10, Control_R (all free).
- Want picom for a translucent soft-glow orb instead of the dark disc?
