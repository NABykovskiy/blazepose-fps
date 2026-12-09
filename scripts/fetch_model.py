import argparse
import hashlib
import json
from pathlib import Path
import urllib.request


ROOT = Path(__file__).resolve().parents[1]


def sha256_file(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description="Download and verify the pinned Full model.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "models")
    args = parser.parse_args()
    asset = json.loads((ROOT / "configs/assets.json").read_text(encoding="utf-8"))["model"]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    target = args.output_dir / asset["filename"]
    if target.exists():
        if target.stat().st_size != asset["size_bytes"] or sha256_file(target) != asset["sha256"]:
            raise ValueError("Existing model does not match the pin; it was not overwritten.")
        print("Pinned model already verified.")
        return
    partial = target.with_suffix(".task.part")
    with partial.open("xb") as output:
        try:
            with urllib.request.urlopen(asset["url"], timeout=60) as response:
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > asset["size_bytes"]:
                        raise ValueError("Model download exceeds the expected size")
                    output.write(chunk)
        except BaseException:
            output.close()
            partial.unlink()
            raise
    if partial.stat().st_size != asset["size_bytes"] or sha256_file(partial) != asset["sha256"]:
        partial.unlink()
        raise ValueError("Model size or SHA-256 mismatch")
    partial.rename(target)
    print(f"Verified {target.name}: {asset['sha256']}")


if __name__ == "__main__":
    main()
