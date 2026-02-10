#!/usr/bin/env python3
"""
Slice a long preview image into overlapping segments for Divide-and-Conquer AI recognition.
Requires Pillow (PIL).
"""
import argparse
import json
import sys
import os
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    print("❌ Error: Pillow is required. Please install it: pip install Pillow", file=sys.stderr)
    sys.exit(1)

def main():
    parser = argparse.ArgumentParser(description="Slice preview image")
    parser.add_argument("image_path", help="Path to the source preview image")
    parser.add_argument("--out-dir", default=None, help="Directory to save slices (default: same as image)")
    parser.add_argument("--max-height", type=int, default=2000, help="Maximum height of a slice")
    parser.add_argument("--overlap", type=int, default=400, help="Overlap between slices")
    args = parser.parse_args()

    img_path = Path(args.image_path)
    if not img_path.exists():
        print(f"❌ Image not found: {img_path}", file=sys.stderr)
        sys.exit(1)

    try:
        im = Image.open(img_path)
    except Exception as e:
        print(f"❌ Failed to open image: {e}", file=sys.stderr)
        sys.exit(1)

    width, height = im.size
    
    # If image is short enough, don't slice
    if height <= args.max_height:
        print(f"ℹ️ Image height ({height}px) is within limit ({args.max_height}px). No slicing needed.")
        # Create a dummy slices.json for consistency
        out_dir = Path(args.out_dir) if args.out_dir else img_path.parent
        meta = {
            "original_width": width,
            "original_height": height,
            "slices": [
                {
                    "index": 0,
                    "path": str(img_path.name),
                    "y_offset": 0,
                    "height": height,
                    "is_full": True
                }
            ]
        }
        meta_path = out_dir / f"{img_path.stem}.slices.json"
        meta_path.write_text(json.dumps(meta, indent=2))
        return

    out_dir = Path(args.out_dir) if args.out_dir else img_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    
    slices = []
    y = 0
    idx = 0
    
    while y < height:
        # Calculate slice crop
        h = min(args.max_height, height - y)
        box = (0, y, width, y + h)
        
        # Crop and save
        slice_im = im.crop(box)
        slice_filename = f"{img_path.stem}_slice_{idx}{img_path.suffix}"
        slice_path = out_dir / slice_filename
        slice_im.save(slice_path)
        
        slices.append({
            "index": idx,
            "path": slice_filename,
            "y_offset": y,
            "height": h,
            "is_full": False
        })
        
        print(f"✅ Saved slice {idx}: {slice_path} (Y={y}, H={h})")
        
        # Advance Y
        # If this was the last slice, break
        if y + h >= height:
            break
            
        # Move forward by (height - overlap)
        y += (args.max_height - args.overlap)
        idx += 1

    # Save metadata
    meta = {
        "original_width": width,
        "original_height": height,
        "overlap": args.overlap,
        "slices": slices
    }
    meta_path = out_dir / f"{img_path.stem}.slices.json"
    meta_path.write_text(json.dumps(meta, indent=2))
    print(f"💾 Saved slice metadata: {meta_path}")

if __name__ == "__main__":
    main()
