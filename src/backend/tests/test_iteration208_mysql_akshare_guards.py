"""Regression tests for REV208-07: MysqlBase & AkshareToMySql SQL/numeric/empty-DF guards."""

from __future__ import annotations

import importlib.util
import math
import sys
import types
from types import SimpleNamespace
from typing import Any

import pytest


def _install_optional_data_fetch_stubs() -> None:
    if importlib.util.find_spec("loguru") is None and "loguru" not in sys.modules:

        class _StubLogger:
            def patch(self, _fn: Any) -> _StubLogger:
                return self

            def bind(self, **_kw: Any) -> _StubLogger:
                return self

            def opt(self, **_kw: Any) -> _StubLogger:
                return self

            def level(self, name: str) -> Any:
                return SimpleNamespace(name=name)

            def remove(self, *_a: Any, **_kw: Any) -> None:
                return None

            def add(self, *_a: Any, **_kw: Any) -> int:
                return 1

            def __getattr__(self, _name: str) -> Any:
                return lambda *_a, **_kw: None

        _loguru_stub = types.ModuleType("loguru")
        _loguru_stub.logger = _StubLogger()  # type: ignore[attr-defined]
        sys.modules["loguru"] = _loguru_stub

    if importlib.util.find_spec("mysql") is None and "mysql" not in sys.modules:
        mysql_mod = types.ModuleType("mysql")
        connector_mod = types.ModuleType("mysql.connector")
        abstracts_mod = types.ModuleType("mysql.connector.abstracts")
        pooling_mod = types.ModuleType("mysql.connector.pooling")
        types_mod = types.ModuleType("mysql.connector.types")

        class _MysqlError(Exception):
            pass

        class _MySQLConnectionAbstract:
            pass

        class _MySQLCursorAbstract:
            pass

        class _PooledMySQLConnection:
            pass

        connector_mod.Error = _MysqlError  # type: ignore[attr-defined]
        connector_mod.connect = lambda **_kw: None  # type: ignore[attr-defined]
        abstracts_mod.MySQLConnectionAbstract = _MySQLConnectionAbstract  # type: ignore[attr-defined]
        abstracts_mod.MySQLCursorAbstract = _MySQLCursorAbstract  # type: ignore[attr-defined]
        pooling_mod.PooledMySQLConnection = _PooledMySQLConnection  # type: ignore[attr-defined]
        types_mod.DescriptionType = tuple  # type: ignore[attr-defined]
        types_mod.MySQLConvertibleType = Any  # type: ignore[attr-defined]
        types_mod.RowType = tuple  # type: ignore[attr-defined]
        mysql_mod.connector = connector_mod  # type: ignore[attr-defined]

        sys.modules["mysql"] = mysql_mod
        sys.modules["mysql.connector"] = connector_mod
        sys.modules["mysql.connector.abstracts"] = abstracts_mod
        sys.modules["mysql.connector.pooling"] = pooling_mod
        sys.modules["mysql.connector.types"] = types_mod

    if importlib.util.find_spec("pytz") is None and "pytz" not in sys.modules:
        pytz_stub = types.ModuleType("pytz")
        pytz_stub.timezone = lambda _tz: None  # type: ignore[attr-defined]
        sys.modules["pytz"] = pytz_stub

    if importlib.util.find_spec("pandas") is None and "pandas" not in sys.modules:
        pd_stub = types.ModuleType("pandas")

        class _Series:
            def __init__(self, values: list[Any]) -> None:
                self._values = list(values)

            def __iter__(self) -> Any:
                return iter(self._values)

            def dropna(self) -> _Series:
                return _Series([v for v in self._values if not _is_na(v)])

            def tolist(self) -> list[Any]:
                return list(self._values)

        class _DataFrame:
            def __init__(
                self,
                data: Any = None,
                columns: list[str] | None = None,
            ) -> None:
                if isinstance(data, dict):
                    self._cols = {str(k): list(v) for k, v in data.items()}
                elif isinstance(data, list) and columns is not None:
                    self._cols = {
                        c: [row[idx] for row in data] for idx, c in enumerate(columns)
                    }
                elif columns is not None:
                    self._cols = {c: [] for c in columns}
                else:
                    self._cols = {}

            @property
            def columns(self) -> list[str]:
                return list(self._cols.keys())

            @property
            def empty(self) -> bool:
                return not self._cols or len(next(iter(self._cols.values()), [])) == 0

            def __len__(self) -> int:
                return len(next(iter(self._cols.values()), []))

            def __getitem__(self, key: Any) -> Any:
                if isinstance(key, str):
                    return _Series(self._cols[key])
                return _DataFrame({c: self._cols[c] for c in key})

            def astype(self, _dtype: Any) -> _DataFrame:
                return self

            def where(self, mask: _DataFrame, other: Any = None) -> _DataFrame:
                out: dict[str, list[Any]] = {}
                for col, vals in self._cols.items():
                    mvals = mask._cols[col]
                    out[col] = [v if m else other for v, m in zip(vals, mvals, strict=False)]
                return _DataFrame(out)

            @property
            def values(self) -> Any:
                rows = [
                    [self._cols[c][i] for c in self.columns]
                    for i in range(len(self))
                ]
                return SimpleNamespace(tolist=lambda: rows)

            def copy(self) -> _DataFrame:
                return _DataFrame({k: list(v) for k, v in self._cols.items()})

            def insert(self, _loc: int, column: str, value: list[Any]) -> None:
                self._cols = {column: list(value), **self._cols}

        def _is_na(val: Any) -> bool:
            return val is None or (isinstance(val, float) and math.isnan(val))

        def _notnull(df: _DataFrame) -> _DataFrame:
            return _DataFrame(
                {c: [not _is_na(v) for v in vals] for c, vals in df._cols.items()}
            )

        def _concat(frames: list[_DataFrame], ignore_index: bool = False) -> _DataFrame:
            del ignore_index
            merged: dict[str, list[Any]] = {}
            for frame in frames:
                for col, vals in frame._cols.items():
                    merged.setdefault(col, []).extend(vals)
            return _DataFrame(merged)

        pd_stub.DataFrame = _DataFrame  # type: ignore[attr-defined]
        pd_stub.Series = _Series  # type: ignore[attr-defined]
        pd_stub.isna = _is_na  # type: ignore[attr-defined]
        pd_stub.notnull = _notnull  # type: ignore[attr-defined]
        pd_stub.concat = _concat  # type: ignore[attr-defined]
        pd_stub.Timestamp = type("Timestamp", (), {})  # type: ignore[attr-defined]
        pd_stub.api = SimpleNamespace(  # type: ignore[attr-defined]
            types=SimpleNamespace(
                is_bool_dtype=lambda _s: False,
                is_integer_dtype=lambda _s: False,
                is_float_dtype=lambda _s: False,
                is_datetime64_any_dtype=lambda _s: False,
            )
        )
        sys.modules["pandas"] = pd_stub

    if importlib.util.find_spec("akshare") is None and "akshare" not in sys.modules:
        sys.modules["akshare"] = types.ModuleType("akshare")

    if importlib.util.find_spec("requests") is None and "requests" not in sys.modules:
        req_stub = types.ModuleType("requests")
        req_stub.exceptions = SimpleNamespace(  # type: ignore[attr-defined]
            Timeout=TimeoutError,
            RequestException=Exception,
        )
        req_stub.Session = lambda: SimpleNamespace()  # type: ignore[attr-defined]
        sys.modules["requests"] = req_stub


