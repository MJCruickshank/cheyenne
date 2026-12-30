from unittest.mock import patch

import pytest

import nisar


@pytest.mark.parametrize("signed", [None, "https://example.org/signed"])
def test_reject_full_file_before_read(signed):
    remote = nisar.Remote("https://example.org/file", "test", None, None)
    with patch.object(remote, "_sign", return_value=signed), patch("urllib.request.urlopen") as fetch:
        response = fetch.return_value.__enter__.return_value
        response.status = 200
        with pytest.raises(nisar.NisarError, match="range"):
            remote.read(0, 4)
        response.read.assert_not_called()
        assert not remote.blocks and remote.bytes == 0


def test_limit_partial_read():
    remote = nisar.Remote("https://example.org/file", "test", None, None)
    with patch.object(remote, "_sign", return_value=None), patch("urllib.request.urlopen") as fetch:
        response = fetch.return_value.__enter__.return_value
        response.status = 206
        response.read.return_value = b"abc"
        assert remote._get(10, 4) == b"abc"
        response.read.assert_called_once_with(4)
        assert remote.bytes == 3


def test_empty_range_needs_no_request():
    remote = nisar.Remote("https://example.org/file", "test", None, None)
    with patch.object(remote, "_sign") as sign:
        assert remote._get(10, 0) == remote._get(10, -1) == b""
        sign.assert_not_called()
