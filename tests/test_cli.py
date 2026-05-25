import sys
import pytest
from agent_task.cli import main

def test_cli_help(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["agent-task", "--help"])
    with pytest.raises(SystemExit) as excinfo:
        main()
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    assert "Decentralized file-backed task board" in captured.out
