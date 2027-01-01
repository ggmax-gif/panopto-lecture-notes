"""Downloads, and what the viewer's daemon does with them.

January 2027. Each of these was reproduced against the running code first.
None of them crashed: the viewer said "done", or blamed the login.
"""

import contextlib
import http.client
import io
import json
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import VID

OTHER = "3db1842b-f0f3-4397-a81c-b50500b15939"
HOST = "https://recapexeter.cloud.panopto.eu/Panopto/Pages"
LECTURE = f"{HOST}/Viewer.aspx?id={VID}"
FOLDER = f"{HOST}/Sessions/List.aspx?folderID={OTHER}"


@pytest.fixture
def library(ls, tmp_path, monkeypatch):
    """An isolated library with a session that always checks out."""
    monkeypatch.setattr(ls, "LIBRARY", tmp_path / "library")
    monkeypatch.setattr(ls, "preflight_auth", lambda cfg, url: None)
    (tmp_path / "library").mkdir()
    return tmp_path / "library"


# ------------------------------------------------------------- the job log

def test_a_child_processs_output_reaches_the_job_log(ls):
    """subprocess.call writes to the real file descriptor, so the panel never
    showed a line of what yt-dlp said."""
    log = []
    tee = ls._Tee(log, io.StringIO(), threading.Lock())
    with contextlib.redirect_stdout(tee):
        rc = ls.stream([sys.executable, "-c",
                        "import sys; print('out'); "
                        "print('err', file=sys.stderr); sys.exit(3)"])
    assert rc == 3
    assert sorted(log) == ["err", "out"]


# ------------------------------------------------------------ where it goes

def test_a_single_lecture_files_itself_by_module_code(ls, cfg, library, lecture,
                                                      monkeypatch):
    """It went to Unsorted/ while a captions-only fetch of the same lecture
    went to BEE3110/."""
    sent = []

    def download(cmd):
        sent.append(cmd)
        lecture(info={"title": "x"}, video=True)
        return 0
    monkeypatch.setattr(ls, "stream", download)
    ls.fetch_url(cfg(), LECTURE)
    template = sent[0][sent[0].index("-o") + 1]
    assert template.startswith("%(module|Unsorted)s/")


def test_a_video_joins_the_transcript_only_copy(ls, cfg, library, lecture,
                                                monkeypatch):
    """Filed anywhere else it makes a second copy of the lecture."""
    d, _ = lecture(module="BEE3110", info={"title": "x"})
    sent = []
    monkeypatch.setattr(ls, "stream", lambda cmd: sent.append(cmd) or 0)
    ls.fetch_url(cfg(), LECTURE)
    assert sent[0][sent[0].index("--paths") + 1] == str(d.parent)


# ------------------------------------------------- folders with nothing new

def test_a_folder_with_nothing_new_does_not_return_the_library(
        ls, cfg, library, lecture, monkeypatch):
    lecture(info={"title": "x"})
    monkeypatch.setattr(ls, "stream", lambda cmd: 0)
    assert ls.fetch_folder(cfg(), FOLDER) == []


def test_a_folder_returns_the_lecture_that_gained_its_video(
        ls, cfg, library, lecture, monkeypatch):
    """It already had a directory, so counting only new ones skipped it."""
    d, _ = lecture(info={"title": "x"})
    lecture(vid=OTHER, info={"title": "y"})

    def download(cmd):
        (d / "video.mp4").write_bytes(b"\0")
        return 0
    monkeypatch.setattr(ls, "stream", download)
    assert ls.fetch_folder(cfg(), FOLDER) == [d]


def test_captions_for_a_folder_already_here_is_not_an_expired_session(
        ls, cfg, library, lecture, monkeypatch):
    lecture(info={"title": "x"})
    monkeypatch.setattr(ls, "stream", lambda cmd: 0)
    assert ls.fetch_captions(cfg(), FOLDER) == []


def test_a_failed_folder_download_still_fails(ls, cfg, library, lecture,
                                              monkeypatch):
    lecture(info={"title": "x"})
    monkeypatch.setattr(ls, "stream", lambda cmd: 1)
    with pytest.raises(RuntimeError):
        ls.fetch_folder(cfg(), FOLDER)
    with pytest.raises(RuntimeError):
        ls.fetch_captions(cfg(), FOLDER)


# -------------------------------------------------------- half-written audio

