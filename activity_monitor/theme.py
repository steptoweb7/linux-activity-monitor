"""Design tokens: flat surfaces, no gradients, no heavy shadows."""
from collections import namedtuple

Tokens = namedtuple("Tokens", "dark window sidebar card border text muted accent accent_text good warn "
                              "bad hover track select_bg")

LIGHT = Tokens(False, "#F5F5F7", "#ECECF0", "#FFFFFF", "#D8D8DE", "#1D1D1F", "#636366", "#007AFF", "#0062CC",
               "#1E7A34", "#9A5B00", "#C62828", "#F0F0F4", "#E4E4EA", "#E2EEFF")
DARK = Tokens(True, "#1C1C1E", "#252527", "#2C2C2E", "#3A3A3C", "#F5F5F7", "#A1A1A6", "#0A84FF", "#4DA3FF",
              "#32D74B", "#FF9F0A", "#FF6961", "#363638", "#48484A", "#1F3552")

RADIUS_CARD = 12
SIDEBAR_W = 220
PAD = 24
ROW_H = 44
FONT_FAMILY = "Noto Sans"
SIZE_TITLE, SIZE_METRIC, SIZE_BODY, SIZE_SMALL = 28, 40, 14, 12
SPACING = (4, 8, 12, 16, 24, 32)


def luminance(hex_color):
    c = hex_color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)
