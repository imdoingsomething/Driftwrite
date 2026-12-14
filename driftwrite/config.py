"""Settings, stored as JSON in ~/.config/driftwrite/config.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .storage import DEFAULT_PATTERN


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "driftwrite" / "config.json"


@dataclass
class Config:
    configured: bool = False          # first-run setup completed?
    file_type: str = ".md"
    name_pattern: str = DEFAULT_PATTERN
    save_dir: str = ""
    lines_shown: int = 5
    fade_direction: str = "up"        # "up" or "down"
    pin_slots: int = 3
    box_width: int = 720
    theme_mode: str = "system"        # system | light | dark | custom
    custom_bg: str = "#1e1e2e"
    custom_fg: str = "#cdd6f4"
    custom_accent: str = "#89b4fa"
    font: str = ""                    # "" = follow the Omarchy / system font
    font_size: int = 18
    spell_check: bool = True
    spell_lang: str = ""              # "" = system locale
    show_metrics: bool = False
    stat_words: bool = True
    stat_lines: bool = True
    stat_wpm: bool = True
    stat_timer: bool = True
    stat_spell: bool = True

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or config_path()
        cfg = cls()
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return cfg
        known = {f.name for f in fields(cls)}
        for k, v in data.items():
            if k in known and type(v) is type(getattr(cfg, k)):
                setattr(cfg, k, v)
        if cfg.font == "Monospace":       # old default: now means "follow the system"
            cfg.font = ""
        cfg.lines_shown = max(2, min(12, cfg.lines_shown))
        cfg.pin_slots = max(1, min(5, cfg.pin_slots))
        cfg.box_width = max(320, min(1600, cfg.box_width))
        cfg.font_size = max(8, min(72, cfg.font_size))
        if cfg.fade_direction not in ("up", "down"):
            cfg.fade_direction = "up"
        return cfg

    def save(self, path: Path | None = None) -> None:
        path = path or config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2))
        os.replace(tmp, path)
