"""Assemble the thesis Markdown from an ordered JSON list of source paths.

Writes ``exports/final.md`` with every entry and ``exports/final_body.md`` without
entries marked ``{"path": ..., "body": false}`` (for example the bibliography).
Without such marks the body is cut at a recognized bibliography heading.
"""

import argparse
import json
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_ai_detector import split_body  # noqa: E402
from structural_style import INLINE_CODE, INTERNAL_IDS, markdown_blocks  # noqa: E402


def internal_id_leaks(text):
    leaks = []
    for block in markdown_blocks(text):
        if block["kind"] in ("code", "heading"):
            continue
        plain = INLINE_CODE.sub(" ", block["text"])
        for name, pattern in INTERNAL_IDS.items():
            leaks += [(name, match.group()) for match in pattern.finditer(plain)]
    return leaks


def write_atomic(export_dir, output, content):
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=export_dir, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(content)
        temporary_path.replace(output)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def build_final(thesis_root: Path, manifest: Path, allow_internal_ids: bool = False) -> Path:
    root = thesis_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError(f"Thesis root is not a directory: {root}")

    entries = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("Expected a non-empty JSON array of Markdown paths")

    export_dir = (root / "exports").resolve()
    if not export_dir.is_relative_to(root):
        raise ValueError(f"Export directory is outside the thesis root: {export_dir}")
    output = export_dir / "final.md"
    body_output = export_dir / "final_body.md"
    outputs = {output, output.resolve(), body_output, body_output.resolve()}
    seen = set()
    sections, body_sections, marked = [], [], False
    for entry in entries:
        in_body = True
        if isinstance(entry, dict):
            if set(entry) - {"path", "body"} or not isinstance(entry.get("body", True), bool):
                raise ValueError(f"Expected {{\"path\": str, \"body\": bool}}: {entry}")
            in_body = entry.get("body", True)
            marked |= not in_body
            entry = entry.get("path")
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError("Each manifest entry must be a non-empty path string")
        relative_path = Path(entry)
        if relative_path.anchor or relative_path.suffix.lower() != ".md":
            raise ValueError(f"Expected a relative Markdown path: {entry}")
        source = (root / relative_path).resolve()
        if not source.is_relative_to(root):
            raise ValueError(f"Source is outside the thesis root: {entry}")
        if source in outputs:
            raise ValueError(f"The final export cannot be a source: {entry}")
        if source in seen:
            raise ValueError(f"Duplicate source: {entry}")
        seen.add(source)
        try:
            text = source.read_text(encoding="utf-8-sig").strip("\n")
        except UnicodeError as error:
            raise ValueError(f"Cannot read {entry} as UTF-8: {error}") from error
        sections.append(text)
        if in_body:
            body_sections.append(text)

    document = "\n\n".join(sections) + "\n"
    body = "\n\n".join(body_sections) + "\n"
    if not marked:
        body = split_body(document)[0].rstrip("\n") + "\n"
    leaks = internal_id_leaks(body)
    if leaks and not allow_internal_ids:
        sample = ", ".join(sorted({value for _, value in leaks})[:10])
        raise ValueError(
            f"Internal identifiers remain in the body ({len(leaks)}): {sample}. "
            "Resolve [S…] through the bibliography mapping, replace [R…] with references "
            "to tables or appendices, and remove task/question codes."
        )

    export_dir.mkdir(exist_ok=True)
    write_atomic(export_dir, output, document)
    write_atomic(export_dir, body_output, body)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("thesis_root", type=Path)
    parser.add_argument("manifest", type=Path, help="JSON array of relative source paths")
    parser.add_argument("--allow-internal-ids", action="store_true",
                        help="Build a working draft even if [S…], [R…], RQ or T codes remain.")
    args = parser.parse_args()

    try:
        output = build_final(args.thesis_root, args.manifest, args.allow_internal_ids)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Final export failed: {error}", file=sys.stderr)
        return 1
    print(output)
    print(output.with_name("final_body.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
