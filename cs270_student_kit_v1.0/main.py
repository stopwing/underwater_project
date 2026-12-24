#!/usr/bin/env python3
"""CS270 starter. Run `python main.py` from your submission directory."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

from cs270_io import iter_video, list_images, load_image, save_image


# 1. Student Entry Point

def run(input_dir: Path, output_dir: Path) -> None:
    from part_a import process_image, save_result
    from part_c import evaluate_image, write_tables

    images = [Path(path) for path in list_images(input_dir, recursive=True)
              if not Path(path).stem.casefold().endswith("_enhanced_example")]
    if not images:
        raise ValueError(f"Place the original image files inside {input_dir}.")

    result_paths = [image.relative_to(input_dir).with_suffix("") for image in images]
    if len({path.as_posix().casefold() for path in result_paths}) != len(images):
        raise ValueError("Original images in the same input folder must have distinct stems.")
    rows, timings = [], []
    for image, relative in zip(images, result_paths):
        result = process_image(image)
        save_result(output_dir / "part_a" / relative, result)
        scores, timing = evaluate_image(image, relative, result, output_dir / "part_c")
        rows.extend(scores)
        timings.append(timing)
    write_tables(output_dir / "part_c", rows, timings)


# DO NOT MODIFY BELOW THIS LINE

def main(argv: list[str] | None = None) -> int:
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Run the CS270 project from ./input to ./output.")
    parser.add_argument(
        "--ta-input", dest="input_dir", type=Path, default=Path("input"),
        help="Input directory (defaults to ./input; overridden by TA grading)",
    )
    parser.add_argument(
        "--ta-output", dest="output_dir", type=Path, default=Path("output"),
        help="Output directory (defaults to ./output; overridden by TA grading)",
    )
    parser.add_argument("--input", dest="input_dir", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    parser.add_argument("--output", dest="output_dir", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    parser.add_argument("--project", type=int, choices=range(1, 7), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.input_dir.is_dir():
        parser.error(f"Input directory does not exist: {args.input_dir}")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    run(args.input_dir, args.output_dir)
    files = sorted(path.relative_to(args.output_dir) for path in args.output_dir.rglob("*")
                   if path.is_file() and path.name != ".gitkeep")
    print(f"Output files in {args.output_dir} ({len(files)}):")
    for path in files:
        print(f"  {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
