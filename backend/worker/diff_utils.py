"""Minimal unified-diff parsing.

We need two things from each file's patch:
  - the list of ADDED lines (what the PR introduces — the review target),
  - the line number in the NEW file for each added line, so we can post inline
    comments at the right place (GitHub's review API wants the new-file line).
"""
import re
from dataclasses import dataclass, field

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass
class AddedLine:
    new_line: int
    text: str


@dataclass
class FilePatch:
    path: str
    added: list[AddedLine] = field(default_factory=list)


def parse_file_patch(path: str, patch: str | None) -> FilePatch:
    """Parse a single file's `patch` (as returned by GET pulls/{n}/files)."""
    fp = FilePatch(path=path)
    if not patch:
        return fp
    new_line = 0
    for line in patch.splitlines():
        m = _HUNK_RE.match(line)
        if m:
            new_line = int(m.group(1))
            continue
        if line.startswith("+") and not line.startswith("+++"):
            fp.added.append(AddedLine(new_line=new_line, text=line[1:]))
            new_line += 1
        elif line.startswith("-") and not line.startswith("---"):
            pass  # removed line: does not advance new-file counter
        else:
            new_line += 1  # context line
    return fp


def added_block(fp: FilePatch) -> str:
    """Render added lines as 'LINE: code' for the LLM prompt (gives it real line numbers)."""
    return "\n".join(f"{a.new_line}: {a.text}" for a in fp.added)