def test_an_interrupted_audio_download_is_not_transcribed(ls, cfg, lecture,
                                                          monkeypatch):
    d, _ = lecture(info={"webpage_url": LECTURE})
    (d / "audio_src.mp4.part").write_bytes(b"half")
    (d / "audio_src.mp4.ytdl").write_bytes(b"{}")

    def download(cmd):
        (d / "audio_src.mp4").write_bytes(b"whole")
        return 0
    monkeypatch.setattr(ls, "stream", download)
    assert ls.fetch_audio(cfg(), d).name == "audio_src.mp4"


def test_an_interrupted_audio_extraction_is_not_transcribed(ls, cfg, lecture,
                                                            monkeypatch):
    d, _ = lecture(video=True)
    monkeypatch.setitem(sys.modules, "mlx_whisper", SimpleNamespace())
    monkeypatch.setattr(ls, "has_audio", lambda p: True)

    def stopped(cmd, capture=False):
        open(cmd[-1], "wb").write(b"short")
        raise KeyboardInterrupt
    monkeypatch.setattr(ls, "run", stopped)
    with pytest.raises(KeyboardInterrupt):
        ls.whisper_transcribe(cfg(), d, d / "video.mp4")
    assert not (d / "audio.wav").exists()


# ------------------------------------------------------------- daemon jobs

@pytest.fixture
def post(ls, cfg, library, lecture, monkeypatch):
    """post(**options) queues a job and waits for it. post.did lists what ran."""
    did, gate = [], threading.Event()
    gate.set()
    d, _ = lecture(info={"title": "x"}, spoken=["hello"])

    def fetch(name, result):
        def run(*a, **k):
            gate.wait(5)
            did.append(name)
            return result
        return run
    monkeypatch.setattr(ls, "fetch_captions", fetch("captions", [d]))
    monkeypatch.setattr(ls, "fetch_folder", fetch("folder", []))
    monkeypatch.setattr(ls, "fetch_url", fetch("video", d))
    monkeypatch.setattr(ls, "run_analysis", fetch("notes", "# Notes"))
    server = ls.build_server(cfg(), 0)
    threading.Thread(target=server.serve_forever,
                     kwargs={"poll_interval": 0.01}, daemon=True).start()

    def call(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        c.request(method, path, body, {"Content-Type": "application/json"})
        reply = json.loads(c.getresponse().read())
        c.close()
        return reply

    def send(wait=True, url=LECTURE, **options):
        job = call("POST", "/jobs", json.dumps({"url": url, **options}))
        for _ in range(500 if wait else 0):
            job = call("GET", f"/jobs/{job['id']}")
            if job["state"] in ("done", "error"):
                break
            time.sleep(0.01)
        return job
    send.did, send.gate = did, gate
    yield send
    gate.set()
    server.shutdown()
    server.server_close()


def test_each_button_on_a_lecture_just_added_does_its_own_job(post):
    """All three send the same URL. The second and third got the first one's
    finished job back, so the viewer said done and nothing had run."""
    post(captions_only=True, analyse=False, slides=True)
    post(analyse=False, slides=True)
    post(analyse=True, slides=True)
    assert post.did == ["captions", "video", "video", "notes"]


def test_a_double_click_does_not_queue_the_job_twice(post):
    post.gate.clear()
    first = post(wait=False, analyse=False)
    second = post(wait=False, analyse=False)
    assert first["id"] == second["id"]


def test_a_folder_with_nothing_new_finishes_cleanly(post):
    job = post(url=FOLDER, analyse=False)
    assert job["state"] == "done" and job["lectures"] == []


# ------------------------------------------------ failures that exited zero

def test_sync_exits_nonzero_when_a_source_failed(ls, cfg, library, monkeypatch):
    monkeypatch.setattr(ls, "have", lambda b: True)
    monkeypatch.setattr(ls.subprocess, "call", lambda cmd: 1)
    args = SimpleNamespace(url=FOLDER, name=None, limit=None, dry_run=False,
                           captions_only=True)
    with pytest.raises(SystemExit) as e:
        ls.cmd_sync(cfg(), args)
    assert e.value.code == 1


def test_autosync_reports_a_failed_download(ls, cfg, library, monkeypatch, capsys):
    """Its exit code was dropped, and the run printed "nothing new"."""
    told = []
    monkeypatch.setattr(ls, "have", lambda b: True)
    monkeypatch.setattr(ls, "notify", lambda *a: told.append(a))
    monkeypatch.setattr(ls.subprocess, "call", lambda cmd: 1)
    with pytest.raises(SystemExit):
        ls.cmd_autosync(cfg(sources=[{"url": FOLDER}]), SimpleNamespace(check=None))
    assert told and "nothing new" not in capsys.readouterr().out
