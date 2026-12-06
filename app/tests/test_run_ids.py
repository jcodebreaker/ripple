from ripple_app.runs.ids import parse_count, spec_version_of


def test_spec_version_of() -> None:
    assert spec_version_of("run_abc:s3") == 3
    assert spec_version_of("odd") is None
    assert spec_version_of("run_abc:s²") is None
    assert spec_version_of("run_abc:s-1") is None


def test_parse_count_is_ascii_only_and_bounded() -> None:
    assert parse_count("42") == 42
    assert parse_count(" 42 ") is None
    assert parse_count("+42") is None
    assert parse_count(None) is None
    assert parse_count("²") is None
    assert parse_count("-3") is None
    assert parse_count("9" * 19) is None
    assert parse_count(str(2**63)) is None
