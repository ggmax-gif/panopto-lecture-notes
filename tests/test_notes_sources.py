"""What the notes are built from, and the notes built on top of them.

January 2027, each reproduced first: a crash in `concepts` and `export`, dead
links in every concept note, slides stamped after the lecture had ended, and
local replies saved as finished when they had been cut off.
"""

import json
import sys
from types import SimpleNamespace

import pytest

from conftest import VID

CONCEPTS = "## Key concepts\n\n- **Deferred tax** [1:00]: owed later.\n"


# ---------------------------------------------------------------- concepts

def test_the_concept_index_builds(ls, lecture):
    """8e36a93 moved the metadata parse into lecture_info and left this
    function using an `info` it no longer had. `concepts` and the command-line
    `export` crashed on any library with notes in it."""
    d, _ = lecture(info={"title": "x"}, notes=CONCEPTS)
    assert "deferred tax" in ls.build_concept_index([d])


def test_concept_notes_link_to_the_name_export_uses(ls, cfg, lecture, vault):
    d, _ = lecture(info={"title": "x"}, notes=CONCEPTS)
    exported = ls.export_obsidian(cfg(), d, vault)["note"]
    for entry in ls.build_concept_index([d]).values():
        ls.write_concept_note(vault, entry)
    text = (vault / "Deferred tax.md").read_text()
    assert f"[[{exported.rsplit('/', 1)[-1][:-3]}]]" in text
