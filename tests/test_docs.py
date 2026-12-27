"""The tutorials run as written, and links between the documents resolve."""

import re
from pathlib import Path

import pytest

DOCS = Path(__file__).parent.parent / "docs"
CODE_BLOCK = re.compile(r"```python\n(.*?)```", re.DOTALL)
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
TUTORIALS = sorted((DOCS / "tutorials").glob("*.md"))
# a line each tutorial in Python prints when it has done what it set out to do
OUTCOME = {
    "first-snowflake": "identical: True",
    "ornament": "After: can be made.",
    "exploring": "same crystal: True",
}
# tutorials of the studio have no code; a test walks through each in the studio instead
WALKED_IN_THE_STUDIO = {"studio": "test_the_studio_tutorial_works_as_written"}


def test_every_tutorial_is_run_or_walked_through():
    studio_tests = (Path(__file__).parent / "test_studio.py").read_text(encoding="utf-8")
    for tutorial in TUTORIALS:
        walked = WALKED_IN_THE_STUDIO.get(tutorial.stem)
        assert tutorial.stem in OUTCOME or walked, f"{tutorial.name} is not tested"
        if walked:
            assert f"def {walked}(" in studio_tests


@pytest.mark.parametrize(
    "tutorial",
    [tutorial for tutorial in TUTORIALS if tutorial.stem in OUTCOME],
    ids=lambda p: p.stem,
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
