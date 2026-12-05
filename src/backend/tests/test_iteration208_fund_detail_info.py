"""Regression tests for FundDetailInfoXq safety and empty-table guards (REV208-16)."""

from __future__ import annotations

import ast
import importlib.machinery
import importlib.util
import json
import logging
import math
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any


def _install_optional_data_fetch_stubs() -> None:
    if "loguru" not in sys.modules and importlib.util.find_spec("loguru") is None:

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

        loguru_stub = types.ModuleType("loguru")
        loguru_stub.__spec__ = importlib.machinery.ModuleSpec("loguru", loader=None)
        loguru_stub.logger = _StubLogger()  # type: ignore[attr-defined]
        sys.modules["loguru"] = loguru_stub

    if "mysql" not in sys.modules and importlib.util.find_spec("mysql") is None:
        mysql_mod = types.ModuleType("mysql")
        mysql_mod.__spec__ = importlib.machinery.ModuleSpec("mysql", loader=None)
        connector_mod = types.ModuleType("mysql.connector")
        connector_mod.__spec__ = importlib.machinery.ModuleSpec("mysql.connector", loader=None)
        abstracts_mod = types.ModuleType("mysql.connector.abstracts")
        abstracts_mod.__spec__ = importlib.machinery.ModuleSpec(
            "mysql.connector.abstracts", loader=None
        )
        pooling_mod = types.ModuleType("mysql.connector.pooling")
        pooling_mod.__spec__ = importlib.machinery.ModuleSpec(
            "mysql.connector.pooling", loader=None
        )
        types_mod = types.ModuleType("mysql.connector.types")
        types_mod.__spec__ = importlib.machinery.ModuleSpec("mysql.connector.types", loader=None)

        connector_mod.Error = type("_MysqlError", (Exception,), {})  # type: ignore[attr-defined]
        connector_mod.connect = lambda **_kw: None  # type: ignore[attr-defined]
        abstracts_mod.MySQLConnectionAbstract = object  # type: ignore[attr-defined]
        abstracts_mod.MySQLCursorAbstract = object  # type: ignore[attr-defined]
        pooling_mod.PooledMySQLConnection = object  # type: ignore[attr-defined]
        types_mod.DescriptionType = tuple  # type: ignore[attr-defined]
        types_mod.MySQLConvertibleType = Any  # type: ignore[attr-defined]
        types_mod.RowType = tuple  # type: ignore[attr-defined]
        mysql_mod.connector = connector_mod  # type: ignore[attr-defined]

        sys.modules["mysql"] = mysql_mod
        sys.modules["mysql.connector"] = connector_mod
        sys.modules["mysql.connector.abstracts"] = abstracts_mod
        sys.modules["mysql.connector.pooling"] = pooling_mod
        sys.modules["mysql.connector.types"] = types_mod

    if "pytz" not in sys.modules and importlib.util.find_spec("pytz") is None:
        pytz_stub = types.ModuleType("pytz")
        pytz_stub.__spec__ = importlib.machinery.ModuleSpec("pytz", loader=None)
        pytz_stub.timezone = lambda _tz: None  # type: ignore[attr-defined]
        sys.modules["pytz"] = pytz_stub

    if "numpy" not in sys.modules and importlib.util.find_spec("numpy") is None:
        np_stub = types.ModuleType("numpy")
        np_stub.__spec__ = importlib.machinery.ModuleSpec("numpy", loader=None)
        np_stub.nan = float("nan")  # type: ignore[attr-defined]
        np_stub.ndarray = type("_NdArray", (), {})  # type: ignore[attr-defined]
        np_stub.bool_ = bool  # type: ignore[attr-defined]
        np_stub.isscalar = lambda obj: isinstance(  # type: ignore[attr-defined]
            obj, (int, float, complex, bool, str, bytes)
        )
        sys.modules["numpy"] = np_stub

    if "pandas" not in sys.modules and importlib.util.find_spec("pandas") is None:
        pd_stub = types.ModuleType("pandas")
        pd_stub.__spec__ = importlib.machinery.ModuleSpec("pandas", loader=None)
        na_sentinel = object()

        def _is_na(val: Any) -> bool:
            return (
                val is None
                or val is na_sentinel
                or (isinstance(val, float) and math.isnan(val))
            )

        class _IlocIndexer:
            def __init__(self, values: list[Any]) -> None:
                self._values = values

            def __getitem__(self, idx: int) -> Any:
                return self._values[idx]

        class _Series:
            def __init__(self, values: list[Any]) -> None:
                self._values = list(values)

            def __iter__(self) -> Any:
                return iter(self._values)

            @property
            def iloc(self) -> _IlocIndexer:
                return _IlocIndexer(self._values)

            def dropna(self) -> _Series:
                return _Series([v for v in self._values if not _is_na(v)])

            def astype(self, dtype: Any) -> _Series:
                if dtype is str:
                    return _Series([str(v) for v in self._values])
                return self

            def tolist(self) -> list[Any]:
                return list(self._values)

        class _IndexedFrame:
            def __init__(self, index_vals: list[Any], cols: dict[str, list[Any]]) -> None:
                self._index = index_vals
                self._cols = cols

            def __getitem__(self, col: str) -> dict[Any, Any]:
                return dict(zip(self._index, self._cols[col], strict=False))

        class _DataFrame:
            def __init__(self, data: Any = None, columns: list[str] | None = None) -> None:
                if isinstance(data, dict):
                    self._cols = {str(k): list(v) for k, v in data.items()}
                elif isinstance(data, list) and data and isinstance(data[0], dict):
                    keys = list(dict.fromkeys(k for row in data for k in row))
                    self._cols = {str(k): [row.get(k) for row in data] for k in keys}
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

            def __setitem__(self, key: str, value: Any) -> None:
                length = len(self)
                if isinstance(value, list):
                    self._cols[key] = list(value)
                else:
                    self._cols[key] = [value for _ in range(max(length, 1))]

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
                rows = [[self._cols[c][i] for c in self.columns] for i in range(len(self))]
                return SimpleNamespace(tolist=lambda: rows)

            def copy(self) -> _DataFrame:
                return _DataFrame({k: list(v) for k, v in self._cols.items()})

            def insert(self, _loc: int, column: str, value: list[Any]) -> None:
                self._cols = {column: list(value), **self._cols}

            def set_index(self, col: str) -> _IndexedFrame:
                idx = self._cols[col]
                rest = {k: v for k, v in self._cols.items() if k != col}
                return _IndexedFrame(idx, rest)

            def rename(
                self,
                columns: dict[str, str] | None = None,
                inplace: bool = False,
            ) -> _DataFrame | None:
                mapping = columns or {}
                renamed = {mapping.get(k, k): list(v) for k, v in self._cols.items()}
                if inplace:
                    self._cols = renamed
                    return None
                return _DataFrame(renamed)

            def replace(self, mapping: dict[Any, Any]) -> _DataFrame:
                replace_na = any(_is_na(k) for k in mapping)
                out: dict[str, list[Any]] = {}
                for col, vals in self._cols.items():
                    out[col] = [
                        None
                        if (replace_na and _is_na(v))
                        else mapping.get(v, v)
                        for v in vals
                    ]
                return _DataFrame(out)

        def _notnull(df: _DataFrame) -> _DataFrame:
            return _DataFrame(
                {c: [not _is_na(v) for v in vals] for c, vals in df._cols.items()}
            )

        def _concat(frames: list[_DataFrame], ignore_index: bool = False) -> _DataFrame:
            del ignore_index
            all_cols = list(dict.fromkeys(c for f in frames for c in f.columns))
            merged: dict[str, list[Any]] = {c: [] for c in all_cols}
            for frame in frames:
                n_rows = len(frame)
                for col in all_cols:
                    merged[col].extend(frame._cols.get(col, [None] * n_rows))
            return _DataFrame(merged)

        def _to_numeric(val: Any, errors: str = "raise") -> Any:
            try:
                return float(val)
            except (TypeError, ValueError):
                if errors == "coerce":
                    return float("nan")
                raise

        pd_stub.DataFrame = _DataFrame  # type: ignore[attr-defined]
        pd_stub.Series = _Series  # type: ignore[attr-defined]
        pd_stub.NA = na_sentinel  # type: ignore[attr-defined]
        pd_stub.isna = _is_na  # type: ignore[attr-defined]
        pd_stub.notnull = _notnull  # type: ignore[attr-defined]
        pd_stub.concat = _concat  # type: ignore[attr-defined]
        pd_stub.to_numeric = _to_numeric  # type: ignore[attr-defined]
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

    if "akshare" not in sys.modules and importlib.util.find_spec("akshare") is None:
        ak_stub = types.ModuleType("akshare")
        ak_stub.__spec__ = importlib.machinery.ModuleSpec("akshare", loader=None)
        sys.modules["akshare"] = ak_stub

    if "requests" not in sys.modules and importlib.util.find_spec("requests") is None:
        req_stub = types.ModuleType("requests")
        req_stub.__spec__ = importlib.machinery.ModuleSpec("requests", loader=None)
        req_stub.exceptions = SimpleNamespace(  # type: ignore[attr-defined]
            Timeout=TimeoutError,
            RequestException=Exception,
        )
        req_stub.Session = lambda: SimpleNamespace()  # type: ignore[attr-defined]
        sys.modules["requests"] = req_stub


