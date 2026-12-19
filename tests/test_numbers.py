import pytest

from mdcx.config.models import Config
from mdcx.manual import ManualConfig
from mdcx.number import get_file_number, get_number_letters, numbers_match


@pytest.mark.parametrize(
    "name, expected, prefix",
    [
        ("OAE-320.mp4", "OAE-320", "OAE"),
        ("oae00320.mp4", "OAE-320", "OAE"),
        ("OAE-00320.mp4", "OAE-320", "OAE"),
        ("OAE-003200.mp4", "OAE-003200", "OAE"),
        ("T38-069-C.mp4", "T38-069", "T38"),
        ("t3800069.mp4", "T38-069", "T38"),
        ("T38_069_CD1.mp4", "T38-069", "T38"),
        ("T38-069A.mp4", "T38-069A", "T38"),
        ("T28-223.mp4", "T28-223", "T28"),
        ("111111-000.mp4", "111111-000", "未知车牌"),
    ],
)
def test_filename(name, expected, prefix):
    number = get_file_number(name, Config().string + ManualConfig.REPL_LIST)
    assert number == expected
    assert get_number_letters(number) == prefix


@pytest.mark.parametrize(
    "expected, candidate",
    [
        ("OAE-320", "OAE-3200"),
        ("OAE-320", "XOAE-320"),
        ("T38-069", "T38-069A"),
        ("T38-069", "T28-069"),
        ("T38-069", "38-069"),
        ("", ""),
    ],
)
def test_distinct_numbers(expected, candidate):
    assert not numbers_match(expected, candidate)
