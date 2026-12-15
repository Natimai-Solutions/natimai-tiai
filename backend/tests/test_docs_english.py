"""The English documentation follows the French one (README, DEPLOYMENT.md
and the guides): each French guide has its ``.en.md``, each links to the
other, and both have the same headings, in the same order and levels — what
a change to one side that forgot the other most often breaks.

The French text stays the reference: a change is written there, then carried
into the English file in the same commit."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUIDES = [
    "DEPLOYMENT.md",
    "README.md",
    "agent/README.md",
    "backend/README.md",
    "frontend/README.md",
    "deploy/gpo/README.md",
    "deploy/msi/README.md",
    "deploy/packages/README.md",
]


def _headings(text: str) -> list[int]:
    """The level of each heading, code blocks left out (a ``#`` comment in a
    shell block is not one)."""
    levels, fenced = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and (match := re.match(r"(#{1,6}) ", line)):
            levels.append(len(match.group(1)))
    return levels


def _links(text: str, line: str) -> bool:
    return f"*{line}*" in text or f"_{line}_" in text


@pytest.mark.parametrize("french", GUIDES)
def test_each_guide_has_its_english_version(french):
    fr_path = ROOT / french
    en_path = fr_path.with_suffix(".en.md")
    assert en_path.exists(), f"{en_path.name} missing beside {french}"
    fr, en = fr_path.read_text("utf-8"), en_path.read_text("utf-8")
    # Either italic marker: Prettier writes ``_…_`` in frontend/.
    assert _links(fr, f"English version: [{en_path.name}]({en_path.name})")
    assert _links(en, f"Version française : [{fr_path.name}]({fr_path.name})")
    assert _headings(fr) == _headings(en), (
        f"{french} and {en_path.name} no longer have the same headings"
    )


def test_the_heading_count_skips_code_blocks():
    assert _headings("# A\n```sh\n# comment\n```\n## B\n") == [1, 2]
