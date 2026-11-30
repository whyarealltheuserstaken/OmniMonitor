"""`secrets set` in the Windows download, which is a windowed program with no console."""
import io
import os

import pytest

from omnimonitor import apikeys, cli, secret_window

FAKE = "sk-fake-0123456789abcdef"


class Kernel32:
    def __init__(self, console=False, can_open=True):
        self.console, self.can_open, self.calls = console, can_open, []

    def GetConsoleCP(self):
        return 437 if self.console else 0

    def AllocConsole(self):
        self.calls.append("alloc")
        return 1 if self.can_open else 0

    def FreeConsole(self):
        self.calls.append("free")
        return 1

    def SetConsoleTitleW(self, title):
        return 1


class Screen(io.StringIO):
    def close(self):  # keep the text readable after the window is gone
        pass


def window_io(screen):
    return lambda name, mode="r", **kw: screen if name == "CONOUT$" else io.StringIO("\n")


@pytest.mark.parametrize("platform, stream, console, expected", [
    ("win32", None, False, True),
    ("win32", "null", False, True),   # NUL claims to be a terminal
    ("win32", None, True, False),
    ("win32", "pipe", False, False),
    ("win32", "file", False, False),
    ("win32", "memory", False, False),
    ("linux", None, False, False),
])
def test_when_a_window_of_its_own_is_needed(tmp_path, platform, stream, console, expected):
    opened = []
    if stream == "null":
        opened.append(open(os.devnull))
    elif stream == "pipe":
        r, w = os.pipe()
        os.close(w)
        opened.append(os.fdopen(r))
    elif stream == "file":
        (tmp_path / "in.txt").write_text("x", "utf-8")
        opened.append(open(tmp_path / "in.txt", encoding="utf-8"))
    elif stream == "memory":
        opened.append(io.StringIO("x"))
    try:
        assert secret_window.needed(opened[0] if opened else None, platform=platform,
                                    kernel32=Kernel32(console)) is expected
    finally:
        for f in opened:
            f.close()


def test_the_window_shows_output_waits_then_closes(capsys):
    k32, screen, waited = Kernel32(), Screen(), []

    def reader(name, mode="r", **kw):
        if name == "CONOUT$":
            return screen
        waited.append(screen.getvalue())
        return io.StringIO("\n")

    def job():
        print("saved it")
        return 7

    assert secret_window.run(job, kernel32=k32, opener=reader) == 7
    assert "saved it" in screen.getvalue()
    assert "Press Enter" in waited[0]  # the result is on screen before we wait
    assert k32.calls == ["alloc", "free"]
    assert capsys.readouterr().out == ""


def test_an_unexpected_error_stays_readable_in_the_window():
    k32, screen = Kernel32(), Screen()

    def job():
        raise RuntimeError("the keychain is locked")

    assert secret_window.run(job, kernel32=k32, opener=window_io(screen)) == 1
    assert "the keychain is locked" in screen.getvalue()
    assert k32.calls == ["alloc", "free"]


def test_no_window_means_nothing_is_read():
    ran = []
    code = secret_window.run(lambda: ran.append(1), kernel32=Kernel32(can_open=False))
    assert code == 2 and ran == []


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIMONITOR_HOME", str(tmp_path))
    return tmp_path


def test_secrets_set_with_no_input_stream_asks_in_the_window(home, monkeypatch):
    screen = Screen()
    run = secret_window.run
    monkeypatch.setattr("sys.stdin", None)
    monkeypatch.setattr(secret_window, "needed", lambda *a, **k: True)
    monkeypatch.setattr(secret_window, "run",
                        lambda job: run(job, kernel32=Kernel32(), opener=window_io(screen)))
    monkeypatch.setattr("getpass.getpass", lambda prompt="": FAKE)
    try:
        assert cli.main(["secrets", "set", "OPENROUTER_API_KEY"]) == 0
        assert apikeys.get("OPENROUTER_API_KEY") == FAKE
        assert "Saved OPENROUTER_API_KEY" in screen.getvalue()
        assert FAKE not in screen.getvalue()
    finally:
        apikeys.unset_secret("OPENROUTER_API_KEY")


def test_secrets_set_with_no_input_stream_and_no_window_does_not_crash(home, capsys,
                                                                      monkeypatch):
    monkeypatch.setattr("sys.stdin", None)
    monkeypatch.setattr(secret_window, "needed", lambda *a, **k: False)

    def cancelled(prompt=""):
        raise EOFError

    monkeypatch.setattr("getpass.getpass", cancelled)
    assert cli.main(["secrets", "set", "OPENROUTER_API_KEY"]) == 2
    assert "Not saved" in capsys.readouterr().err


def test_a_mistyped_name_is_refused_before_asking(home, capsys, monkeypatch):
    monkeypatch.setattr(secret_window, "needed", lambda *a, **k: False)
    monkeypatch.setattr("sys.stdin", None)
    monkeypatch.setattr("getpass.getpass", lambda p="": pytest.fail("asked for a key"))
    assert cli.main(["secrets", "set", "BOGUS"]) == 2
    assert "unknown key name" in capsys.readouterr().err
