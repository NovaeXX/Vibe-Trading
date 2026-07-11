import pytest

from novae_api.providers.astock.symbols import (
    Board,
    Exchange,
    InstrumentKind,
    is_mvp_security,
    normalize_symbol,
)


@pytest.mark.parametrize(
    ("raw", "code", "exchange", "board"),
    [
        ("SH688017", "688017", Exchange.SHANGHAI, Board.STAR),
        ("688017.sh", "688017", Exchange.SHANGHAI, Board.STAR),
        ("SZ300750", "300750", Exchange.SHENZHEN, Board.CHINEXT),
        ("000001", "000001", Exchange.SHENZHEN, Board.MAIN),
        ("600519", "600519", Exchange.SHANGHAI, Board.MAIN),
    ],
)
def test_normalize_symbol_supports_common_a_share_formats(
    raw, code, exchange, board
) -> None:
    symbol = normalize_symbol(raw)

    assert symbol.code == code
    assert symbol.exchange is exchange
    assert symbol.board is board
    assert is_mvp_security(symbol, name="正常股票") is True


def test_symbol_classification_excludes_non_mvp_instruments() -> None:
    assert normalize_symbol("510300").kind is InstrumentKind.FUND
    assert normalize_symbol("200001").kind is InstrumentKind.B_SHARE
    assert normalize_symbol("SH900901").kind is InstrumentKind.B_SHARE
    assert normalize_symbol("832000").board is Board.BEIJING
    assert normalize_symbol("SH000001").kind is InstrumentKind.INDEX

    assert is_mvp_security(normalize_symbol("510300"), name="沪深300ETF") is False
    assert is_mvp_security(normalize_symbol("832000"), name="北交所股票") is False
    assert is_mvp_security(normalize_symbol("600519"), name="*ST测试") is False
    assert is_mvp_security(normalize_symbol("600519"), name="退市测试") is False


def test_invalid_symbol_is_rejected() -> None:
    with pytest.raises(ValueError):
        normalize_symbol("AAPL")
