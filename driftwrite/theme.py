"""Colours: Omarchy's active theme by default, with light/dark/custom overrides.

Omarchy stages the active theme in ``~/.local/state/omarchy/current/theme/``
(older releases used ``~/.config/omarchy/current/theme/``; both are checked, newest
first).  That directory holds a ``colors.toml`` (background / foreground / accent /
color0..color15, or named red/green/... keys); themes without one only have terminal
configs such as ``alacritty.toml``.  ``omarchy-theme-set`` replaces the whole directory
and rewrites ``theme.name`` next to it, so we watch both.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class Palette:
    bg: str
    fg: str
    accent: str
    red: Optional[str] = None
    selection_bg: Optional[str] = None
    selection_fg: Optional[str] = None

    @property
    def dark(self) -> bool:
        return luminance(self.bg) < 0.5

    @property
    def muted(self) -> str:
        return mix(self.bg, self.fg, 0.45)

    @property
    def faint(self) -> str:
        return mix(self.bg, self.fg, 0.18)

    @property
    def error(self) -> str:
        if self.red:
            return self.red
        return "#f7768e" if self.dark else "#c0392b"

    @property
    def raised(self) -> str:
        return mix(self.bg, self.fg, 0.07)


DARK = Palette("#1a1b26", "#c0caf5", "#7aa2f7")
LIGHT = Palette("#f5f1e8", "#3b3a36", "#4a7a8c")

_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _norm(value) -> Optional[str]:
    if not isinstance(value, str):
        return None
    m = _HEX.match(value.strip().strip("'\"").replace("0x", "#"))
    return "#" + m.group(1).lower() if m else None


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def luminance(h: str) -> float:
    r, g, b = _rgb(h)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def mix(a: str, b: str, t: float) -> str:
    ra, rb = _rgb(a), _rgb(b)
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ra, rb))


def theme_dirs() -> list[Path]:
    """Candidate locations of Omarchy's active theme, newest layout first."""
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    conf = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return [Path(state) / "omarchy" / "current" / "theme",
            Path(conf) / "omarchy" / "current" / "theme"]


def theme_dir() -> Path:
    """The first candidate that exists (else the newest layout)."""
    dirs = theme_dirs()
    for d in dirs:
        if d.is_dir():
            return d
    return dirs[0]


def _from_colors(colors: dict) -> Optional[Palette]:
    bg, fg = _norm(colors.get("background")), _norm(colors.get("foreground"))
    if not (bg and fg):
        return None
    accent = _norm(colors.get("accent")) or _norm(colors.get("color4")) or _norm(colors.get("blue"))
    red = _norm(colors.get("red")) or _norm(colors.get("color1"))
    return Palette(bg, fg, accent or fg, red,
                   _norm(colors.get("selection_background")),
                   _norm(colors.get("selection_foreground")))


def read_omarchy_palette(directory: Optional[Path] = None) -> Optional[Palette]:
    for d in ([directory] if directory else theme_dirs()):
        try:
            pal = _from_colors(tomllib.loads((d / "colors.toml").read_text()))
            if pal:
                return pal
        except (OSError, ValueError):
            pass
        try:
            c = tomllib.loads((d / "alacritty.toml").read_text()).get("colors", {})
            normal = c.get("normal", {})
            pal = _from_colors({
                "background": c["primary"]["background"],
                "foreground": c["primary"]["foreground"],
                "accent": normal.get("blue") or c.get("cursor", {}).get("cursor"),
                "red": normal.get("red"),
                "selection_background": c.get("selection", {}).get("background"),
                "selection_foreground": c.get("selection", {}).get("text"),
            })
            if pal:
                return pal
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return None


def theme_fingerprint(directory: Optional[Path] = None) -> tuple:
    """Changes whenever Omarchy switches theme, so we can follow it live."""
    out = []
    for d in ([directory] if directory else theme_dirs()):
        for name in ("colors.toml", "alacritty.toml"):
            try:
                st = (d / name).stat()
                out.append((str(d), name, st.st_mtime_ns, st.st_ino))
            except OSError:
                pass
        try:
            out.append((str(d), "name", (d.parent / "theme.name").read_text().strip()))
        except OSError:
            pass
    return tuple(out)


def resolve_palette(cfg) -> Palette:
    if cfg.theme_mode == "light":
        return LIGHT
    if cfg.theme_mode == "dark":
        return DARK
    if cfg.theme_mode == "custom":
        return Palette(_norm(cfg.custom_bg) or DARK.bg, _norm(cfg.custom_fg) or DARK.fg,
                       _norm(cfg.custom_accent) or DARK.accent)
    return read_omarchy_palette() or DARK


# ------------------------------------------------------------------- fonts
# Omarchy's font switcher rewrites the terminal configs, so any of them tells us
# the font Omarchy is using.  Fall back to fontconfig's default monospace.

def _config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))


def _font_files(base: Optional[Path] = None) -> list[Path]:
    b = base or _config_home()
    return [b / "ghostty" / "config", b / "alacritty" / "alacritty.toml", b / "kitty" / "kitty.conf",
            b / "foot" / "foot.ini", b / "fontconfig" / "fonts.conf"]


def _clean(v: str) -> str:
    return v.strip().strip("'\"").strip()


def font_from_configs(base: Optional[Path] = None) -> Optional[str]:
    ghostty, alacritty, kitty, foot, _fc = _font_files(base)
    try:
        m = re.search(r"^\s*font-family\s*=\s*(.+)$", ghostty.read_text(), re.M)
        if m and _clean(m.group(1)):
            return _clean(m.group(1))
    except OSError:
        pass
    try:
        fam = tomllib.loads(alacritty.read_text())["font"]["normal"]["family"]
        if isinstance(fam, str) and fam.strip():
            return fam.strip()
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        m = re.search(r"^\s*font_family\s+(.+)$", kitty.read_text(), re.M)
        if m and _clean(m.group(1)):
            return _clean(m.group(1))
    except OSError:
        pass
    try:
        m = re.search(r"^\s*font\s*=\s*([^:#\n]+)", foot.read_text(), re.M)
        if m and _clean(m.group(1)):
            return _clean(m.group(1))
    except OSError:
        pass
    return None


