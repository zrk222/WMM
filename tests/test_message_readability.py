"""Owner-facing text must read as prose; a digit glued to a word is a defect no analyzer sees."""

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TREES = ("mission_control", "tools", "cloud", "package", "ios")

# Tokens where a letter-digit join is the correct spelling of the thing being named.
TECHNICAL = frozenset(
    {
        "aes256",
        "advapi32",
        "amd64",
        "arm64",
        "base64",
        "base64url",
        "crypt32",
        "fp8",
        "framemd5",
        "h264",
        "h265",
        "http2",
        "ipv4",
        "ipv6",
        "iso8601",
        "kernel32",
        "libx264",
        "md5",
        "mp4",
        "oauth2",
        "p256",
        "pkcs8",
        "python3",
        "read1",
        "rfc3339",
        "sha1",
        "sha256",
        "sha512",
        "sqlite3",
        "user32",
        "utf16",
        "utf8",
        "webview2",
        "webkit2gtk",
        "win32",
        "win64",
        "yuv420p",
    }
)

JOINED = re.compile(r"[A-Za-z]+\d+|\d+[A-Za-z]+")
TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9'’,.;:!?-]*$")
LOWER_WORD = re.compile(r"[a-z]{2,}")
EDGES = ".,;:!?()'\"`"

# Files whose text is repaired in its own change: enrolling them in the source ratchet drags
# their existing lint and type debt into the gate, which does not belong in a scan-repair branch.
DEFERRED = {
    "mission_control/agent_contract.py": (
        "one prompt-length message; the test that pins its spelling carries 98 type errors of its own"
    ),
    "tests/test_creative_taste.py": "98 pre-existing pyright errors, queued for its own cleanup",
    "tests/test_drive_media.py": "34 pre-existing pyright errors, queued for its own cleanup",
    "tools/test_funnel_founder_browser.py": "8 pre-existing pyright errors, queued for its own cleanup",
}


def prose(value: str) -> bool:
    """A sentence-like literal, not a regex, SQL fragment, path, code or identifier list."""
    tokens = value.split()
    if len(tokens) < 3 or "\n" in value.strip():
        return False
    if not all(TOKEN.match(token) for token in tokens):
        return False
    return sum(character.isalpha() for character in value) >= 12


def glued(value: str) -> list[str]:
    """Tokens in a prose literal where a lowercase word and a number were joined without a space."""
    found = []
    for token in value.split():
        core = token.strip(EDGES)
        if not core or not JOINED.search(core):
            continue
        parts = [part for part in core.split("-") if part]
        if any(part.lower() in TECHNICAL for part in parts):
            continue
        for part in parts:
            match = LOWER_WORD.match(part)
            if not match:
                continue
            word = match.group()
            if word != part[: len(word)] or not part[len(word) :][:1].isdigit():
                continue
            found.append(core)
            break
    return found


def defects(path: Path) -> list[tuple[int, str, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and prose(node.value):
            for token in glued(node.value):
                found.append((node.lineno, token, node.value))
    return found


class MessageReadabilityTests(unittest.TestCase):
    def test_detector_separates_prose_from_technical_text(self) -> None:
        self.assertEqual(glued("Agent source index exceeds100 entries; narrow or archive evidence"), ["exceeds100"])
        self.assertEqual(glued("its120-second read budget"), ["its120-second"])
        self.assertEqual(glued("Record all12journey statuses"), ["all12journey"])
        self.assertEqual(glued("signed_sha256 must be 64 lowercase hexadecimal characters"), [])
        self.assertEqual(glued("video/mp4 24-hour window base64url"), [])
        self.assertFalse(prose('SELECT * FROM jobs WHERE app_id=? AND action="sync"'))
        self.assertFalse(prose("https://example.test/path"))
        self.assertFalse(prose("short"))

    def test_every_deferred_file_is_named_portably_and_exists(self) -> None:
        for name in DEFERRED:
            self.assertNotIn("\\", name, "deferred names are compared as posix paths on every platform")
            self.assertTrue((ROOT / name).is_file(), f"deferred entry names no file: {name}")

    def test_owner_facing_text_has_no_glued_word_and_number(self) -> None:
        problems = []
        for tree in TREES:
            for path in sorted((ROOT / tree).rglob("*.py")):
                relative = path.relative_to(ROOT).as_posix()
                if relative in DEFERRED:
                    continue
                for line, token, value in defects(path):
                    problems.append(f"{relative}:{line}: {token!r} in {value[:90]!r}")
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