_install_optional_data_fetch_stubs()

import pandas as pd  # noqa: E402
from app.data_fetch.core.mysql_base import MysqlBase  # noqa: E402
from app.data_fetch.providers.akshare_to_mysql import AkshareToMySql  # noqa: E402


def test_parse_numeric_accepts_finite_numbers_and_rejects_non_finite_or_bool() -> None:
    service = MysqlBase({})
    assert service.parse_numeric("1,234.50") == 1234.5
    assert service.parse_numeric(-42) == -42.0
    assert service.parse_numeric(None) is None
    assert service.parse_numeric("") is None
    assert service.parse_numeric("   ") is None
    assert service.parse_numeric(True) is None
    assert service.parse_numeric("inf") is None
    assert service.parse_numeric("-Infinity") is None
    assert service.parse_numeric(float("inf")) is None
    assert service.parse_numeric(float("nan")) is None


def test_get_data_by_columns_and_insert_data_validate_and_quote_identifiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executed_queries: list[str] = []

    class FakeCursor:
        description = [("order",)]

        def execute(self, sql: str, params: Any = ()) -> None:
            del params
            executed_queries.append(sql)

        def executemany(self, sql: str, _data: Any) -> None:
            executed_queries.append(sql)

        def fetchall(self) -> list[tuple[Any, ...]]:
            return [("ok",)]

        def close(self) -> None:
            return None

    class FakeConn:
        def cursor(self) -> FakeCursor:
            return FakeCursor()

        def commit(self) -> None:
            return None

        def rollback(self) -> None:
            return None

    service = MysqlBase({})
    service.connection = FakeConn()  # type: ignore[assignment]
    service.cursor = FakeCursor()  # type: ignore[assignment]
    monkeypatch.setattr(service, "connect_db", lambda: None)
    monkeypatch.setattr(service, "disconnect_db", lambda: None)

    df = service.get_data_by_columns("TRADE_LOG", ["order"])
    assert len(df) == 1
    assert executed_queries[-1] == "SELECT `order` FROM `TRADE_LOG`"

    with pytest.raises(ValueError, match="Invalid SQL table name"):
        service.get_data_by_columns("TRADE_LOG; DROP TABLE users", ["order"])

    with pytest.raises(ValueError, match="Invalid SQL column name"):
        service.get_data_by_columns("TRADE_LOG", ["order; --"])

    with pytest.raises(ValueError, match="Invalid SQL table name"):
        service.insert_data(pd.DataFrame({"order": ["x"]}), "bad`table", ["order"])

    with pytest.raises(ValueError, match="Invalid SQL column name"):
        service.insert_data(pd.DataFrame({"order": ["x"]}), "TRADE_LOG", ["bad`col"])


