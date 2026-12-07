# CroSubFix

A small CLI tool for Croatian `.srt` subtitles.

Converts Windows-1250 to UTF-8 so letters like `č ć ž š đ` display correctly (`sunèanje` → `sunčanje`).

## Features
- Dry run by default; `--apply` writes changes.
- Recursively scans `.srt` files and skips valid UTF-8.
- Saves original files in a hidden `.srt-backups/` folder next to the subtitles.
- `--rename-hr` optionally adds `.hr.srt` to converted subtitles.
- Does not modify MKV files or embedded subtitle tracks.

## Install
Requires Python 3.9+ and [pipx](https://pipx.pypa.io/).

```bash
pipx install git+https://github.com/hrvojet/crosubfix.git
```

## Usage
```bash
crosubfix "/path/with spaces/TV Shows" --rename-hr          # Preview
crosubfix "/path/with spaces/TV Shows" --apply --rename-hr  # Apply
crosubfix --version
```

CP1250 detection is heuristic: review the preview before applying changes, especially in mixed-language libraries.
