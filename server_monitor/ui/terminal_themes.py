"""Open-source terminal color themes for the embedded VTE terminal."""

from __future__ import annotations

from gi.repository import Gdk


def _rgb(hex_color: str) -> Gdk.RGBA:
    c = Gdk.RGBA()
    c.parse(hex_color)
    return c


THEMES = {
    "Dracula": {
        "background": "#282a36", "foreground": "#f8f8f2",
        "palette": [
            "#000000", "#ff5555", "#50fa7b", "#f1fa8c",
            "#bd93f9", "#ff79c6", "#8be9fd", "#bfbfbf",
            "#4d4d4d", "#ff6e6e", "#69ff94", "#ffffa5",
            "#d6acff", "#ff92df", "#a4ffff", "#ffffff",
        ],
    },
    "Nord": {
        "background": "#2e3440", "foreground": "#d8dee9",
        "palette": [
            "#3b4252", "#bf616a", "#a3be8c", "#ebcb8b",
            "#81a1c1", "#b48ead", "#88c0d0", "#e5e9f0",
            "#4c566a", "#bf616a", "#a3be8c", "#ebcb8b",
            "#81a1c1", "#b48ead", "#8fbcbb", "#eceff4",
        ],
    },
    "Solarized Dark": {
        "background": "#002b36", "foreground": "#839496",
        "palette": [
            "#073642", "#dc322f", "#859900", "#b58900",
            "#268bd2", "#d33682", "#2aa198", "#eee8d5",
            "#002b36", "#cb4b16", "#586e75", "#657b83",
            "#839496", "#6c71c4", "#93a1a1", "#fdf6e3",
        ],
    },
    "Gruvbox": {
        "background": "#282828", "foreground": "#ebdbb2",
        "palette": [
            "#282828", "#cc241d", "#98971a", "#d79921",
            "#458588", "#b16286", "#689d6a", "#a89984",
            "#928374", "#fb4934", "#b8bb26", "#fabd2f",
            "#83a598", "#d3869b", "#8ec07c", "#ebdbb2",
        ],
    },
    "One Dark": {
        "background": "#282c34", "foreground": "#abb2bf",
        "palette": [
            "#282c34", "#e06c75", "#98c379", "#e5c07b",
            "#61afef", "#c678dd", "#56b6c2", "#abb2bf",
            "#3f4451", "#e06c75", "#98c379", "#e5c07b",
            "#61afef", "#c678dd", "#56b6c2", "#ffffff",
        ],
    },
}


def apply_theme(term, name: str) -> None:
    theme = THEMES.get(name, THEMES["Dracula"])
    term.set_color_background(_rgb(theme["background"]))
    term.set_color_foreground(_rgb(theme["foreground"]))
    palette = [_rgb(c) for c in theme["palette"]]
    term.set_colors(_rgb(theme["foreground"]), _rgb(theme["background"]), palette)


def theme_names() -> list[str]:
    return list(THEMES.keys())