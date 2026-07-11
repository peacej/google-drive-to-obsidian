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
  --remote "gdrive:Knowledge Base/Projects/Active" \
  --output "$HOME/Documents/Obsidian/My Vault/Google Drive Import/Projects/Active" \
  --export-formats "md,xlsx,pptx,pdf" \
  --exclude ".DS_Store" \
  --exclude "Archive/**" \
  --skip-shortcuts
```

Write subfolders with `/`. In `--remote`, the path after the remote name and colon is the Google Drive folder (for example, `gdrive:Knowledge Base/Projects/Active`). In `--output`, use the full destination path inside the Obsidian vault. Quote both paths when they contain spaces. The optional flags above may be omitted to use their defaults; repeat `--exclude` for additional patterns.

By default, the export is limited to native Google Docs and `.doc`, `.docx`, and `.txt` files. Native Google Docs are downloaded as Markdown. Pass `--no-documents-only` to export all supported file types instead.

The output must be a dedicated generated folder, not the vault root. Do not manually edit it: each successful run replaces the managed folder.

Use `./gdrive_to_obsidian.py --help` for exclusions, shortcut handling, and other options.
