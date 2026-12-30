"""Shipped static text must be UTF-8 once, not UTF-8 read as cp1252 and re-encoded."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Everything the desktop build ships as browser assets.
STATIC_TREES = ("mission_control/static", "mission_control/sdk")
SUFFIXES = frozenset({".mjs", ".js", ".html", ".css", ".json", ".svg"})
LEAD = re.compile(rb"[\xc2-\xf4][\x80-\xbf]{1,3}")


def _cp1252_runs(text: str) -> list[tuple[int, int]]:
    """Spans of characters that cp1252 can carry, the only place mojibake hides."""
    spans = []
    start = None
    for index, character in enumerate(text):
        try:
            character.encode("cp1252")
        except UnicodeEncodeError:
            if start is not None:
                spans.append((start, index))
                start = None
            continue
        if start is None:
            start = index
    if start is not None:
        spans.append((start, len(text)))
    return spans


def _decode_longest(piece: bytes) -> tuple[str, int] | None:
    for length in range(len(piece), 1, -1):
        try:
            return piece[:length].decode("utf-8"), length
        except UnicodeDecodeError:
            continue
    return None


def double_encoded(text: str) -> list[str]:
    """Characters that appear as their own UTF-8 bytes re-read as cp1252."""
    found = []
    for start, end in _cp1252_runs(text):
        raw = text[start:end].encode("cp1252")
        position = 0
        while position < len(raw):
            match = LEAD.match(raw, position)
            if match:
                decoded = _decode_longest(match.group(0))
                if decoded is not None:
                    found.append(decoded[0])
                    position += decoded[1]
                    continue
            position += 1
    return found


class StaticTextEncodingTests(unittest.TestCase):
    def test_detector_separates_mojibake_from_real_typography(self) -> None:
        self.assertEqual(double_encoded("Â·"), ["·"])
        self.assertEqual(double_encoded("â€¦"), ["…"])
        self.assertEqual(double_encoded("â“˜"), ["ⓘ"])
        self.assertEqual(double_encoded("â†’"), ["→"])
        self.assertEqual(double_encoded("two Â· dots â€¦ here"), ["·", "…"])
        self.assertEqual(double_encoded("café — … ↗ ⚠ ＋"), [])
        self.assertEqual(double_encoded("plain ascii"), [])

    def test_shipped_static_files_are_utf8_without_double_encoding(self) -> None:
        problems = []
        scanned = 0
        for tree in STATIC_TREES:
            base = ROOT / tree
            self.assertTrue(base.is_dir(), f"shipped static tree is missing: {tree}")
            for path in sorted(base.rglob("*")):
                if not path.is_file() or path.suffix not in SUFFIXES:
                    continue
                scanned += 1
                relative = path.relative_to(ROOT).as_posix()
                try:
                    text = path.read_text(encoding="utf-8")
                except UnicodeDecodeError as error:
                    problems.append(f"{relative}: not valid UTF-8 ({error.reason})")
                    continue
                found = double_encoded(text)
                if found:
                    rendered = " ".join(sorted({character for character in found}))
                    problems.append(f"{relative}: {len(found)} double-encoded sequences, {rendered!r}")
        self.assertGreater(scanned, 50, "the shipped static scan found almost no files")
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
