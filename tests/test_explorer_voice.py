import os
from pathlib import Path
from unittest.mock import patch

import pytest
from companion import Session
from explorer_voice import Navigator


@pytest.fixture
def nav(tmp_path):
    s=Session()
    s.files_only=True
    s.navigator=Navigator(s, {"downloads":tmp_path})
    with patch("explorer_voice.open_path",return_value=True) as opened:
        yield s,opened


def test_navigation(nav,tmp_path):
    s,opened=nav
    folder=tmp_path/"Project Alpha"
    folder.mkdir()
    pdf=folder/"Invoice_22.pdf"
    pdf.touch()
    s.command("Hello, can you open my downloads folder?")
    opened.assert_called_with(s,tmp_path)
    s.command("Now go inside Project Alpha.")
    opened.assert_called_with(s,folder)
    assert "Invoice_22" in s.command("List files")[1]
    s.command("Open number one")
    opened.assert_called_with(s,pdf)
    s.command("Go back")
    assert s.navigator.current==tmp_path
    s.command("Open Downloads and then go inside Project Alpha")
    opened.assert_called_with(s,folder)
    s.command("Go up")
    opened.assert_called_with(s,tmp_path)
    s.command("open invoice 22 dot pdf in downloads")
    opened.assert_called_with(s,pdf)


def test_duplicate(nav,tmp_path):
    s,opened=nav
    for name in ("a","b"):
        (tmp_path/name).mkdir()
        (tmp_path/name/"quote.pdf").touch()
    message=s.command("Open the file quote")[1]
    assert "Choose by number" in message
    opened.assert_not_called()
    second=s.navigator.choices[1]
    s.command("Open the second one")
    opened.assert_called_once_with(s,second)


def test_latest_and_partial(nav,tmp_path):
    s,opened=nav
    old=tmp_path/"Jan Report.pdf"
    old.touch()
    os.utime(old,(1,1))
    new=tmp_path/"Feb Report.pdf"
    new.touch()
    s.command("Open report")
    opened.assert_not_called()
    s.command("open latest PDF in downloads")
    opened.assert_called_once_with(s,new)


def test_full_path_and_scope(nav,tmp_path):
    s,opened=nav
    file=tmp_path/"Test.txt"
    file.touch()
    s.command("Open "+str(file))
    opened.assert_called_once_with(s,file)
    with patch("voice_control.snapshot",side_effect=AssertionError):
        s.command("Never open test")
        s.command("open dot env")
        s.command("what is on screen")
    assert opened.call_count==1


def test_page_and_cancel(nav,tmp_path):
    s,opened=nav
    for i in range(7):
        (tmp_path/f"demo-{i}.txt").touch()
    s.command("open downloads")
    assert "next page" in s.command("list files")[1]
    assert "demo-5" in s.command("next page")[1]
    s.command("Choose two")
    opened.assert_called_with(s,tmp_path/"demo-6.txt")
    s.command("list files")
    s.command("cancel")
    s.command("choose one")
    assert opened.call_count==2

def test_nested_and_local_conversation(nav,tmp_path):
    s,opened=nav
    folder=tmp_path/"Project Alpha"
    folder.mkdir()
    file=folder/"Costs.pdf"
    file.touch()
    with (patch("voice_control.recognize"),
          patch("voice_control.listen",side_effect=["Open Project Alpha and then open Costs PDF","stop listening"]),
          patch("companion.subprocess.Popen"),patch("voice_control.respond") as remote,
          patch.object(s,"exchange",return_value="")):
        s.run("openrouter:test")
        opened.assert_called_once_with(s,file)
        remote.assert_not_called()


def test_unfamiliar_file_requires_review(tmp_path):
    from explorer_voice import open_path
    s=Session()
    file=tmp_path/"unknown.custom"
    file.touch()
    s.reply.put(False)
    with patch("explorer_voice.pointer_open") as pointer,patch("os.startfile") as openfile:
        assert not open_path(s,file)
        assert s.events.get_nowait()[0]=="Review"
        pointer.assert_not_called()
        openfile.assert_not_called()
