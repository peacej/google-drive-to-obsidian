# Google Drive to Obsidian

Exports a Google Drive folder into a generated Obsidian mirror while retaining folder hierarchy, converting resolvable Google links to relative local links, adding source metadata, and generating folder index notes.

## Requirements

- macOS with Python 3.10 or newer
- `rclone` configured with a Google Drive remote

```bash
brew install rclone
rclone config
```

## Run

```bash
./gdrive_to_obsidian.py \
  --remote "gdrive:Knowledge Base" \
  --output "$HOME/Documents/Obsidian/My Vault/Google Drive Import"
```

The output must be a dedicated generated folder, not the vault root. Do not manually edit it: each successful run replaces the managed folder.

Use `./gdrive_to_obsidian.py --help` for exclusions, shortcut handling, and other options.
