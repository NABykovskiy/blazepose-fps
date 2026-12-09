import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile

from PIL import Image, ImageDraw, ImageFont


GROUPS = [
    {
        "ids": ["U01", "U02"],
        "title": "U01 / U02 — удержание руки у груди",
        "question": "U01: видно ли ЛЕВОЕ запястье? U02: пересекает ли ПРАВОЕ запястье уровень ПРАВОГО плеча снизу вверх?",
        "preview_frames": [790, 808, 832, 856, 880, 904, 928, 948, 954, 961, 969, 975],
    },
    {
        "ids": ["U03"],
        "title": "U03 — движение левой руки поперёк корпуса",
        "question": "Пересекает ли ЛЕВОЕ запястье уровень ЛЕВОГО плеча снизу вверх?",
    },
    {
        "ids": ["U04", "U05"],
        "title": "U04 / U05 — поворот корпуса",
        "question": "Проверьте руки отдельно: U04 — ЛЕВАЯ, U05 — ПРАВАЯ. Видно ли пересечение уровня своего плеча снизу вверх?",
    },
    {
        "ids": ["U06"],
        "title": "U06 — правая рука у шеи",
        "question": "Опускается ли ПРАВОЕ запястье ниже ПРАВОГО плеча перед новым подъёмом?",
    },
    {
        "ids": ["U07"],
        "title": "U07 — левая рука при повороте",
        "question": "Можно ли проследить ЛЕВОЕ запястье за корпусом и определить его высоту относительно ЛЕВОГО плеча?",
    },
    {
        "ids": ["U08"],
        "title": "U08 — левая рука при наклоне",
        "question": "Можно ли увидеть ЛЕВОЕ запястье за корпусом? Не подменяйте его видимой правой рукой у колена.",
    },
]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def add_banner(path, title, lines, fonts):
    with Image.open(path) as original:
        original.load()
        wrapped = [(title, fonts[0])]
        for text in lines:
            current = ""
            for word in text.split():
                candidate = f"{current} {word}".strip()
                if current and fonts[1].getlength(candidate) > original.width - 40:
                    wrapped.append((current, fonts[1]))
                    current = word
                else:
                    current = candidate
            wrapped.append((current, fonts[1]))
        height = 24 + sum(font.size + 10 for _, font in wrapped)
        output = Image.new("RGB", (original.width, original.height + height), "#17202a")
        output.paste(original, (0, height))
        draw = ImageDraw.Draw(output)
        y = 12
        for text, font in wrapped:
            draw.text((20, y), text, font=font, fill="white")
            y += font.size + 10
    output.save(path)


def main():
    parser = argparse.ArgumentParser(description="Prepare local source-only uncertainty review sheets.")
    parser.add_argument("video", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    labels_path = root / "annotations/jazz_d01_ai_v1.json"
    labels = json.loads(labels_path.read_text(encoding="utf-8"))
    if digest(args.video) != labels["source"]["sha256"]:
        raise ValueError("Source video hash mismatch")
    archive = args.output_dir.with_suffix(".zip")
    if args.output_dir.exists() or archive.exists():
        parser.error("Review output already exists; refusing to overwrite")
    fonts = (ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 30),
             ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 23))
    windows = {row["id"]: row for row in labels["uncertain_windows"]}
    rate = Fraction(labels["source"]["frame_rate"])
    args.output_dir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "status": "source_frames_for_human_review_no_decisions_recorded",
        "source_filename": args.video.name,
        "source_sha256": labels["source"]["sha256"],
        "annotation_sha256": digest(labels_path),
        "preparation_script_sha256": digest(Path(__file__)),
        "source_frame_rate": str(rate),
        "frame_indices_zero_based": True,
        "side_convention": "anatomical_sides_of_performer",
        "pose_predictions_used": False,
        "source_images_local_only": True,
        "groups": [],
    }
    for group in GROUPS:
        records = [windows[identifier] for identifier in group["ids"]]
        first = min(row["start_frame"] for row in records) - 6
        last = max(row["end_frame"] for row in records) + 6
        stem = "_".join(group["ids"])
        full_dir = args.output_dir / (stem + "_all_frames")
        preview = args.output_dir / (stem + "_preview.png")
        frames = group.get("preview_frames") or sorted({round(first + (last - first) * n / 11) for n in range(12)})
        base = [sys.executable, str(Path(__file__).with_name('export_review.py')), str(args.video),
                "--crop", "550", "180", "850", "750"]
        subprocess.run(base + ["--range", str(first), str(last), "--output-dir", str(full_dir),
                               "--per-sheet", "24", "--columns", "4", "--tile-width", "400"], check=True)
        subprocess.run(base + ["--frames", *map(str, frames), "--output", str(preview),
                               "--columns", "3", "--tile-width", "450"], check=True)
        bounds = "; ".join(f'{r["id"]}: кадры {r["start_frame"]}–{r["end_frame"]}, '
                           f'{float(Fraction(r["start_frame"]) / rate):.3f}–'
                           f'{float(Fraction(r["end_frame"]) / rate):.3f} с' for r in records)
        common = [bounds, group["question"],
                  "Стороны — у исполнителя, не на экране. Читать слева направо, затем следующую строку."]
        add_banner(preview, group["title"], common + [
            "ОБЗОР: выбранные кадры с пропусками. Для точного решения откройте полную серию из архива."], fonts)
        for path in sorted(full_dir.glob("sheet_*.png")):
            add_banner(path, group["title"], common + [
                "ПОЛНАЯ СЕРИЯ: шаг 1 кадр; по 6 кадров контекста до и после спорного интервала."], fonts)
        manifest["groups"].append({
            "ids": group["ids"], "question_ru": group["question"], "preview": preview.name,
            "preview_frames": frames, "preview_has_temporal_gaps": True,
            "full_frames_manifest": (full_dir / "index.json").relative_to(args.output_dir).as_posix(),
            "full_first_frame": first, "full_last_frame": last,
        })
    manifest["files"] = [{"path": p.relative_to(args.output_dir).as_posix(), "sha256": digest(p)}
                         for p in sorted(args.output_dir.rglob("*")) if p.is_file()]
    (args.output_dir / "review_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(args.output_dir.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(args.output_dir))
    with zipfile.ZipFile(archive) as bundle:
        if bundle.testzip() is not None:
            raise ValueError("Archive integrity check failed")
    print(json.dumps({"previews": len(GROUPS), "archive": str(archive),
                      "archive_bytes": archive.stat().st_size}, ensure_ascii=False))


if __name__ == "__main__":
    main()
