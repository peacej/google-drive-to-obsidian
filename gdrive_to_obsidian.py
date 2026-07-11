#!/usr/bin/env python3
"""Export a Google Drive tree into an Obsidian-friendly generated mirror."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlparse, parse_qs

APP = "gdrive-to-obsidian"
META_DIR = ".gdrive-obsidian"
GOOGLE_MIMES = {
    "application/vnd.google-apps.document": "document",
    "application/vnd.google-apps.spreadsheet": "spreadsheets",
    "application/vnd.google-apps.presentation": "presentation",
}
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
DOCUMENT_EXTENSIONS = {".doc", ".docx", ".txt"}
URL_RE = re.compile(r"https?://(?:docs|drive)\.google\.com/[^\s<>\]\)\"']+")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def die(message: str) -> None:
    raise SystemExit(f"{APP}: {message}")


def run_rclone(args: list[str], capture: bool = False) -> str:
    try:
        result = subprocess.run(
            ["rclone", *args], check=True, text=True,
            stdout=subprocess.PIPE if capture else None,
        )
    except FileNotFoundError:
        die("rclone is not installed (try: brew install rclone)")
    except subprocess.CalledProcessError as exc:
        die(f"rclone failed with exit status {exc.returncode}")
    return result.stdout if capture else ""


def drive_id(url: str) -> tuple[str | None, str | None]:
    parsed = urlparse(url)
    fragment = parsed.fragment or None
    match = re.search(r"/(?:document|spreadsheets|presentation)/d/([^/?#]+)", parsed.path)
    if not match:
        match = re.search(r"/file/d/([^/?#]+)", parsed.path)
    if match:
        return match.group(1), fragment
    if parsed.path.rstrip("/") == "/open":
        return parse_qs(parsed.query).get("id", [None])[0], fragment
    return None, fragment


def relative_link(source: Path, target: Path) -> str:
    relative = os.path.relpath(target, source.parent).replace(os.sep, "/")
    return quote(relative, safe="/@:+")


def rewrite_markdown(path: Path, id_to_path: dict[str, Path], unresolved: list[dict]) -> None:
    text = path.read_text(encoding="utf-8")
    lines, fenced = [], False
    for line_no, line in enumerate(text.splitlines(keepends=True), 1):
        if FENCE_RE.match(line):
            fenced = not fenced
            lines.append(line)
            continue
        if fenced:
            lines.append(line)
            continue

        def replace(match: re.Match[str]) -> str:
            url = match.group(0)
            file_id, fragment = drive_id(url)
            if not file_id or file_id not in id_to_path or fragment:
                if file_id:
                    unresolved.append({"source": str(path), "line": line_no, "url": url,
                                       "reason": "fragment" if fragment else "target-not-exported"})
                return url
            return relative_link(path, id_to_path[file_id])

        lines.append(URL_RE.sub(replace, line))
    path.write_text("".join(lines), encoding="utf-8")


def yaml_quote(value: object) -> str:
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def source_url(item: dict) -> str:
    kind = GOOGLE_MIMES.get(item.get("MimeType", ""))
    if kind:
        return f"https://docs.google.com/{kind}/d/{item['ID']}/edit"
    return f"https://drive.google.com/open?id={item['ID']}"


def add_frontmatter(path: Path, item: dict) -> None:
    original = path.read_text(encoding="utf-8")
    fields = {
        "title": path.stem,
        "google_drive_id": item.get("ID"),
        "google_drive_url": source_url(item),
        "google_drive_path": item.get("Path"),
        "google_drive_mime_type": item.get("MimeType"),
        "source_modified": item.get("ModTime"),
    }
    header = ["---", *(f"{key}: {yaml_quote(value)}" for key, value in fields.items()),
              "import_managed: true", "---", ""]
    path.write_text("\n".join(header) + original, encoding="utf-8")


def index_body(folder: Path, root: Path, folder_item: dict | None) -> str:
    lines = ["---"]
    if folder_item and folder_item.get("ID"):
        lines.append(f"google_drive_folder_id: {yaml_quote(folder_item['ID'])}")
    lines += ["import_managed: true", "---", "", f"# {folder.name if folder != root else root.name}", ""]
    docs = sorted((p for p in folder.iterdir() if p.is_file() and p.name != "_index.md"), key=lambda p: p.name.lower())
    subdirs = sorted((p for p in folder.iterdir() if p.is_dir() and p.name != META_DIR), key=lambda p: p.name.lower())
    if docs:
        lines += ["## Documents", ""]
        lines += [f"- [{p.stem}]({quote(p.name, safe='@:+')})" for p in docs]
        lines.append("")
    if subdirs:
        lines += ["## Subfolders", ""]
        lines += [f"- [{p.name}]({quote(p.name, safe='@:+')}/_index.md)" for p in subdirs]
        lines.append("")
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", required=True, help='rclone source, e.g. "gdrive:Knowledge Base"')
    parser.add_argument("--output", required=True, type=Path, help="dedicated generated folder inside an Obsidian vault")
    parser.add_argument("--export-formats", default="md,xlsx,pptx,pdf")
    parser.add_argument(
        "--documents-only",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="export only native Google Docs and .doc, .docx, and .txt files (default: enabled)",
    )
    parser.add_argument("--exclude", action="append", default=[], help="rclone exclusion pattern; repeatable")
    parser.add_argument("--skip-shortcuts", action="store_true")
    parser.add_argument("--no-frontmatter", action="store_true")
    parser.add_argument("--force", action="store_true", help="replace an existing unmarked output directory")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output = args.output.expanduser().resolve()
    if (output / ".obsidian").exists():
        die("output cannot be the root of an Obsidian vault")
    marker = output / META_DIR / "managed.json"
    if output.exists() and any(output.iterdir()) and not marker.exists() and not args.force:
        die("output exists and is not managed by this tool; use --force to adopt and replace it")

    common = ["--drive-export-formats", args.export_formats]
    for pattern in args.exclude:
        common += ["--exclude", pattern]
    if args.skip_shortcuts:
        common += ["--drive-skip-shortcuts"]

    raw = run_rclone(["lsjson", args.remote, "--recursive", "--hash", *common], capture=True)
    items = json.loads(raw)
    if args.documents_only:
        items = [
            item for item in items
            if item.get("IsDir")
            or item.get("MimeType") == GOOGLE_DOC_MIME
            or PurePosixPath(item.get("Path", "")).suffix.lower() in DOCUMENT_EXTENSIONS
        ]
    paths = [item.get("Path") for item in items]
    if len(paths) != len(set(paths)):
        die("Drive contains duplicate exported paths that cannot safely share a local filesystem")

    output.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = Path(tempfile.mkdtemp(prefix=f".{output.name}-", dir=output.parent))
    stage = stage_parent / output.name
    stage.mkdir()
    try:
        files = [item for item in items if not item.get("IsDir")]
        copy_args = ["copy", args.remote, str(stage), "--create-empty-src-dirs", *common]
        if args.documents_only:
            files_from = stage_parent / "files-from.txt"
            files_from.write_text("".join(f"{item['Path']}\n" for item in files), encoding="utf-8")
            copy_args += ["--files-from-raw", str(files_from)]
        run_rclone(copy_args)
        id_to_path: dict[str, Path] = {}
        for item in files:
            local = stage / PurePosixPath(item["Path"])
            if local.exists() and item.get("ID"):
                id_to_path[item["ID"]] = local

        unresolved: list[dict] = []
        for item in files:
            local = stage / PurePosixPath(item["Path"])
            if local.suffix.lower() != ".md" or not local.exists():
                continue
            rewrite_markdown(local, id_to_path, unresolved)
            if not args.no_frontmatter:
                add_frontmatter(local, item)

        folders = {item["Path"]: item for item in items if item.get("IsDir")}
        all_dirs = [stage, *(p for p in stage.rglob("*") if p.is_dir())]
        for folder in sorted(all_dirs, key=lambda p: len(p.parts), reverse=True):
            if META_DIR in folder.parts:
                continue
            rel = folder.relative_to(stage).as_posix()
            (folder / "_index.md").write_text(index_body(folder, stage, folders.get(rel)), encoding="utf-8")

        meta = stage / META_DIR
        meta.mkdir()
        inventory = [{**item, "LocalPath": item.get("Path")} for item in items]
        (meta / "drive-index.json").write_text(json.dumps(inventory, indent=2, ensure_ascii=False) + "\n")
        (meta / "unresolved-links.json").write_text(json.dumps(unresolved, indent=2, ensure_ascii=False) + "\n")
        (meta / "managed.json").write_text(json.dumps({"tool": APP, "remote": args.remote}, indent=2) + "\n")

        backup = output.with_name(f".{output.name}.previous")
        if backup.exists():
            shutil.rmtree(backup)
        if output.exists():
            output.rename(backup)
        stage.rename(output)
        if backup.exists():
            shutil.rmtree(backup)
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)
    print(f"Exported {len(files)} files to {output}")
    print(f"Unresolved Google links: {len(unresolved)}")


if __name__ == "__main__":
    main()