_install_optional_data_fetch_stubs()

import pandas as pd  # noqa: E402
from app.data_fetch.scripts.funds.weekly.fund_detail_info import (  # noqa: E402
    FundDetailInfoXq,
)


def test_fund_detail_info_contains_zero_pickle_imports() -> None:
    script_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "data_fetch"
        / "scripts"
        / "funds"
        / "weekly"
        / "fund_detail_info.py"
    )
    tree = ast.parse(script_path.read_text(encoding="utf-8"))
    imported_names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    assert "pickle" not in imported_names


def test_fund_detail_info_handles_empty_tables_none_ak_and_json_cache(
    tmp_path: Path, monkeypatch: Any
) -> None:
    workdir = tmp_path / "cwd"
    workdir.mkdir()
    monkeypatch.chdir(workdir)
    cache_file = tmp_path / "cache" / "lost_codes.json"

    saved_batches: list[tuple[Any, str]] = []
    disconnected: list[bool] = []

    updater = FundDetailInfoXq(
        db_config={},
        logger=logging.getLogger("test.fund_detail"),
        lost_codes_path=cache_file,
    )
    updater.table_exists = lambda _name: True  # type: ignore[method-assign]
    updater.disconnect_db = lambda: disconnected.append(True)  # type: ignore[method-assign]

    def _record_save(df: Any, tbl: str) -> None:
        saved_batches.append((df, tbl))

    updater.save_data = _record_save  # type: ignore[method-assign]

    # Case 1: Empty FUND_BASIC_INFO_EM returns empty DataFrame with no columns -> no KeyError
    updater.get_data_by_columns = lambda _tbl, _cols: pd.DataFrame()  # type: ignore[method-assign]
    updater.run()
    assert saved_batches == []
    assert disconnected == [True]
    assert list(workdir.iterdir()) == []

    # Case 2: Newly created empty FUND_DETAIL_INFO_XQ (no columns), one None return,
    # one failing symbol (recorded in JSON cache), and one valid symbol.
    def fake_get_columns(table_name: str, _cols: list[str]) -> Any:
        if table_name == "FUND_BASIC_INFO_EM":
            return pd.DataFrame({"FUND_CODE": ["000001", "000002", "000003"]})
        return pd.DataFrame()

    def fake_fetch(_func_name: str, symbol: str) -> Any:
        if symbol == "000001":
            return None
        if symbol == "000002":
            raise RuntimeError("upstream timeout")
        return pd.DataFrame(
            {
                "item": ["基金代码", "基金名称", "最新规模"],
                "value": ["000003", "测试混合A", "12.50亿"],
            }
        )

    updater.get_data_by_columns = fake_get_columns  # type: ignore[method-assign]
    updater.fetch_ak_data = fake_fetch  # type: ignore[method-assign]
    updater.run()

    assert len(saved_batches) == 1
    saved_df, saved_table = saved_batches[0]
    assert saved_table == "FUND_DETAIL_INFO_XQ"
    assert saved_df["FUND_CODE"].tolist() == ["000003"]
    assert float(saved_df["LATEST_SCALE"].iloc[0]) == 12.50
    assert json.loads(cache_file.read_text(encoding="utf-8")) == ["000002"]
    assert list(workdir.iterdir()) == []
