import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageFont


def main():
    parser = argparse.ArgumentParser(description="Export local-only source frames without pose overlays.")
    parser.add_argument("video", type=Path)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--frames", type=int, nargs="+")
    selection.add_argument("--range", type=int, nargs=2, metavar=("FIRST", "LAST"))
    parser.add_argument("--step", type=int, default=1)
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--output", type=Path)
    destination.add_argument("--output-dir", type=Path)
    parser.add_argument("--per-sheet", type=int, default=60)
    parser.add_argument("--columns", type=int, default=6)
    parser.add_argument("--tile-width", type=int, default=250)
    parser.add_argument("--crop", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    args = parser.parse_args()
    if min(args.step, args.per_sheet, args.columns, args.tile_width) <= 0:
        parser.error("Step and layout sizes must be positive")
    indices = sorted(set(args.frames if args.frames is not None else
                         range(args.range[0], args.range[1] + 1, args.step)))
    if not indices or indices[0] < 0:
        parser.error("Frame indices must be nonnegative and the interval nonempty")
    if args.crop and (min(args.crop[:2]) < 0 or min(args.crop[2:]) <= 0):
        parser.error("Crop coordinates must be nonnegative and dimensions positive")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.output.exists():
            parser.error("Output already exists; refusing to overwrite")
        per_sheet = len(indices)
    else:
        args.output_dir.mkdir(parents=True, exist_ok=False)
        per_sheet = args.per_sheet
    selected = set(indices)
    tiles, records, sheets = [], [], []
    font = ImageFont.load_default(size=14)

    def save_sheet():
        sheet = Image.new("RGB", (tiles[0].width * args.columns,
                                  tiles[0].height * ((len(tiles) + args.columns - 1) // args.columns)), "black")
        for position, tile in enumerate(tiles):
            sheet.paste(tile, ((position % args.columns) * tile.width,
                              (position // args.columns) * tile.height))
        path = args.output or args.output_dir / f"sheet_{len(sheets):03d}.png"
        sheet.save(path)
        sheets.append({"file": path.name, "frames": records[-len(tiles):]})
        tiles.clear()

    with av.open(str(args.video)) as container:
        stream = container.streams.video[0]
        stream.codec_context.thread_count = 1
        origin = Fraction(stream.start_time or 0) * stream.time_base
        for index, frame in enumerate(container.decode(stream)):
            if index > indices[-1]:
                break
            if index not in selected:
                continue
            image = frame.to_image()
            if args.crop:
                x, y, width, height = args.crop
                if x + width > image.width or y + height > image.height:
                    raise ValueError("Crop exceeds the decoded image")
                image = image.crop((x, y, x + width, y + height))
            width = args.tile_width
            height = round(image.height * width / image.width)
            image = image.resize((width, height))
            tile = Image.new("RGB", (width, height + 28), "black")
            tile.paste(image, (0, 0))
            seconds = Fraction(frame.pts) * frame.time_base - origin
            ImageDraw.Draw(tile).text((5, height + 6), f"{index} | {float(seconds):.4f} s", fill="white", font=font)
            records.append({"frame_index": index, "time_fraction_seconds": str(seconds)})
            tiles.append(tile)
            if len(tiles) == per_sheet:
                save_sheet()
    if tiles:
        save_sheet()
    if len(records) != len(indices):
        raise ValueError("Not all requested frames were decoded")
    if args.output_dir:
        manifest = {"video_filename": args.video.name, "pose_predictions_used": False,
                    "frame_indices_zero_based": True, "crop": args.crop,
                    "exporter_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    "sheets": sheets}
        (args.output_dir / "index.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Exported {len(records)} frames in {len(sheets)} sheets.")


if __name__ == "__main__":
    main()