def system_font() -> str:
    """The font to use when the user has not picked one."""
    fam = font_from_configs()
    if fam:
        return fam
    try:
        import subprocess
        out = subprocess.run(["fc-match", "-f", "%{family[0]}", "monospace"],
                             capture_output=True, text=True, timeout=2).stdout.strip()
        if out:
            return out
    except (OSError, ValueError, Exception):
        pass
    return "monospace"


def font_fingerprint(base: Optional[Path] = None) -> tuple:
    out = []
    for f in _font_files(base):
        try:
            out.append((f.name, f.stat().st_mtime_ns))
        except OSError:
            pass
    return tuple(out)


def line_opacities(n: int) -> list[float]:
    """Opacity for ages 0..n-1: full strength, tapering over the oldest lines."""
    taper = 3 if n >= 4 else 2
    out = []
    for age in range(n):
        start = n - taper
        out.append(1.0 if age < start else 1.0 - 0.7 * (age - start + 1) / taper)
    return out


def build_css(p: Palette, font: str, size: int) -> str:
    fam = font.replace("'", "")
    return f"""
window.driftwrite, .dw-root {{ background-color: {p.bg}; color: {p.fg};
  font-family: '{fam}', monospace; }}
window.driftwrite selection, .dw-edit-entry selection {{
  background-color: {p.selection_bg or mix(p.bg, p.accent, 0.35)};
  color: {p.selection_fg or p.fg}; }}
.dw-error {{ color: {p.error}; }}
.dw-line, .dw-pin-text, .dw-edit-entry, .dw-hint {{
  font-family: '{fam}', monospace; font-size: {size}px; color: {p.fg};
}}
.dw-hint {{ color: {p.muted}; }}
.dw-stats {{ color: {p.muted}; font-family: '{fam}', monospace; font-size: 12px;
  letter-spacing: 1px; }}
.dw-surface, .dw-surface:focus {{ outline: none; }}
.dw-caret {{ background-color: {p.accent}; min-width: 2px; }}
.dw-label {{ color: {p.muted}; font-family: '{fam}', monospace; font-size: 11px;
  letter-spacing: 2px; font-feature-settings: "smcp"; }}
.dw-topbar {{ background-color: {p.raised}; border-bottom: 1px solid {p.faint}; color: {p.muted}; }}
.dw-topbar entry, .dw-topbar dropdown button, .dw-topbar button, .dw-settings button,
.dw-settings entry, .dw-settings spinbutton, .dw-settings dropdown button {{
  background: transparent; color: {p.fg}; border: 1px solid {p.faint}; box-shadow: none;
  border-radius: 4px; min-height: 24px; padding: 0 8px;
  font-family: '{fam}', monospace; font-size: 12px; }}
.dw-topbar button:hover, .dw-settings button:hover {{ background: {p.faint}; }}
.dw-topbar windowcontrols button {{ border: none; }}
popover.background > contents {{ background-color: {p.raised}; color: {p.fg};
  border: 1px solid {p.faint}; }}
.dw-settings label {{ color: {p.muted}; font-size: 12px; }}
.dw-pin {{ background-color: {p.raised}; border-left: 2px solid {p.accent};
  border-radius: 2px; padding: 4px 10px; }}
.dw-pin-text {{ font-size: {max(10, size - 4)}px; color: {p.fg}; }}
.dw-badge {{ color: {p.accent}; font-size: 10px; letter-spacing: 2px;
  font-family: '{fam}', monospace; font-feature-settings: "smcp"; }}
.dw-ctl {{ min-height: 20px; min-width: 20px; padding: 0 5px; font-size: 11px;
  background: {p.raised}; color: {p.muted}; border: 1px solid {p.faint};
  border-radius: 3px; box-shadow: none; font-family: '{fam}', monospace; }}
.dw-ctl:hover {{ color: {p.fg}; background: {p.faint}; }}
.dw-edit {{ background-color: {p.bg}; border: 1px solid {p.faint}; border-radius: 6px; }}
.dw-edit scrolledwindow, .dw-edit viewport, .dw-edit list {{ background: transparent; }}
.dw-edit-entry {{ background: transparent; border: none; box-shadow: none;
  outline: none; padding: 2px 4px; font-size: {max(10, size - 2)}px; }}
.dw-edit-entry:focus-within {{ background-color: {p.raised}; }}
.dw-row:hover {{ background-color: {p.raised}; }}
.dw-pinned-row {{ background-color: {p.raised}; border-left: 2px solid {p.accent}; }}
.dw-retired .dw-edit-entry {{ color: {p.muted}; }}
.dw-toast {{ background-color: {p.raised}; color: {p.fg}; border: 1px solid {p.faint};
  border-radius: 4px; padding: 6px 14px; font-size: 12px; }}
.dw-setup {{ background-color: {p.bg}; }}
.dw-setup .title {{ font-size: 26px; font-family: '{fam}', monospace; color: {p.fg}; }}
.dw-setup entry, .dw-setup button, .dw-setup dropdown button {{ background: transparent;
  color: {p.fg}; border: 1px solid {p.faint}; border-radius: 4px; box-shadow: none; }}
.dw-setup button.suggested {{ border-color: {p.accent}; color: {p.accent}; }}
.dw-setup button:disabled {{ opacity: 0.35; }}
.dw-setup label.dim {{ color: {p.muted}; }}
"""
