"""The tutorials run as written, and links between the documents resolve."""

import re
from pathlib import Path

import pytest

DOCS = Path(__file__).parent.parent / "docs"
CODE_BLOCK = re.compile(r"```python\n(.*?)```", re.DOTALL)
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
# a line each tutorial prints when it has done what it set out to do
OUTCOME = {"first-snowflake": "identical: True", "ornament": "After: can be made."}


@pytest.mark.parametrize(
    "tutorial", sorted((DOCS / "tutorials").glob("*.md")), ids=lambda p: p.stem
)
def test_tutorial_code_runs_in_order(tutorial, tmp_path, monkeypatch, capsys):
    blocks = CODE_BLOCK.findall(tutorial.read_text(encoding="utf-8"))
    assert blocks, f"{tutorial.name} has no Python code"
    monkeypatch.chdir(tmp_path)
    namespace: dict = {}
    for number, block in enumerate(blocks, start=1):
        try:
            exec(compile(block, f"{tutorial.name} block {number}", "exec"), namespace)
        except Exception as error:
            pytest.fail(f"{tutorial.name}, code block {number} failed: {error!r}\n{block}")
    assert OUTCOME[tutorial.stem] in capsys.readouterr().out


@pytest.mark.parametrize("document", sorted(DOCS.rglob("*.md")), ids=lambda p: p.stem)
def test_relative_links_point_to_existing_files(document):
    for target in LINK.findall(document.read_text(encoding="utf-8")):
        if "://" in target:
            continue
        assert (document.parent / target).exists(), f"{document.name} links to missing {target}"
