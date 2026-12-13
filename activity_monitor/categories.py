"""Category definitions (stable ids, names, colours) and app -> category rules."""
import json
import os

# id -> (display name, colour). Colours are stable across every view.
CATEGORIES = {
    "browser": ("Browser", "#0A84FF"),
    "ai": ("AI", "#FF9F0A"),
    "dev": ("Development", "#30B0C7"),
    "games": ("Games", "#FF453A"),
    "social": ("Social", "#BF5AF2"),
    "media": ("Media", "#FF375F"),
    "other": ("Other", "#8E8E93"),
}
RULES = {  # first match wins, order matters (ai before dev)
    "browser": ["firefox", "chrome", "chromium", "brave", "vivaldi", "zen", "opera", "librewolf", "edge"],
    "ai": ["chatgpt", "gemini", "copilot", "codex", "perplexity", "ollama", "lmstudio", "mistral", "deepseek"],
    "dev": ["konsole", "kitty", "alacritty", "terminal", "ptyxis", "code", "cursor", "jetbrains",
            "pycharm", "kate", "zed", "gitkraken", "antigravity", "dolphin-emu-no"],
    "games": ["steam", "lutris", "heroic", "game", "wine", "proton", "minecraft", "retroarch",
              "bottles", "itch"],
    "social": ["discord", "telegram", "slack", "signal", "whatsapp", "thunderbird", "teams", "zoom"],
    "media": ["vlc", "mpv", "spotify", "kdenlive", "obs", "gimp", "krita", "haruna", "elisa"],
}
DEFAULT_CATEGORY = "other"
LIGHT_COLORS = {"browser": "#0A64D8", "ai": "#B35F00", "dev": "#00788F", "games": "#D1242F",
                "social": "#8E32C8", "media": "#C71F4B", "other": "#6E6E73"}


def user_config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "activity-monitor", "categories.json")


class Categories:
    """Optional user file {"rules": {"games": ["extra"]}} extends the built-in rules."""

    def __init__(self, path=None):
        self.rules = {k: list(v) for k, v in RULES.items()}
        path = path or user_config_path()
        try:
            with open(path) as f:
                for cat, words in json.load(f).get("rules", {}).items():
                    if cat in CATEGORIES:
                        self.rules.setdefault(cat, []).extend(w.lower() for w in words)
        except (OSError, ValueError, AttributeError):
            pass

    def of(self, app_id, name=""):
        hay = f"{app_id} {name}".lower()
        for cat, words in self.rules.items():
            if any(w in hay for w in words):
                return cat
        return DEFAULT_CATEGORY

    @staticmethod
    def name(cat):
        return CATEGORIES.get(cat, CATEGORIES[DEFAULT_CATEGORY])[0]

    @staticmethod
    def color(cat, dark=True):
        """Stable per-category colour; the light set is darker so chart marks keep >= 3:1 on white."""
        table = CATEGORIES if dark else LIGHT_COLORS
        return table.get(cat, table[DEFAULT_CATEGORY])[1] if dark else LIGHT_COLORS.get(cat, LIGHT_COLORS[DEFAULT_CATEGORY])

    @staticmethod
    def ids():
        return list(CATEGORIES)
