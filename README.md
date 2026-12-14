# Driftwrite

A distraction-free writing app for [Omarchy](https://omarchy.org) (Hyprland / Wayland), built with
GTK4 and Python. It is made for journaling and first drafts, where re-reading and editing while you
write is the enemy.

Text flows forward one line at a time. As a line crosses a fixed *horizon* it dissolves, so you only
ever see the last few lines you wrote. Everything is saved continuously, so closing the window is
always safe.

## Install

Driftwrite needs GTK4 and PyGObject (Python 3.11+). On Arch / Omarchy:

```bash
sudo pacman -S --needed gtk4 python-gobject
git clone https://github.com/imdoingsomething/Driftwrite.git
cd Driftwrite
./install.sh
```

Then run `driftwrite`, or find *Driftwrite* (with its icon) in your app launcher. The installer puts the icon in `~/.local/share/icons/hicolor`. To try it without installing:
`./bin/driftwrite`.

## First run

Before you can type, Driftwrite asks for three things (all changeable later):

1. **File type** — `.md` (default), `.txt` or `.docx`
2. **File naming** — a strftime pattern; the default is a timestamp like `2026-12-13-2229`
3. **Save folder** — any folder, e.g. your Obsidian vault

## Writing

| | |
|---|---|
| **Type** | Text wraps at the box width and each wrapped line becomes its own object. |
| **Enter** | Forces a line break. Enter twice leaves a blank line (a paragraph break). |
| **Fade** | Lines past the *lines shown* limit dissolve at the horizon (upward by default, or downward). The writing line stays vertically centred either way. |
| **Backspace** | Only reaches lines that have not faded yet. Faded lines are sealed on purpose. |
| **Ctrl+P** | Pins the current line (or the last finished one) to a numbered note just past the writing line, on the side the text is not receding toward, so it stays in view. When all slots are full the oldest pin is replaced. |
| **Hover a line** | Small controls appear: `pin`, pin into slot `1`–`N`, `×` delete. Pinned notes get `edit`, move-to-slot and `×`. |
| **Edit view** | Rest the pointer at the horizon edge (or press **Ctrl+E**, or click *edit view*) to peel back the fade. Every line is editable, pinned notes move to the top above all the text and are highlighted where they were pinned. Typing new text is paused. Leave with **Esc**, the *exit view* button, or by moving the pointer away (unless you have clicked into a line). |
| **Ctrl+Q** | Quit. |

The top bar (file name, type, *open*, edit view, settings, window controls) hides once you start
typing or after 5 seconds without interaction. Move the pointer to the top edge to bring it back.

### Files

* The file is created with your first words and is rewritten atomically as you write (about a quarter
  of a second after you stop typing, and again on close). The line you are in the middle of is saved too.
* `.md` / `.txt` are plain text. Soft-wrapped lines are joined back into one line; Enter breaks are kept.
* `.docx` is a minimal valid Word document written directly (no extra dependency).
* **Pinned lines** are removed from the flowing text but are written where they were pulled out:
  as an Obsidian-style callout in `.md`
  (`> [!pin] Pin 1` … ), as `[Pin 1] text` in `.txt`, and as an indented italic paragraph in `.docx`.
  If a pin is later replaced, its line stays in the file as a callout.
* **open** hands the file to your default app via `xdg-open` (falling back to `gio open`).
* Rename the file from the top bar. Changing file type or folder moves the file.

### Theme and fonts

The default theme follows Omarchy's active theme: Driftwrite reads
`~/.config/omarchy/current/theme/colors.toml` (or `alacritty.toml` on older themes) and re-reads it
every couple of seconds, so it follows `omarchy-theme-set` live. You can override this in
*settings* with light, dark or a custom colour editor, and pick any installed font.
If your Omarchy version stores its theme elsewhere, adapt `read_omarchy_palette()` in
`driftwrite/theme.py`; it is the only place that knows about Omarchy's layout.

Settings live in `~/.config/driftwrite/config.json`.

## Hyprland notes

Driftwrite is an ordinary GTK4 window with its app id `io.github.driftwrite.Driftwrite`. Hyprland
tiles new windows by default; toggle floating with your usual binding, or add a window rule for that
app id (see the Hyprland docs for the current rule syntax). The window draws no titlebar of its own;
its minimize / maximize / close buttons live in the auto-hiding top bar, and you can move and resize
it with Hyprland's usual mouse bindings.

## Development

```bash
python3 -m unittest discover -s tests          # model, storage, config, theme (no GTK needed)
xvfb-run -a python3 tests/ui_smoke.py out/     # drives the real window, writes screenshots
```

`driftwrite/model.py` holds the line/pin/wrap logic and is pure Python; start there when changing
behaviour.

## License

Apache-2.0, see `LICENSE`.
