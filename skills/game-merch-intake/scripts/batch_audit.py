"""Read-only checks for merch_tools audit. Never merge or submit records."""
import csv
import json
import unicodedata
from collections import defaultdict
from PIL import Image
import re
from datetime import datetime


def norm(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def keys(item):
    if item.get("id"):
        yield "id", item["id"]
    if item.get("issuer") and item.get("sku"):
        yield "issuer+sku", (item["issuer"], item["sku"])
    for value in item.get("titles", {}).values():
        if value and norm(value):
            yield "title", norm(value)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_csv(path, header, rows):
    def safe(v):
        text = "" if v is None else str(v)
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
    with path.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(header.split(","))
        for row in rows:
            writer.writerow([safe(v) for v in row])


def audit(args, validate, local_file):
    root = args.dir.resolve()
    result = validate(root)
    if not result["ok"]:
        return result
    manifest, data = read(root / "manifest.json"), read(root / "items.json")
    source, period = data.get("source", {}), data.get("period", {})
    url = source.get("url") or manifest.get("source_url")
    errors, warnings = result["errors"], result["warnings"]
    if not url:
        warnings.append("Missing source URL")
    langs = [s.strip() for s in args.langs.split(",") if s.strip()]
    missing, matches, queue, shared, rows = [], [], [], [], []
    def check_lang(label, mapping):
        for lang in langs:
            if not (mapping.get(lang) or "").strip():
                missing.append([label, lang])
    check_lang("period.titles", period.get("titles", {}))
    if period.get("cover"):
        with Image.open(local_file(root, period["cover"])) as cover:
            cover.load()
    raw = {r["file"]: r for r in manifest["files"]}
    attachments = manifest["files"] + manifest.get("duplicates", [])
    expected = manifest.get("expected_count")
    if expected is None:
        warnings.append("Original attachment count unverified")
    elif sorted(r.get("index", 0) for r in attachments) != list(range(1, expected + 1)):
        errors.append("Attachment sequence mismatch")
    for r in manifest.get("duplicates", []):
        if r["duplicate_of"] not in raw or raw[r["duplicate_of"]]["sha256"] != r["sha256"]:
            errors.append("Invalid duplicate reference: " + r["original_name"])
    used = set()
    index = defaultdict(set)
    def remember(it, batch):
        for key in keys(it):
            index[key].add((batch, it["id"]))
    for n, path in enumerate(args.against, 1):
        for old in read(path)["items"]:
            remember(old, f"prior-{n}")
    for item in data["items"]:
        iid = item["id"]
        titles = item["titles"]
        check_lang(iid + ".titles", titles)
        title = titles.get(source.get("lang")) or next(v for v in titles.values() if v)
        candidates = defaultdict(set)
        for key in keys(item):
            for previous in index[key]:
                candidates[previous].add(key[0])
        for (batch, other), reasons in sorted(candidates.items()):
            matches.append([iid, batch, other, sorted(reasons)])
        remember(item, "current")
        images = item.get("images") or []
        main = next((im for im in images if im.get("role") == "main"), images[0] if images else {})
        for im in images:
            ref = im.get("source_raw") or im["file"]
            if ref not in raw:
                (errors if im.get("source_raw") or im.get("crop_box") else warnings).append(f"{iid}: untracked raw {ref}")
                continue
            used.add(ref)
            if im.get("crop_box") is not None:
                with Image.open(local_file(root, ref)) as original, Image.open(local_file(root, im["file"])) as crop:
                    frame = im.get("frame", 0)
                    if not 0 <= frame < getattr(original, "n_frames", 1):
                        errors.append(f"{iid}: invalid frame")
                        continue
                    original.seek(frame)
                    x, y, r, b = im["crop_box"]
                    if not (0 <= x < r <= original.width and 0 <= y < b <= original.height):
                        errors.append(f"{iid}: crop outside original")
                    elif crop.size != (r-x, b-y) or crop.convert("RGBA").tobytes() != original.crop((x,y,r,b)).convert("RGBA").tobytes():
                        errors.append(f"{iid}: crop differs from specified raw/frame/box")
        events = item.get("events") or []
        seen = set()
        sales = []
        for i, event in enumerate(events, 1):
            label = f"{iid}.events[{i}]"
            key = tuple(event.get(k) for k in ("type","region","period_id","channel","date","end","variant","unit"))
            if key in seen:
                warnings.append(label + ": possible repeated event")
            seen.add(key)
            for k in ("date","end"):
                value = event.get(k)
                if not value:
                    continue
                try:
                    if re.fullmatch(r"[0-9]{4}(-[0-9]{2})?", value):
                        datetime.strptime(value, "%Y-%m" if "-" in value else "%Y")
                    else:
                        datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    errors.append(f"{label}: invalid {k} {value}")
            for p in event.get("prices") or []:
                if not re.fullmatch("[A-Z]{3}", p.get("currency","")) or not p.get("unit") or p.get("amount") is None:
                    errors.append(label + ": incomplete batch price")
            if event.get("channel") or event.get("note"):
                check_lang(label, event.get("labels", {}))
            if not event.get("source_url"):
                warnings.append(label + ": missing event source")
            if event.get("image_file") and not local_file(root, event["image_file"]).is_file():
                errors.append(label + ": missing event image")
            if event.get("type") in {"sale", "preorder", "resale", "onsite", "online", "restock"}:
                sales.append(event)
                if not event.get("date"):
                    warnings.append(label + ": sale date unknown")
                if not (event.get("region") and event.get("period_id")):
                    warnings.append(label + ": incomplete regional attribution")
                if event["type"] == "resale" and not event.get("image_file"):
                    warnings.append(label + ": check resale image")
        prices = item.get("prices") or []
        if item.get("price_status") == "confirmed" and not prices:
            errors.append(f"{iid}: confirmed price absent")
        if item.get("price_status") == "not_sold_separately" and prices:
            warnings.append(f"{iid}: check threshold versus selling price")
        issues = item.get("review_types") or []
        if not isinstance(issues, list):
            raise ValueError(f"{iid}: review_types must be a list")
        pending = bool(item.get("needs_review") or issues)
        if pending:
            row = [iid, title, "|".join(issues) or "未分类", item.get("review_note"), "|".join(item.get("candidates", [])), main.get("file"), main.get("source_url") or url]
            queue.append(row)
            if set(issues) == {"角色待核"} and main.get("file") and item.get("review_note"):
                shared.append(row)
        sale = sales[0] if len(sales) == 1 else {}
        chars = "|".join(c.get("zh") or c.get("name") or "" for c in item.get("characters", []))
        rows.append([iid,item.get("type"),item.get("category"),title,*[titles.get(k) for k in ("zh-CN","en","ja","ko")],
                     "|".join(item.get("regions", [])), *["|".join(str(p.get(k,"")) for p in prices) for k in ("amount","currency","unit")],
                     item.get("price_status"),chars,sale.get("date"),sale.get("end"),main.get("file"),url,pending])
    for name, r in raw.items():
        if not r.get("role"):
            warnings.append(f"{name}: unclassified attachment")
        if r.get("role") in {"product_sheet","bonus","photo"} and name not in used and not r.get("note"):
            warnings.append(f"{name}: no product association or explanation")
    result.update(ok=not errors, possible_matches=matches, missing_translations=missing,
                  pending=len(queue), role_only_candidates=len(shared), attachment_rows=len(attachments))
    if args.export and not errors:
        out = args.export
        out.mkdir(parents=True, exist_ok=False)
        write_csv(out / "items.csv","id,type,category,title_source,title_zh,title_en,title_ja,title_ko,regions,price,currency,unit,price_status,characters,sale_start,sale_end,crop_file,source_url,needs_review",rows)
        header = "item_id,title,issue_type,question,candidates,image_file,source_url"
        write_csv(out / "review_queue.csv",header,queue)
        write_csv(out / "role_only.csv",header,shared)
        (out / "audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),encoding="utf8")
    return result
