#!/usr/bin/env python3
"""Restore binary assets (images, audio) from the base64 copies stored in this repo.

The binary files were committed as base64 text. Run this once after cloning:

    python3 scripts/restore-binary-assets.py

Each `file.ext.b64` is decoded back to `file.ext`. Large files are stored in
parts (`file.ext.b64.part01`, `file.ext.b64.part02`, ...) and are joined first.
Existing files are left alone unless --force is given.
"""
import argparse
import base64
import glob
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="overwrite files that already exist")
    args = ap.parse_args()
    sources = {}
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
        for name in files:
            p = os.path.join(root, name)
            if name.endswith(".b64"):
                sources.setdefault(p[:-4], []).append(p)
            elif ".b64.part" in name:
                base = p[: p.index(".b64.part")]
                sources.setdefault(base, []).append(p)
    restored = skipped = 0
    for dst, parts in sorted(sources.items()):
        if os.path.exists(dst) and not args.force:
            skipped += 1
            continue
        text = ""
        for p in sorted(parts):
            with open(p) as fh:
                text += fh.read()
        with open(dst, "wb") as fh:
            fh.write(base64.b64decode(text))
        restored += 1
    print(f"Restored {restored} file(s); skipped {skipped} already present.")


if __name__ == "__main__":
    main()
