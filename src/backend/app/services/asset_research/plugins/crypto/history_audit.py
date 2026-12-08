"""Read-only per-key crypto historical gap audit aligned with `crypto_full_history_recovery`."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from app.services.asset_research.plugins.crypto.universe import (
    CryptoAssetLifecycleSpec,
    CryptoPitUniverseRegistry,
    CryptoSourceLicensePolicy,
)

INTERVAL_MS: Final[Mapping[str, int]] = {"1d": 86_400_000, "1h": 3_600_000}
INTERVAL_TABLES: Final[Mapping[str, str]] = {
    "1d": "CRYPTO_DAILY_MARKET",
    "1h": "CRYPTO_HOURLY_MARKET",
}

GapBucket = Literal[
    "closed",
    "source_absent",
    "archive_invalid_bar",
    "unresolved_coverage",
]
GapEdge = Literal["head", "middle", "tail"]


def _ms_to_iso_utc(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class AuditedArchiveBar:
    """One raw bar observed in warehouse or archive keyset audit (never fabricated)."""

    open_time_ms: int
    close_time_ms: int | None
    open_price: float | None
    high_price: float | None
    low_price: float | None
    close_price: float | None
    volume: float | None

    @property
    def is_valid(self) -> bool:
        if self.close_time_ms is not None and self.close_time_ms <= self.open_time_ms:
            return False
        for px in (self.open_price, self.high_price, self.low_price, self.close_price):
            if px is None or px <= 0.0:
                return False
        if self.high_price is not None and self.low_price is not None:
            if self.high_price < self.low_price:
                return False
        if self.volume is not None and self.volume < 0.0:
            return False
        return True


class PerKeyAuditBackend(Protocol):
    """Read-only keyset & source-absence evidence provider for per-pair historical audit."""

    def fetch_bars(
        self,
        *,
        venue: str,
        table: str,
        symbol: str,
        start_open_ms: int,
        end_open_ms: int,
    ) -> Sequence[AuditedArchiveBar]: ...

    def evidenced_source_absent_open_times(
        self,
        *,
        venue: str,
        symbol: str,
        interval: str,
        start_open_ms: int,
        end_open_ms: int,
    ) -> frozenset[int]: ...


@dataclass(frozen=True, slots=True)
class GapRangeSegment:
    """Contiguous run of non-closed expected bar instants classified by edge and bucket."""

    start_open_ms: int
    end_open_ms: int
    start_utc: str
    end_utc: str
    bar_count: int
    edge: GapEdge
    classification: Literal["source_absent", "archive_invalid_bar", "unresolved_coverage"]


@dataclass(frozen=True, slots=True)
class PairIntervalGapAudit:
    """Per-(venue, symbol, interval) keyset audit record matching Iteration 203/209 taxonomy."""

    venue: str
    source_id: str
    asset_code: str
    symbol: str
    interval: str
    table: str
    listing_boundary: str
    source_first_open_ms: int
    source_first_open_utc: str
    effective_end_open_ms: int
    effective_end_open_utc: str
    termination_open_ms: int | None
    terminal_reason: str | None
    expected_bars: int
    closed_bars: int
    source_absent_bars: int
    archive_invalid_bars: int
    unresolved_coverage_bars: int
    head_gap_bars: int
    middle_gap_bars: int
    tail_gap_bars: int
    fabricated_bars: int
    gap_ranges: tuple[GapRangeSegment, ...]


@dataclass(frozen=True, slots=True)
class CryptoFullHistoryAuditReport:
    """Deterministic E4 pre-audit ledger over all candidate pairs for 1d and 1h."""

    schema_version: str
    generated_at_utc: str
    audit_cutoff_utc: str
    total_pairs_audited: int
    total_expected_bars: int
    total_closed_bars: int
    total_source_absent_bars: int
    total_archive_invalid_bars: int
    total_unresolved_coverage_bars: int
    fabricated_bars: int
    pair_audits: tuple[PairIntervalGapAudit, ...]
    report_sha256: str

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["pair_audits"] = [
            {
                **asdict(item),
                "gap_ranges": [asdict(seg) for seg in item.gap_ranges],
            }
            for item in self.pair_audits
        ]
        return payload


class EmptyWarehouseAuditBackend:
    """Honest offline read-only seam when live MySQL warehouse is detached in local CI."""

    def fetch_bars(
        self,
        *,
        venue: str,
        table: str,
        symbol: str,
        start_open_ms: int,
        end_open_ms: int,
    ) -> Sequence[AuditedArchiveBar]:
        return ()

    def evidenced_source_absent_open_times(
        self,
        *,
        venue: str,
        symbol: str,
        interval: str,
        start_open_ms: int,
        end_open_ms: int,
    ) -> frozenset[int]:
        return frozenset()


def _align_floor(epoch_ms: int, step_ms: int) -> int:
    return (epoch_ms // step_ms) * step_ms


def audit_single_pair_interval(
    *,
    spec: CryptoAssetLifecycleSpec,
    interval: str,
    venue: str,
    source_id: str,
    cutoff_ms: int,
    backend: PerKeyAuditBackend,
    license_policy: CryptoSourceLicensePolicy,
) -> PairIntervalGapAudit:
    """Audit every expected `OPEN_TIME_MS` slot from evidenced listing to delisting/cutoff."""
    if interval not in INTERVAL_MS:
        raise ValueError(f"Unsupported crypto audit interval: {interval}")
    license_policy.require_authorized(
        source_id=source_id,
        as_of_at=_ms_to_iso_utc(cutoff_ms),
        purposes=("HISTORICAL_TRAINING", "PUBLIC_RESEARCH"),
    )

    step_ms = INTERVAL_MS[interval]
    table = INTERVAL_TABLES[interval]
    raw_first_ms = spec.first_open_ms_by_interval[interval]
    first_open_ms = _align_floor(raw_first_ms, step_ms)

    term_ms = spec.termination_open_ms_by_interval.get(interval)
    # Last closed bar open instant must satisfy open_ms + step_ms <= cutoff_ms
    last_closed_by_cutoff = _align_floor(cutoff_ms - step_ms, step_ms)
    if term_ms is not None:
        effective_end_ms = min(_align_floor(term_ms, step_ms), last_closed_by_cutoff)
    else:
        effective_end_ms = last_closed_by_cutoff

    if effective_end_ms < first_open_ms:
        return PairIntervalGapAudit(
            venue=venue.upper(),
            source_id=source_id,
            asset_code=spec.asset_code,
            symbol=spec.symbol,
            interval=interval,
            table=table,
            listing_boundary=spec.listing_boundary,
            source_first_open_ms=first_open_ms,
            source_first_open_utc=_ms_to_iso_utc(first_open_ms),
            effective_end_open_ms=effective_end_ms,
            effective_end_open_utc=_ms_to_iso_utc(max(0, effective_end_ms)),
            termination_open_ms=term_ms,
            terminal_reason=spec.terminal_reason,
            expected_bars=0,
            closed_bars=0,
            source_absent_bars=0,
            archive_invalid_bars=0,
            unresolved_coverage_bars=0,
            head_gap_bars=0,
            middle_gap_bars=0,
            tail_gap_bars=0,
            fabricated_bars=0,
            gap_ranges=(),
        )

    observed_rows = backend.fetch_bars(
        venue=venue.upper(),
        table=table,
        symbol=spec.symbol,
        start_open_ms=first_open_ms,
        end_open_ms=effective_end_ms,
    )
    absent_evidence = backend.evidenced_source_absent_open_times(
        venue=venue.upper(),
        symbol=spec.symbol,
        interval=interval,
        start_open_ms=first_open_ms,
        end_open_ms=effective_end_ms,
    )

    by_open: dict[int, AuditedArchiveBar] = {}
    for bar in observed_rows:
        aligned = _align_floor(bar.open_time_ms, step_ms)
        if first_open_ms <= aligned <= effective_end_ms:
            by_open[aligned] = bar

    expected_count = ((effective_end_ms - first_open_ms) // step_ms) + 1
    closed_bars = 0
    source_absent_bars = 0
    archive_invalid_bars = 0
    unresolved_bars = 0

    non_closed_points: list[
        tuple[int, Literal["source_absent", "archive_invalid_bar", "unresolved_coverage"]]
    ] = []
    first_closed_ms: int | None = None
    last_closed_ms: int | None = None

    # For large multi-year hourly spans with 0 rows (detached warehouse), fast-path contiguous range
    if not by_open and not absent_evidence:
        unresolved_bars = expected_count
        seg = GapRangeSegment(
            start_open_ms=first_open_ms,
            end_open_ms=effective_end_ms,
            start_utc=_ms_to_iso_utc(first_open_ms),
            end_utc=_ms_to_iso_utc(effective_end_ms),
            bar_count=expected_count,
            edge="head",
            classification="unresolved_coverage",
        )
        return PairIntervalGapAudit(
            venue=venue.upper(),
            source_id=source_id,
            asset_code=spec.asset_code,
            symbol=spec.symbol,
            interval=interval,
            table=table,
            listing_boundary=spec.listing_boundary,
            source_first_open_ms=first_open_ms,
            source_first_open_utc=_ms_to_iso_utc(first_open_ms),
            effective_end_open_ms=effective_end_ms,
            effective_end_open_utc=_ms_to_iso_utc(effective_end_ms),
            termination_open_ms=term_ms,
            terminal_reason=spec.terminal_reason,
            expected_bars=expected_count,
            closed_bars=0,
            source_absent_bars=0,
            archive_invalid_bars=0,
            unresolved_coverage_bars=unresolved_bars,
            head_gap_bars=expected_count,
            middle_gap_bars=0,
            tail_gap_bars=0,
            fabricated_bars=0,
            gap_ranges=(seg,),
        )

    cur = first_open_ms
    while cur <= effective_end_ms:
        candidate_bar = by_open.get(cur)
        if candidate_bar is not None and candidate_bar.is_valid:
            closed_bars += 1
            if first_closed_ms is None:
                first_closed_ms = cur
            last_closed_ms = cur
        elif candidate_bar is not None and not candidate_bar.is_valid:
            archive_invalid_bars += 1
            non_closed_points.append((cur, "archive_invalid_bar"))
        elif cur in absent_evidence:
            source_absent_bars += 1
            non_closed_points.append((cur, "source_absent"))
        else:
            unresolved_bars += 1
            non_closed_points.append((cur, "unresolved_coverage"))
        cur += step_ms

    head_gap_bars = 0
    middle_gap_bars = 0
    tail_gap_bars = 0
    segments: list[GapRangeSegment] = []

    if non_closed_points:
        run_start, run_cls = non_closed_points[0]
        run_end = run_start
        run_len = 1

        def _flush(
            s_ms: int,
            e_ms: int,
            count: int,
            cls_name: Literal["source_absent", "archive_invalid_bar", "unresolved_coverage"],
        ) -> None:
            nonlocal head_gap_bars, middle_gap_bars, tail_gap_bars
            if first_closed_ms is None or e_ms < first_closed_ms:
                edge: GapEdge = "head"
                head_gap_bars += count
            elif last_closed_ms is not None and s_ms > last_closed_ms:
                edge = "tail"
                tail_gap_bars += count
            else:
                edge = "middle"
                middle_gap_bars += count
            segments.append(
                GapRangeSegment(
                    start_open_ms=s_ms,
                    end_open_ms=e_ms,
                    start_utc=_ms_to_iso_utc(s_ms),
                    end_utc=_ms_to_iso_utc(e_ms),
                    bar_count=count,
                    edge=edge,
                    classification=cls_name,
                )
            )

        for pt_ms, pt_cls in non_closed_points[1:]:
            if pt_ms == run_end + step_ms and pt_cls == run_cls:
                run_end = pt_ms
                run_len += 1
            else:
                _flush(run_start, run_end, run_len, run_cls)
                run_start, run_end, run_len, run_cls = pt_ms, pt_ms, 1, pt_cls
        _flush(run_start, run_end, run_len, run_cls)

    return PairIntervalGapAudit(
        venue=venue.upper(),
        source_id=source_id,
        asset_code=spec.asset_code,
        symbol=spec.symbol,
        interval=interval,
        table=table,
        listing_boundary=spec.listing_boundary,
        source_first_open_ms=first_open_ms,
        source_first_open_utc=_ms_to_iso_utc(first_open_ms),
        effective_end_open_ms=effective_end_ms,
        effective_end_open_utc=_ms_to_iso_utc(effective_end_ms),
        termination_open_ms=term_ms,
        terminal_reason=spec.terminal_reason,
        expected_bars=expected_count,
        closed_bars=closed_bars,
        source_absent_bars=source_absent_bars,
        archive_invalid_bars=archive_invalid_bars,
        unresolved_coverage_bars=unresolved_bars,
        head_gap_bars=head_gap_bars,
        middle_gap_bars=middle_gap_bars,
        tail_gap_bars=tail_gap_bars,
        fabricated_bars=0,
        gap_ranges=tuple(segments),
    )


def run_per_key_crypto_history_audit(
    *,
    universe: CryptoPitUniverseRegistry,
    license_policy: CryptoSourceLicensePolicy,
    backend: PerKeyAuditBackend | None = None,
    audit_cutoff_at: datetime | str = "2026-12-08T00:00:00Z",
    venue: str = "BINANCE",
    source_id: str = "binance_public_spot_archive",
    intervals: Sequence[str] = ("1d", "1h"),
    asset_codes: Sequence[str] | None = None,
) -> CryptoFullHistoryAuditReport:
    """Run read-only per-key historical gap audit across candidate pairs (1d and 1h)."""
    active_backend = backend or EmptyWarehouseAuditBackend()
    cutoff_text = (
        audit_cutoff_at
        if isinstance(audit_cutoff_at, str)
        else audit_cutoff_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    )
    dt_cutoff = datetime.fromisoformat(cutoff_text.replace("Z", "+00:00")).astimezone(UTC)
    cutoff_ms = int(dt_cutoff.timestamp() * 1000)

    selected_specs = (
        [universe.get_asset(c) for c in asset_codes]
        if asset_codes is not None
        else list(universe.all_assets)
    )
    audits: list[PairIntervalGapAudit] = []
    for spec in selected_specs:
        if spec is None:
            continue
        for interval in intervals:
            if interval not in spec.first_open_ms_by_interval:
                continue
            audits.append(
                audit_single_pair_interval(
                    spec=spec,
                    interval=interval,
                    venue=venue,
                    source_id=source_id,
                    cutoff_ms=cutoff_ms,
                    backend=active_backend,
                    license_policy=license_policy,
                )
            )

    total_expected = sum(a.expected_bars for a in audits)
    total_closed = sum(a.closed_bars for a in audits)
    total_absent = sum(a.source_absent_bars for a in audits)
    total_invalid = sum(a.archive_invalid_bars for a in audits)
    total_unresolved = sum(a.unresolved_coverage_bars for a in audits)
    fabricated = sum(a.fabricated_bars for a in audits)
    if fabricated != 0:
        raise RuntimeError("Invariant violation: fabricated_bars must always equal 0")

    canonical_body = json.dumps(
        [
            {
                "venue": a.venue,
                "symbol": a.symbol,
                "interval": a.interval,
                "expected": a.expected_bars,
                "closed": a.closed_bars,
                "absent": a.source_absent_bars,
                "invalid": a.archive_invalid_bars,
                "unresolved": a.unresolved_coverage_bars,
                "fabricated": a.fabricated_bars,
            }
            for a in audits
        ],
        sort_keys=True,
        separators=(",", ":"),
    )
    report_hash = hashlib.sha256(canonical_body.encode("utf-8")).hexdigest()
    return CryptoFullHistoryAuditReport(
        schema_version="crypto-per-key-gap-audit-v1",
        generated_at_utc=dt_cutoff.isoformat().replace("+00:00", "Z"),
        audit_cutoff_utc=dt_cutoff.isoformat().replace("+00:00", "Z"),
        total_pairs_audited=len(audits),
        total_expected_bars=total_expected,
        total_closed_bars=total_closed,
        total_source_absent_bars=total_absent,
        total_archive_invalid_bars=total_invalid,
        total_unresolved_coverage_bars=total_unresolved,
        fabricated_bars=0,
        pair_audits=tuple(audits),
        report_sha256=report_hash,
    )


def write_per_key_gap_audit_report(report: CryptoFullHistoryAuditReport, output_path: Path) -> Path:
    """Persist the deterministic JSON gap-audit artifact to disk."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output_path
