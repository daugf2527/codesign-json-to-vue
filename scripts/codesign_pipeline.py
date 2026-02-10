#!/usr/bin/env python3
"""Codesign pipeline: download preview + simplify JSON (Step 1-2 only)."""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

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
    parser = argparse.ArgumentParser(
        description="Codesign pipeline: download preview + simplify JSON (Step 1-2 only)"
    )
    parser.add_argument("source", nargs="?", help="Inspect URL (…/app/design/<design>/<screen>/inspect)")
    parser.add_argument("--design-id", help="Design ID (if not using URL)")
    parser.add_argument("--screen-id", help="Screen ID (if not using URL)")
    parser.add_argument("--token", help="Bearer token (or env CODESIGN_TOKEN)")
    parser.add_argument(
        "--token-file",
        help="Read token from file (default: <project>/.codesign_token or <project>/designs/.codesign_token)",
    )
    parser.add_argument("--team-id", help="Team ID header (or env CODESIGN_TEAM_ID)")
    parser.add_argument("--out-dir", default=None, help="Output directory (default: <project>/designs)")
    parser.add_argument("--project-root", default=None, help="Project root for simplify script")
    parser.add_argument("--simplify-script", default=None, help="Path to simplify-design.py")
    parser.add_argument(
        "--skip-step3",
        action="store_true",
        help="(Deprecated) No-op. Step 3 is disabled by default in the block-first flow.",
    )

    parser.add_argument(
        "--legacy-step3",
        action="store_true",
        help="(Legacy) Run auto Step 3 artifacts (NOT block-first; outputs are non-compliant).",
    )
    args = parser.parse_args()

    project_root = (
        Path(args.project_root).expanduser().resolve()
        if args.project_root
        else find_project_root(Path.cwd())
    )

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

    meta_path = info.get("meta_path")
    if not meta_path and not info.get("meta_url"):
        eprint("ERROR: missing meta_path in API response")
        sys.exit(2)

    cdn_host = info.get("cdn_host") or "https://cdn4.codesign.qq.com"
    if meta_path and not meta_path.startswith("/"):
        meta_path = "/" + meta_path
    meta_url = info.get("meta_url") or (cdn_host.rstrip("/") + (meta_path or ""))

    name = info.get("name") or "screen"
    object_id = info.get("object_id") or "unknown"
    if not is_ascii(name):
        safe_name = "screen"
    else:
        safe_name = slugify(name)
    if not safe_name:
        safe_name = "screen"

    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else (project_root / "designs")
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_path = out_dir / f"{safe_name}.{object_id}.json"
    lite_path = out_dir / f"{safe_name}.{object_id}.lite.json"
    style_path = out_dir / f"{safe_name}.{object_id}.style.json"

    preview_url = preview_url_from_info(info)
    if preview_url:
        preview_ext = guess_ext(preview_url)
        preview_path = out_dir / f"{safe_name}.{object_id}.preview{preview_ext}"
        try:
            print(f"Downloading preview: {preview_url}")
            used_url = download_preview_with_fallback(preview_url, preview_path)
            if used_url != preview_url:
                print(f"Compressed preview used: {used_url}")
            print(f"Saved preview: {preview_path}")
        except Exception as exc:
            eprint(f"WARN: failed to download preview: {exc}")
    else:
        eprint("WARN: preview not found in API response")

    print(f"Downloading meta: {meta_url}")
    meta = http_get_json(meta_url)
    raw_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved raw JSON: {raw_path}")

    if args.simplify_script:
        simplify_script = Path(args.simplify_script).expanduser().resolve()
    else:
        simplify_script = Path(__file__).with_name("simplify-design.py")
        if not simplify_script.exists():
            simplify_script = project_root / "scripts" / "simplify-design.py"
    if not simplify_script.exists():
        eprint(f"ERROR: simplify script not found: {simplify_script}")
        sys.exit(2)

    print("Simplifying to lite.json + style.json...")
    simplify_cmd = [sys.executable, str(simplify_script), str(raw_path)]
    subprocess.run(simplify_cmd, check=True)
    print(f"Saved lite JSON: {lite_path}")
    print(f"Saved style JSON: {style_path}")

    print("Step 1-2 complete. Next: Step 3.0 Global Block Coarse Cut (Blocks only).")
    print("Note: Do not run search-region until blocks are defined.")

    if args.skip_step3:
        eprint("WARN: --skip-step3 is deprecated; Step 3 is disabled by default.")
    if not args.legacy_step3:
        return

    eprint("WARN: Running legacy auto Step 3 (NOT block-first). Outputs are non-compliant.")

    try:
        lite = json.loads(lite_path.read_text(encoding="utf-8"))
    except Exception as exc:
        eprint(f"WARN: failed to load lite.json for Step 3: {exc}")
        return

    search_script = Path(__file__).with_name("search-region.py")
    if not search_script.exists():
        eprint(f"WARN: search-region.py not found: {search_script}")
        return

    def is_title(text: str) -> bool:
        stripped = re.sub(r"[0-9\\s\\-_.%/():（）]+", "", text)
        return len(stripped) > 1

    titles = []
    seen = set()
    for node in lite.get("nodes", []):
        txt = (node.get("txt") or "").strip()
        if not txt or not is_title(txt):
            continue
        if txt in seen:
            continue
        seen.add(txt)
        titles.append(txt)

    if not titles:
        eprint("WARN: no usable titles found for Step 3")
        return

    batch_path = out_dir / "batch-retrieve.sh"
    with batch_path.open("w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env bash\nset -euo pipefail\n")
        for title in titles:
            f.write(
                f"python3 {shlex.quote(str(search_script))} {shlex.quote(str(lite_path))} "
                f"--title={shlex.quote(title)}\n"
            )

    retrieval_path = out_dir / "retrieval-results.json"
    results = []
    for title in titles:
        cmd = [sys.executable, str(search_script), str(lite_path), f"--title={title}"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            eprint(f"WARN: search-region failed for title '{title}': {proc.stderr.strip()}")
            continue
        out = proc.stdout.strip()
        if not out:
            continue
        try:
            data = json.loads(out)
        except Exception as exc:
            eprint(f"WARN: cannot parse search-region output for '{title}': {exc}")
            continue
        results.append(data)

    retrieval_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved retrieval results: {retrieval_path}")

    try:
        style = json.loads(style_path.read_text(encoding="utf-8"))
    except Exception as exc:
        eprint(f"WARN: failed to load style.json for Step 3: {exc}")
        style = {}

    nodes = lite.get("nodes", [])
    style_map = style.get("styles", {})
    components = []
    for res in results:
        title = res.get("query", {}).get("title")
        candidates = res.get("candidates") or []
        if not title or not candidates:
            continue
        rect = candidates[0].get("containerRect")
        if not rect:
            continue
        title_node = next((n for n in nodes if n.get("txt") == title), None)
        title_style = style_map.get(title_node["id"]) if title_node else None
        components.append(
            {
                "name": title,
                "parent_block_id": None,
                "position": {"x": rect[0], "y": rect[1]},
                "size": {"width": rect[2], "height": rect[3]},
                "titleStyle": title_style,
                "quality": candidates[0].get("quality", {}).get("confidence"),
            }
        )

    manifest_path = out_dir / "component-manifest.json"
    manifest_path.write_text(json.dumps(components, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved component manifest: {manifest_path}")

    return


if __name__ == "__main__":
    main()
