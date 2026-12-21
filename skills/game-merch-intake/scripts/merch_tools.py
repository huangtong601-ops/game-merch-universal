"""Standalone, platform-agnostic CLI helper for Game merchandise material processing.

Dependencies: Python 3.10+ standard library + Pillow (`pip install pillow`).
Zero hardcoding to any specific platform (Weibo, etc.) or local project structure.

Subcommands:
  stage     Decode, SHA-256 deduplicate, and archive raw media files into `<output>/raw/`
            and write `<output>/manifest.json`.
  grid      Losslessly stitch visually verified contiguous tiles into a single PNG cover.
  crop      Losslessly crop a product block by pixel coordinates [x1, y1, x2, y2].
  audit     Check batch coverage, compare earlier items, optionally export review tables.
  validate  Validate `<dir>/manifest.json`, `<dir>/items.json`, referenced crops/raw files,
            currency codes, and `<dir>/review_queue.csv`.
"""
import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "s", "t", "spm_id_from", "vd_source", "share_source", "share_medium",
    "fbclid", "gclid", "igsh", "ref",
}
VALID_ITEM_TYPES = {
    "merch", "bonus", "figure", "giftbox", "prize", "publication", "concert_ticket_bonus",
}
VALID_PRICE_STATUS = {"confirmed", "not_sold_separately", "tba", "unknown"}


def canonical_url(url: str) -> str:
    if not url:
        return ""
    u = urlparse(url.strip())
    if not u.scheme:
        return url.strip()
    qs = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k.lower() not in TRACKING_PARAMS]
    return urlunparse((u.scheme, u.netloc, u.path, u.params, urlencode(qs), ""))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def local_file(root, name):
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError(f"Expected relative file path: {name}")
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Path outside batch: {name}")
    return path


