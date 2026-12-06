"""Quick local answers: battery, system load, weather, maths, current song, selected text.

Each returns a short English sentence ready to show and speak.
"""

import ast
import glob
import math
import operator
import re
import subprocess
import time
import urllib.parse
import urllib.request


def battery() -> str:
    bats = sorted(glob.glob("/sys/class/power_supply/BAT*"))
    if not bats:
        return "I couldn't find a battery."
    cap = int(open(f"{bats[0]}/capacity").read().strip())
    status = open(f"{bats[0]}/status").read().strip().lower()
    state = {"charging": ", charging", "full": ", fully charged", "discharging": ""}.get(status, "")
    return f"Battery is at {cap} percent{state}."


def battery_level() -> tuple[int, bool] | None:
    """(percent, charging) or None without a battery."""
    bats = sorted(glob.glob("/sys/class/power_supply/BAT*"))
    if not bats:
        return None
    cap = int(open(f"{bats[0]}/capacity").read().strip())
    return cap, open(f"{bats[0]}/status").read().strip().lower() != "discharging"


def _cpu_times() -> tuple[int, int]:
    vals = [int(v) for v in open("/proc/stat").readline().split()[1:]]
    return sum(vals), vals[3] + vals[4]  # total, idle + iowait


def system() -> str:
    t0, i0 = _cpu_times()
    time.sleep(0.3)
    t1, i1 = _cpu_times()
    cpu = 100 * (1 - (i1 - i0) / max(1, t1 - t0))
    mem = {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in open("/proc/meminfo"))}
    used = 100 * (1 - mem["MemAvailable"] / mem["MemTotal"])
    return f"CPU is at {cpu:.0f} percent and memory at {used:.0f} percent."


def weather(city: str = "") -> str:
    url = f"https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%C,+%t,+feels+like+%f"
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            line = r.read().decode().strip()
    except OSError:
        return "I couldn't reach the weather service."
    line = line.replace("°C", " degrees").replace("+", "")
    return line if line and "unknown" not in line.lower() else "I couldn't get the weather."


def now_playing() -> str:
    try:
        out = subprocess.run(["playerctl", "metadata", "--format", "{{title}} by {{artist}}"],
                             capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    return f"Playing {out}." if out and out != "by" else "Nothing is playing."


def selection(clipboard: bool = False) -> str:
    """Highlighted text (X primary selection), or the clipboard."""
    sel = "clipboard" if clipboard else "primary"
    try:
        return subprocess.run(["xclip", "-o", "-selection", sel], capture_output=True, text=True,
                              timeout=1).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ---- calculator ------------------------------------------------------------------------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg}
_WORDS = [
    (r"\bsquare root of\b", " sqrt "), (r"\bsquared\b", " ** 2 "), (r"\bcubed\b", " ** 3 "),
    (r"\bpercent of\b|\bpercent\s+ka\b|% of\b", " * 0.01 * "), (r"\bpercent\b|%", " * 0.01 "),
    (r"\b(plus|add|jod|aur)\b", " + "), (r"\b(minus|less|ghata|kam)\b", " - "),
    (r"\b(into|times|multiplied by|multiply|guna|x)\b|×", " * "),
    (r"\b(divided by|divide by|divided|by|over|bhag)\b|÷", " / "), (r"\bpower\b|\^", " ** "),
]


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        if isinstance(node.op, ast.Pow) and abs(_eval(node.right)) > 100:
            raise ValueError("exponent too large")
        return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "sqrt" and len(node.args) == 1:
        return math.sqrt(_eval(node.args[0]))
    raise ValueError("not arithmetic")


def to_expression(text: str) -> str | None:
    """'25 into 48' -> '25 * 48'. None when it isn't a sum."""
    s = text.lower().replace(",", "")
    for pat, rep in _WORDS:
        s = re.sub(pat, rep, s)
    s = re.sub(r"sqrt\s+([\d.]+)", r"sqrt(\1)", s)
    s = re.sub(r"[^\d.+\-*/() sqrt]", " ", s)
    s = re.sub(r"\b(?!sqrt\b)[a-z]+\b", " ", s)
    s = " ".join(s.split())
    if len(re.findall(r"\d+(?:\.\d+)?", s)) < 1 or not re.search(r"[+\-*/]|sqrt", s):
        return None
    return s


def calc(text: str) -> str:
    expr = to_expression(text)
    if not expr:
        return "I couldn't work that out."
    try:
        value = _eval(ast.parse(expr, mode="eval"))
    except (ValueError, SyntaxError, ZeroDivisionError, TypeError, OverflowError):
        return "I couldn't work that out."
    nice = f"{value:,.4f}".rstrip("0").rstrip(".") if isinstance(value, float) else f"{value:,}"
    return f"That's {nice}."
