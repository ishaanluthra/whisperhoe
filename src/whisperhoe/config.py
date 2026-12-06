"""Settings. Defaults live here; ~/.config/whisperhoe/config.toml overrides them."""

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "whisperhoe" / "config.toml"


@dataclass
class Config:
    # speech to text
    model: str = "large-v3-turbo"  # multilingual; "small" if VRAM is tight
    language: str | None = "hi"  # Hinglish: hindi decoder + roman prompt keeps english words
    # roman-script Hinglish prompt steers whisper to Roman output and biases vocabulary
    prompt: str = "Kal meeting hai, report bhej dena. Theek hai bhai, main dekhta hoon."
    # one-key hotkeys (X keysym names, optional "ctrl+" style prefixes). Caps_Lock dictates,
    # Alt_R runs commands. Hold to talk, or tap to toggle. Caps Lock itself stops working.
    hotkey_dictate: str = ""  # e.g. "Caps_Lock"; empty = no key is grabbed
    hotkey_command: str = ""  # e.g. "Alt_R"; when set, risky voice actions confirm with it
    confirm_timeout_s: float = 20.0
    # spoken replies (piper TTS); voices live in ~/.local/share/whisperhoe/voices
    voice: bool = True
    voice_name: str = "en_GB-alan-medium"
    tap_ms: int = 250  # release before this = toggle mode
    # hands-free: say the wake word, then your command. Hotkeys keep working.
    wake: bool = True
    wake_word: str = ""  # optional openWakeWord model, e.g. "hey_jarvis"
    wake_threshold: float = 0.5
    wake_name: str = "yoyo"  # say this, then your command (checked by a tiny CPU model)
    command_silence_s: float = 1.4  # pause that ends a spoken command (longer = fewer cut-offs)
    dictation_silence_s: float = 1.2  # pause that ends one dictated sentence
    session_timeout_s: float = 20.0  # grid / numbers close after this long without a word
    dictation_idle_s: float = 90.0  # hands-free dictation ends after this much silence
    # shell and power commands started by voice need Right Alt + "yes" to confirm, so audio
    # from a video or another person can never run them. True allows a spoken "yes".
    handsfree_risky: bool = False
    terminal_classes: list = field(default_factory=list)  # extra WM_CLASS names to treat as terminals
    wm_mod: str = "alt"  # window manager modifier (dwm default MODKEY = Mod1/Alt)
    # audio
    input_device: int | str | None = None
    echo_cancel: bool = True  # remove the computer's own sound from the mic (PipeWire WebRTC AEC)
    preroll_s: float = 0.3  # audio kept from before the key press
    min_speech_s: float = 0.25  # shorter clips are dropped
    max_record_s: float = 300.0  # auto-stop a forgotten toggle after this
    # output
    paste: bool = True  # False = type with xdotool instead of clipboard paste
    plain_text: bool = True  # typed text: lowercase, no punctuation (False = as transcribed)
    # optional online brain for requests the rules can't handle (needs an API key, see README)
    brain: bool = True  # only used once a key exists
    brain_url: str = "https://api.groq.com/openai/v1/chat/completions"
    brain_model: str = "openai/gpt-oss-120b"
    brain_screen: bool = True  # send the focused window's labels/text with each brain request
    # what you see
    activity_panel: str = "off"  # off (feed only in fullscreen), auto (pops up on activity), always
    activity_show_heard: bool = False  # also list what you said (Hinglish) in the activity feed
    # proactive
    speak_notifications: bool = True  # read desktop notifications aloud
    battery_alerts: bool = True  # warn at 15% and 5% while unplugged


def load() -> Config:
    cfg = Config()
    if CONFIG_PATH.exists():
        data = tomllib.loads(CONFIG_PATH.read_text())
        known = {f.name for f in fields(Config)}
        for k, v in data.items():
            if k in known:
                setattr(cfg, k, v)
    return cfg