def cmd_stage(input_dir: Path, output_dir: Path, platform: str, source_url: str, lang: str, in_place: bool, expected=None):
    from PIL import Image

    if not input_dir.is_dir():
        raise ValueError(f"Input directory does not exist: {input_dir}")

    if in_place and input_dir != output_dir:
        raise ValueError("--in-place requires the same input and output directory")
    if expected is not None and expected < 1:
        raise ValueError("--expected must be positive")
    if (output_dir / "manifest.json").exists():
        raise ValueError("Manifest already exists. Use audit or stage in a new directory.")
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = input_dir if in_place else (output_dir / "raw")
    raw_dir.mkdir(parents=True, exist_ok=True)

    candidates = sorted(
        (p for p in input_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
        key=lambda x: [int(v) if v.isdigit() else v for v in re.split(r"([0-9]+)", x.name.casefold())],
    )
    if not candidates:
        raise ValueError(f"No supported image files found in: {input_dir}")

    seen_sha: dict[str, str] = {}
    records = []
    duplicates = []

    if expected is not None:
        numbers = [int(p.stem) if p.stem.isdecimal() else 0 for p in candidates]
        if numbers != list(range(1, expected + 1)):
            missing = sorted(set(range(1, expected + 1)) - set(numbers))
            raise ValueError(f"Expected numbered stems 1..{expected} exactly once. Missing {missing}, got {numbers}")
    for seq, src in enumerate(candidates, 1):
        digest = sha256_file(src)
        if digest in seen_sha:
            duplicates.append({"index": seq, "original_name": src.name, "duplicate_of": seen_sha[digest], "sha256": digest})
            continue

        with Image.open(src) as im:
            im.load()
            width, height = im.size
            fmt = im.format or src.suffix.lstrip(".").upper()
            frames = getattr(im, "n_frames", 1)

            for i in range(1, frames):
                im.seek(i)
                im.load()
        if in_place:
            stored_rel = src.name
        else:
            target = raw_dir / f"{seq:02d}{src.suffix.lower()}"
            if src.resolve() != target.resolve():
                if target.exists():
                    if sha256_file(target) != digest:
                        raise ValueError(f"Conflicting existing raw: {target}")
                else:
                    with src.open("rb") as reader, target.open("xb") as writer:
                        shutil.copyfileobj(reader, writer)
            stored_rel = f"raw/{target.name}"

        seen_sha[digest] = stored_rel
        records.append({
            "index": seq,
            "file": stored_rel,
            "original_name": src.name,
            "format": fmt,
            "width": width,
            "height": height,
            "frames": frames,
            "bytes": src.stat().st_size,
            "sha256": digest,
            "role": "",
            "note": "",
        })

    manifest = {
        "schema": "game-merch-manifest/1",
        "platform": platform,
        "source_url": canonical_url(source_url),
        "raw_source_url": source_url,
        "source_lang": lang,
        "staged_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "expected_count": expected,
        "attachment_count": len(candidates),
        "image_count": len(records),
        "duplicate_count": len(duplicates),
        "files": records,
        "duplicates": duplicates,
    }
    manifest_path = output_dir / "manifest.json"
    with manifest_path.open("x", encoding="utf-8") as out:
        json.dump(manifest, out, ensure_ascii=False, indent=2)
    return {
        "manifest": str(manifest_path),
        "staged_images": len(records),
        "duplicates_skipped": len(duplicates),
    }


def cmd_grid(columns: int, tiles: list[Path], output: Path, overwrite: bool):
    from PIL import Image

    if columns < 1 or not tiles:
        raise ValueError("columns must be >= 1 and at least one tile path is required")
    if output.exists() and not overwrite:
        raise ValueError(f"Output already exists (pass --overwrite to replace): {output}")

    if len(tiles) % columns:
        raise ValueError("Incomplete grid row")
    images = []
    try:
        for p in tiles:
            im = Image.open(p)
            im.load()
            images.append(im.convert("RGBA"))
        rows = [images[i:i + columns] for i in range(0, len(images), columns)]
        row_widths = [sum(im.width for im in row) for row in rows]
        row_heights = [max(im.height for im in row) for row in rows]
        canvas = Image.new("RGBA", (max(row_widths), sum(row_heights)), (255, 255, 255, 0))
        y = 0
        for row, rh in zip(rows, row_heights):
            x = 0
            for im in row:
                canvas.paste(im, (x, y))
                x += im.width
            y += rh
        output.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(output, format="PNG")
        return {"output": str(output), "size": list(canvas.size), "tiles": len(images)}
    finally:
        for im in images:
            im.close()


def cmd_crop(image_path: Path, box: list[int], output: Path, frame: int, overwrite: bool):
    from PIL import Image

    if len(box) != 4:
        raise ValueError("--box requires 4 integers: x1 y1 x2 y2")
    x1, y1, x2, y2 = box
    if output.exists() and not overwrite:
        raise ValueError(f"Output already exists (pass --overwrite to replace): {output}")

    with Image.open(image_path) as im:
        if not 0 <= frame < getattr(im, "n_frames", 1):
            raise ValueError("Frame index outside image")
        if frame > 0:
            im.seek(frame)
        im.load()
        w, h = im.size
        if not (0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h):
            raise ValueError(f"Crop box {box} out of image bounds ({w}x{h})")
        cropped = im.crop((x1, y1, x2, y2))
        output.parent.mkdir(parents=True, exist_ok=True)
        fmt = "PNG" if output.suffix.lower() == ".png" else None
        cropped.save(output, format=fmt)
        return {
            "output": str(output),
            "source": str(image_path),
            "frame": frame,
            "crop_box": [x1, y1, x2, y2],
            "size": list(cropped.size),
        }


def cmd_validate(target_dir: Path):
    from PIL import Image

    errors = []
    warnings = []

    manifest_path = target_dir / "manifest.json"
    items_path = target_dir / "items.json"
    review_path = target_dir / "review_queue.csv"

    if not manifest_path.is_file():
        errors.append("Missing manifest.json")
    else:
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        for rec in m.get("files", []):
            fp = local_file(target_dir, rec.get("file"))
            if not fp.is_file():
                errors.append(f"Manifest raw file missing: {rec.get('file')}")

            elif rec.get("sha256") != sha256_file(fp):
                errors.append(f"Raw checksum mismatch: {fp.name}")

    item_count = 0
    crop_checked = 0
    if not items_path.is_file():
        errors.append("Missing items.json")
    else:
        data = json.loads(items_path.read_text(encoding="utf-8"))
        items = data.get("items")
        if not isinstance(items, list):
            errors.append("items.json must contain an 'items' list")
            items = []
        item_count = len(items)
        seen_ids = set()
        for idx, it in enumerate(items, 1):
            iid = it.get("id")
            if not iid:
                errors.append(f"Item #{idx} missing 'id'")
            elif iid in seen_ids:
                errors.append(f"Duplicate item id: {iid}")
            seen_ids.add(iid)

            if it.get("type") not in VALID_ITEM_TYPES:
                warnings.append(f"{iid}: non-standard type {it.get('type')!r}")
            if not isinstance(it.get("titles"), dict) or not any(str(v).strip() for v in it["titles"].values()):
                errors.append(f"{iid}: 'titles' must contain at least one non-empty language title")
            ps = it.get("price_status")
            if ps and ps not in VALID_PRICE_STATUS:
                warnings.append(f"{iid}: non-standard price_status {ps!r}")
            for pr in it.get("prices") or []:
                cur = pr.get("currency", "")
                if not re.fullmatch(r"[A-Z]{3}", str(cur)):
                    errors.append(f"{iid}: invalid ISO-4217 currency {cur!r}")
            imgs = it.get("images") or []
            if not imgs:
                warnings.append(f"{iid}: has no images listed")
            for im_rec in imgs:
                rel = im_rec.get("file", "")
                fp = local_file(target_dir, rel)
                if not rel or not fp.is_file():
                    errors.append(f"{iid}: referenced image missing: {rel}")
                    continue
                try:
                    with Image.open(fp) as img:
                        img.verify()
                    crop_checked += 1
                except Exception as exc:
                    errors.append(f"{iid}: unreadable image {rel}: {exc}")

    review_rows = 0
    if review_path.is_file():
        with review_path.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
            review_rows = len(rows)
            for r in rows:
                img_rel = (r.get("image_file") or "").strip()
                if img_rel and not local_file(target_dir, img_rel).is_file():
                    errors.append(f"review_queue.csv missing image_file: {img_rel}")

    return {
        "dir": ".",
        "items": item_count,
        "images_verified": crop_checked,
        "review_queue_rows": review_rows,
        "warnings": warnings,
        "errors": errors,
        "ok": len(errors) == 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    st = sub.add_parser("stage", help="Decode, SHA-256 deduplicate, and archive raw media files")
    st.add_argument("--input", required=True, type=Path, help="Input directory containing downloaded/local images")
    st.add_argument("--output", required=True, type=Path, help="Batch output directory")
    st.add_argument("--platform", default="local", help="Source platform slug (e.g. x, official-shop-jp, publisher, gsc, bilibili, local)")
    st.add_argument("--source-url", default="", help="Canonical or raw official source URL")
    st.add_argument("--lang", default="unknown", help="Primary source language (e.g. ja, en, ko, zh-TW, zh-CN)")
    st.add_argument("--expected", type=int, help="Verify exact original numeric filenames 1..N, including duplicate attachments")
    st.add_argument("--in-place", action="store_true", help="Do not copy images into raw/; index files in place")

    gr = sub.add_parser("grid", help="Losslessly stitch contiguous image tiles into a PNG cover")
    gr.add_argument("--columns", required=True, type=int)
    gr.add_argument("--output", required=True, type=Path)
    gr.add_argument("--overwrite", action="store_true")
    gr.add_argument("tiles", nargs="+", type=Path)

    cr = sub.add_parser("crop", help="Losslessly crop a single product block by [x1 y1 x2 y2]")
    cr.add_argument("--image", required=True, type=Path)
    cr.add_argument("--box", required=True, nargs=4, type=int, metavar=("X1", "Y1", "X2", "Y2"))
    cr.add_argument("--output", required=True, type=Path)
    cr.add_argument("--frame", type=int, default=0, help="Frame index for animated GIF/WebP (default: 0)")
    cr.add_argument("--overwrite", action="store_true")

    vl = sub.add_parser("validate", help="Validate manifest.json, items.json, crops, and review_queue.csv")
    vl.add_argument("--dir", required=True, type=Path, help="Batch output directory to validate")

    au = sub.add_parser("audit", help="Check coverage and compare prior batches without writing to a database")
    au.add_argument("--dir", required=True, type=Path)
    au.add_argument("--against", action="append", default=[], type=Path, help="Prior items.json (repeatable)")
    au.add_argument("--langs", default="", help="Comma-separated target title and timeline locales")
    au.add_argument("--export", type=Path, help="New directory for CSVs and audit.json")

    args = parser.parse_args()
    try:
        if args.command == "stage":
            res = cmd_stage(args.input.resolve(), args.output.resolve(), args.platform, args.source_url, args.lang, args.in_place, args.expected)
        elif args.command == "audit":
            from batch_audit import audit
            res = audit(args, cmd_validate, local_file)
        elif args.command == "grid":
            res = cmd_grid(args.columns, args.tiles, args.output, args.overwrite)
        elif args.command == "crop":
            res = cmd_crop(args.image, args.box, args.output, args.frame, args.overwrite)
        else:
            res = cmd_validate(args.dir.resolve())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, EOFError) as exc:
        parser.exit(1, f"Error: {exc}\n")

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
