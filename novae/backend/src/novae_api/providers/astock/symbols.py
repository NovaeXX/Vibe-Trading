import re
from dataclasses import dataclass
from enum import Enum


class Exchange(str, Enum):
    SHANGHAI = "SH"
    SHENZHEN = "SZ"
    BEIJING = "BJ"


class Board(str, Enum):
    MAIN = "main"
    CHINEXT = "chinext"
    STAR = "star"
    BEIJING = "beijing"
    UNKNOWN = "unknown"


class InstrumentKind(str, Enum):
    EQUITY = "equity"
    FUND = "fund"
    INDEX = "index"
    B_SHARE = "b_share"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class AStockSymbol:
    code: str
    exchange: Exchange
    board: Board
    kind: InstrumentKind

    @property
    def qualified(self) -> str:
        return f"{self.code}.{self.exchange.value}"

    @property
    def tencent(self) -> str:
        return f"{self.exchange.value.lower()}{self.code}"

    @property
    def eastmoney_secid(self) -> str:
        market = "1" if self.exchange is Exchange.SHANGHAI else "0"
        return f"{market}.{self.code}"


_PREFIX_PATTERN = re.compile(r"^(SH|SZ|BJ)(\d{6})$")
_SUFFIX_PATTERN = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$")
_MVP_BOARDS = {Board.MAIN, Board.CHINEXT, Board.STAR}


def _infer_exchange(code: str) -> Exchange:
    if code.startswith(("4", "8", "92")):
        return Exchange.BEIJING
    if code.startswith(("5", "6", "9")):
        return Exchange.SHANGHAI
    return Exchange.SHENZHEN


def _classify(code: str, exchange: Exchange) -> tuple[Board, InstrumentKind]:
    if exchange is Exchange.BEIJING:
        return Board.BEIJING, InstrumentKind.EQUITY
    if exchange is Exchange.SHANGHAI and code.startswith("900"):
        return Board.UNKNOWN, InstrumentKind.B_SHARE
    if exchange is Exchange.SHENZHEN and code.startswith("200"):
        return Board.UNKNOWN, InstrumentKind.B_SHARE
    if exchange is Exchange.SHANGHAI and code.startswith("000"):
        return Board.UNKNOWN, InstrumentKind.INDEX
    if exchange is Exchange.SHENZHEN and code.startswith("399"):
        return Board.UNKNOWN, InstrumentKind.INDEX
    if exchange is Exchange.SHANGHAI and code.startswith("5"):
        return Board.UNKNOWN, InstrumentKind.FUND
    if exchange is Exchange.SHENZHEN and code.startswith(("15", "16", "18")):
        return Board.UNKNOWN, InstrumentKind.FUND
    if exchange is Exchange.SHANGHAI and code.startswith(("688", "689")):
        return Board.STAR, InstrumentKind.EQUITY
    if exchange is Exchange.SHENZHEN and code.startswith(("300", "301")):
        return Board.CHINEXT, InstrumentKind.EQUITY
    if exchange is Exchange.SHANGHAI and code.startswith(("600", "601", "603", "605")):
        return Board.MAIN, InstrumentKind.EQUITY
    if exchange is Exchange.SHENZHEN and code.startswith(("000", "001", "002", "003")):
        return Board.MAIN, InstrumentKind.EQUITY
    return Board.UNKNOWN, InstrumentKind.UNKNOWN


def normalize_symbol(raw: str | AStockSymbol) -> AStockSymbol:
    if isinstance(raw, AStockSymbol):
        return raw
    cleaned = str(raw).strip().upper().replace(" ", "")
    prefix_match = _PREFIX_PATTERN.fullmatch(cleaned)
    suffix_match = _SUFFIX_PATTERN.fullmatch(cleaned)

    if prefix_match:
        exchange = Exchange(prefix_match.group(1))
        code = prefix_match.group(2)
    elif suffix_match:
        code = suffix_match.group(1)
        exchange = Exchange(suffix_match.group(2))
    elif len(cleaned) == 6 and cleaned.isdigit():
        code = cleaned
        exchange = _infer_exchange(code)
    else:
        raise ValueError(f"invalid A-share symbol: {raw!r}")

    board, kind = _classify(code, exchange)
    return AStockSymbol(code=code, exchange=exchange, board=board, kind=kind)


def is_mvp_security(symbol: AStockSymbol, *, name: str) -> bool:
    normalized_name = name.strip().upper()
    risk_name = normalized_name.startswith(("ST", "*ST", "S*ST", "SST")) or "退" in normalized_name
    return symbol.kind is InstrumentKind.EQUITY and symbol.board in _MVP_BOARDS and not risk_name