def test_akshare_inherits_mysql_base_methods_and_validates_save_to_mysql() -> None:
    assert "get_data_by_columns" not in AkshareToMySql.__dict__
    assert "parse_numeric" not in AkshareToMySql.__dict__

    provider = AkshareToMySql({})
    with pytest.raises(ValueError, match="Invalid SQL table name"):
        provider.save_to_mysql(pd.DataFrame({"A": [1]}), "BAD TABLE;--")


def test_get_current_futures_contract_list_handles_none_empty_and_batches_concat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = AkshareToMySql({})
    monkeypatch.setattr("app.data_fetch.providers.akshare_to_mysql.time.sleep", lambda _s: None)

    monkeypatch.setattr(provider, "fetch_ak_data", lambda *_a, **_kw: None)
    assert provider.get_current_futures_contract_list() == []

    monkeypatch.setattr(provider, "fetch_ak_data", lambda *_a, **_kw: pd.DataFrame())
    assert provider.get_current_futures_contract_list() == []

    responses: dict[tuple[Any, ...], Any] = {
        ("futures_symbol_mark",): pd.DataFrame({"symbol": ["沪铜", "", "螺纹钢"]}),
        ("futures_zh_realtime", "沪铜"): pd.DataFrame({"symbol": ["CU2612", "CU2701"]}),
        ("futures_zh_realtime", "螺纹钢"): None,
    }
    monkeypatch.setattr(provider, "fetch_ak_data", lambda *args: responses.get(args))
    assert provider.get_current_futures_contract_list() == ["CU2612", "CU2701"]
