"""A microcontroller's window, on a real Tk window when there is a display."""

import os

import pytest

from kisim.mcu.program import Program


@pytest.fixture
def root():
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        pytest.skip("no display")
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk cannot open the display")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def window(root, tmp_path):
    from kisim.ui.mcu import McuWindow

    program = Program(lambda image: image.check(1000))
    window = McuWindow(root, "U1", "Arduino Uno, 16 MHz", program, program.load, tmp_path)
    yield window
    window.close()
    window.close()  # twice does no harm


def update(window, now=[0.0]):  # noqa: B006 - a clock
    now[0] += 1
    window.update(now[0])


def test_it_opens_when_asked_and_closing_only_hides_it(window):
    assert not window.visible
    window.show()
    assert window.visible
    window.hide()
    assert not window.visible


def test_the_program_and_what_is_wrong_with_it_show(window, tmp_path, monkeypatch):
    update(window)
    assert window.status.startswith("No program\nChoose an Arduino sketch (.ino)")

    good = tmp_path / "blink.bin"
    good.write_bytes(b"1234")
    monkeypatch.setattr("tkinter.filedialog.askopenfilename", lambda **_: str(good))
    window.load_button.invoke()
    window._program.state = "Running"
    update(window)
    assert window.status == "blink.bin   4 bytes\nRunning"

    bad = tmp_path / "big.bin"
    bad.write_bytes(bytes(2000))
    window.load(bad)
    update(window)
    assert "Cannot use big.bin: it needs 2,000 bytes" in window.status
    assert window.status.endswith("The program it had goes on.")
    loads = window._program.loads
    window.reset_button.invoke()
    update(window)
    assert window._program.loads == loads + 1 and window.status.endswith("Running")

    monkeypatch.setattr("tkinter.filedialog.askopenfilename", lambda **_: "")  # cancelled
    window.load_button.invoke()
    assert window._program.path == good


def test_the_serial_monitor_shows_and_sends(window):
    program = window._program
    program.sent += [b"25 \xc2", b"\xb0C\r\n", b"next"]
    update(window)
    assert window.serial == "25 \u00b0C\nnext"
    window.entry.insert(0, "hello")
    window._send()
    window._ending.set("No line ending")
    window.entry.insert(0, "+")
    window._send()
    assert list(program.typed) == [b"hello\n", b"+"] and window.entry.get() == ""
    window._clear()
    program.sent.append(b"x\n" * 6000)
    update(window)
    assert window.serial.count("\n") < 5001


def test_the_last_line_stays_in_view_unless_reading_further_up(window):
    window._program.sent.append(b"line\n" * 200)
    update(window)  # while it is hidden
    window.show()
    window._window.update()
    assert window._text.yview()[1] == 1.0
    window._program.sent.append(b"line\n" * 50)
    update(window)
    assert window._text.yview()[1] == 1.0
    window._text.yview_moveto(0.2)
    window._program.sent.append(b"line\n" * 50)
    update(window)
    assert window._text.yview()[1] < 0.9


def test_without_tk_it_does_nothing(tmp_path):
    from kisim.ui.mcu import McuWindow

    window = McuWindow(None, "U1", "", Program(lambda _: None), print, tmp_path)
    window.show()
    window.update(1.0)
    window.close()
    assert not window.visible


def test_debugging_shows_what_to_type(window, tmp_path):
    path = tmp_path / "my blink.hex"
    path.write_text(":00000001FF\n")
    window._program.path = path
    update(window)
    assert not window.command.winfo_manager()
    window.debug_button.invoke()
    update(window)
    port = window._program.debugger.port
    assert window.command.get() == f"avr-gdb -ex 'target remote 127.0.0.1:{port}'"
    path.with_suffix(".elf").write_text("")  # as the Arduino IDE puts beside it
    update(window)
    assert f"'{path.with_suffix('.elf')}'" in window.command.get()
    window.debug_button.invoke()
    assert window._program.debugger is None and not window.command.winfo_manager()
