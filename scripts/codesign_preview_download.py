#!/usr/bin/env python3
"""Codesign preview downloader (Step 1 helper)."""
import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from codesign_utils import (
    download_preview_with_fallback,
    eprint,
    find_project_root,
    guess_ext,
    http_get_json,
    is_ascii,
    load_token,
    parse_ids_from_url,
    preview_url_from_info,
    slugify,
)


def main():
    parser = argparse.ArgumentParser(description="Download Codesign preview image")
    parser.add_argument("source", nargs="?", help="Inspect URL (…/app/design/<design>/<screen>/inspect)")
    parser.add_argument("--design-id", help="Design ID (if not using URL)")
    parser.add_argument("--screen-id", help="Screen ID (if not using URL)")
    parser.add_argument("--preview-url", help="Direct preview URL (skip API lookup)")
    parser.add_argument("--token", help="Bearer token (or env CODESIGN_TOKEN)")
    parser.add_argument(
        "--token-file",
        help="Read token from file (default: <project>/.codesign_token or <project>/designs/.codesign_token)",
    )
    parser.add_argument("--team-id", help="Team ID header (or env CODESIGN_TEAM_ID)")
    parser.add_argument("--out-dir", default=None, help="Output directory (default: <project>/designs)")
    parser.add_argument("--project-root", default=None, help="Project root for output path")
    parser.add_argument("--filename", help="Custom filename (optional)")
    args = parser.parse_args()

    project_root = (
        Path(args.project_root).expanduser().resolve()
        if args.project_root
        else find_project_root(Path.cwd())
    )

    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else (project_root / "designs")
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.preview_url:
        preview_url = args.preview_url
        filename = args.filename
        if not filename:
            filename = Path(urlparse(preview_url).path).name or "preview.png"
        out_path = out_dir / filename
        print(f"Downloading preview: {preview_url}")
        used_url = download_preview_with_fallback(preview_url, out_path)
        if used_url != preview_url:
            print(f"Compressed preview used: {used_url}")
        print(f"Saved preview: {out_path}")
        return

    design_id = args.design_id
    screen_id = args.screen_id
    if not (design_id and screen_id):
        if not args.source:
            eprint("ERROR: provide inspect URL or --design-id/--screen-id")
            sys.exit(2)
        design_id, screen_id = parse_ids_from_url(args.source)
        if not (design_id and screen_id):
            eprint("ERROR: cannot parse design_id/screen_id from URL")
            sys.exit(2)

    token = load_token(project_root, args.token, args.token_file)
    if not token:
        eprint("ERROR: missing token. Set CODESIGN_TOKEN/--token or create .codesign_token")
        sys.exit(2)

    team_id = args.team_id or os.environ.get("CODESIGN_TEAM_ID")
    if team_id and not str(team_id).isdigit():
        eprint("WARN: CODESIGN_TEAM_ID is not numeric, ignoring")
        team_id = None

    token = token.strip()
    auth_header = token if token.lower().startswith("bearer ") else f"Bearer {token}"
    headers = {
        "accept": "application/json, text/plain, */*",
        "authorization": auth_header,
        "x-source": "web",
    }
    if team_id:
        headers["x-team-id"] = team_id

    screen_url = f"https://codesign.qq.com/api/designs/{design_id}/screens/{screen_id}"
    info = http_get_json(screen_url, headers=headers)

    preview_url = preview_url_from_info(info)
    if not preview_url:
        eprint("ERROR: preview_url not found in API response")
        sys.exit(2)

    name = info.get("name") or "screen"
    object_id = info.get("object_id") or "unknown"
    if not is_ascii(name):
        safe_name = "screen"
    else:
        safe_name = slugify(name)
    if not safe_name:
        safe_name = "screen"

    preview_ext = guess_ext(preview_url)
    filename = args.filename or f"{safe_name}.{object_id}.preview{preview_ext}"
    out_path = out_dir / filename

    print(f"Downloading preview: {preview_url}")
    used_url = download_preview_with_fallback(preview_url, out_path)
    if used_url != preview_url:
        print(f"Compressed preview used: {used_url}")
    print(f"Saved preview: {out_path}")


if __name__ == "__main__":
    main()
