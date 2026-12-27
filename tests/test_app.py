import pytest

from reading_summarizer import __version__
from reading_summarizer.__main__ import main


def test_app_starts_and_reports_its_version(capsys: pytest.CaptureFixture[str]) -> None:
    main()

    assert __version__ in capsys.readouterr().out
