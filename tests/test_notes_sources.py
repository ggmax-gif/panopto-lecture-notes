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


# ------------------------------------------------------------- slide times

def bundle(ls, lecture, last_slide, duration):
    d, _ = lecture(info={"title": "x", "duration": duration})
    ls.write_bundle(d, [{"start": 0, "end": 5, "text": "hello"}],
                    [{"file": "slides/a.jpg", "time": last_slide, "text": ["A"]}])
    return (d / "bundle.md").read_text()


def test_slides_stamped_past_the_end_are_declared_unreliable(ls, lecture):
    """Tom Cadbury, 13 November: last slide 53:39, recording 47:57."""
    assert "slide times in this recording are wrong" in bundle(
        ls, lecture, 3219, 2877)


@pytest.mark.parametrize("last_slide, duration", [(5638, 5664), (2880, 2877),
                                                  (3219, None)])
def test_aligned_slides_carry_no_warning(ls, lecture, last_slide, duration):
    assert "are wrong" not in bundle(ls, lecture, last_slide, duration)


# ------------------------------------------------------------ local replies

@pytest.fixture
def local_model(ls, monkeypatch):
    """Answer as an OpenAI-compatible server would."""
    def install(content="# Notes", finish="stop", error=None):
        class OpenAIError(Exception):
            pass

        def create(**k):
            if error:
                raise OpenAIError(error)
            return SimpleNamespace(choices=[SimpleNamespace(
                finish_reason=finish, message=SimpleNamespace(content=content))])
        client = SimpleNamespace(chat=SimpleNamespace(
            completions=SimpleNamespace(create=create)))
        monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(
            OpenAI=lambda **k: client, OpenAIError=OpenAIError))
        monkeypatch.setattr(ls, "ollama_window", lambda *a: None)
    return install


def test_a_cut_off_reply_is_not_saved_as_notes(ls, cfg, lecture, local_model):
    d, _ = lecture(transcript="[0:00] hello", notes="# Earlier\n")
    local_model("# Half a", finish="length")
    with pytest.raises(RuntimeError, match="ran out of room"):
        ls.run_analysis(cfg(), d)
    assert (d / "notes.md").read_text() == "# Earlier\n"
    kept = list((d / ".trash").glob("cut-off.*.md"))
    assert [p.read_text() for p in kept] == ["# Half a\n"]


def test_a_finished_reply_is_saved(ls, cfg, lecture, local_model):
    d, _ = lecture(transcript="[0:00] hello")
    local_model("# Whole")
    ls.run_analysis(cfg(), d)
    assert (d / "notes.md").read_text() == "# Whole\n"


def test_a_model_server_error_is_one_line(ls, cfg, lecture, local_model):
    """Inkling running out of memory printed a 30-line traceback."""
    d, _ = lecture(transcript="[0:00] hello")
    local_model(error="Insufficient Memory")
    with pytest.raises(RuntimeError, match="Insufficient Memory"):
        ls.run_analysis(cfg(), d)


# ------------------------------------------------------------ one predicate

def test_verify_stops_when_a_name_matches_several(ls, cfg, lecture, tmp_path,
                                                  monkeypatch):
    monkeypatch.setattr(ls, "LIBRARY", tmp_path / "library")
    lecture(info={"title": "x"}, notes="# N\n", bundle="b")
    lecture(vid=VID[:-1] + "b", info={"title": "y"}, notes="# N\n", bundle="b")
    with pytest.raises(SystemExit):
        ls.cmd_verify(cfg(), SimpleNamespace(slug="BEF2014", notes=None))


def test_status_offers_only_what_prune_would_take(ls, cfg, lecture, tmp_path,
                                                  monkeypatch, capsys):
    monkeypatch.setattr(ls, "LIBRARY", tmp_path / "library")
    d, _ = lecture(info={"title": "x"}, video=True, bundle="b")
    ls.cmd_status(cfg(), None)
    assert "reclaimable" not in capsys.readouterr().out
    (d / "slides.json").write_text(json.dumps([{"file": "a", "time": 0}]))
    ls.cmd_status(cfg(), None)
    assert "reclaimable" in capsys.readouterr().out
