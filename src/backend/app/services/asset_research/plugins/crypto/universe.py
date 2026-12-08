"""Point-in-time crypto universe visibility and Fail-Closed data-source license governance."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

REPO_ROOT = Path(__file__).resolve().parents[7]
DEFAULT_PIT_UNIVERSE_PATH = REPO_ROOT / "config" / "crypto_pit_universe.json"
DEFAULT_APPROVED_MANIFEST_PATH = REPO_ROOT / "config" / "asset_research_approved_manifest.json"

CryptoLicensePurpose = Literal["HISTORICAL_TRAINING", "PUBLIC_RESEARCH"]


def _parse_utc(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


class CryptoUniverseGovernanceError(ValueError):
    """Raised when a license or PIT lookahead constraint fails closed."""

    def __init__(self, reason_code: str, message: str = "") -> None:
        self.reason_code = reason_code
        super().__init__(f"{reason_code}: {message}" if message else reason_code)


@dataclass(frozen=True, slots=True)
class CryptoSourceLicenseEntry:
    """Immutable server-owned license record for one historical/live crypto data source."""

    source_id: str
    venue: str
    license_status: str
    allowed_uses: frozenset[str]
    effective_from: datetime
    effective_to: datetime | None = None
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class CryptoLicenseVerdict:
    """Result of evaluating a source license at a historical or live cutoff."""

    source_id: str
    authorized: bool
    reason_code: str | None
    allowed_uses: tuple[str, ...]


class CryptoSourceLicensePolicy:
    """Fail-Closed license gate verifying historical training & public research rights."""

    _APPROVED_LICENSES = frozenset({"APPROVED", "RESEARCH_APPROVED"})
    _RESEARCH_USES = frozenset({"RESEARCH", "RESEARCH_ONLY", "DERIVED_RESEARCH"})
    _TRAINING_USES = frozenset({"HISTORICAL_TRAINING", "MODEL_TRAINING"})

    def __init__(self, entries: Sequence[CryptoSourceLicenseEntry]) -> None:
        self._by_source: dict[str, CryptoSourceLicenseEntry] = {
            entry.source_id.strip(): entry for entry in entries if entry.source_id.strip()
        }
        self._by_venue: dict[str, list[CryptoSourceLicenseEntry]] = {}
        for entry in self._by_source.values():
            venue_key = entry.venue.strip().upper()
            if venue_key:
                self._by_venue.setdefault(venue_key, []).append(entry)

    @classmethod
    def from_config_files(
        cls,
        *,
        pit_universe_path: Path = DEFAULT_PIT_UNIVERSE_PATH,
        approved_manifest_path: Path = DEFAULT_APPROVED_MANIFEST_PATH,
    ) -> CryptoSourceLicensePolicy:
        entries: dict[str, CryptoSourceLicenseEntry] = {}
        if approved_manifest_path.exists():
            manifest = json.loads(approved_manifest_path.read_text(encoding="utf-8"))
            for raw in manifest.get("source_registry", []):
                asset_types = {str(x).lower() for x in raw.get("asset_types", [])}
                if "crypto" not in asset_types:
                    continue
                sid = str(raw["source_id"]).strip()
                venue = str(raw.get("venue") or sid.split("_")[0]).strip().upper()
                if "okx" in sid.lower():
                    venue = "OKX"
                elif "binance" in sid.lower():
                    venue = "BINANCE"
                elif "coinbase" in sid.lower():
                    venue = "COINBASE"
                entries[sid] = CryptoSourceLicenseEntry(
                    source_id=sid,
                    venue=venue,
                    license_status=str(raw.get("license_status") or "UNKNOWN").upper(),
                    allowed_uses=frozenset(str(u).upper() for u in (raw.get("allowed_uses") or [])),
                    effective_from=_parse_utc(raw["effective_from"]),
                    effective_to=(
                        _parse_utc(raw["effective_to"]) if raw.get("effective_to") else None
                    ),
                    enabled=bool(raw.get("enabled", True)),
                )
        if pit_universe_path.exists():
            pit_doc = json.loads(pit_universe_path.read_text(encoding="utf-8"))
            for raw in pit_doc.get("licensed_historical_sources", []):
                sid = str(raw["source_id"]).strip()
                if sid in entries:
                    continue
                entries[sid] = CryptoSourceLicenseEntry(
                    source_id=sid,
                    venue=str(raw.get("venue") or "").strip().upper(),
                    license_status=str(raw.get("license_status") or "UNKNOWN").upper(),
                    allowed_uses=frozenset(str(u).upper() for u in (raw.get("allowed_uses") or [])),
                    effective_from=_parse_utc(raw["effective_from"]),
                    effective_to=(
                        _parse_utc(raw["effective_to"]) if raw.get("effective_to") else None
                    ),
                    enabled=bool(raw.get("enabled", True)),
                )
        return cls(list(entries.values()))

    def evaluate(
        self,
        *,
        source_id: str,
        as_of_at: datetime | str,
        purposes: Sequence[CryptoLicensePurpose] = ("HISTORICAL_TRAINING", "PUBLIC_RESEARCH"),
    ) -> CryptoLicenseVerdict:
        sid = str(source_id or "").strip()
        cutoff = _parse_utc(as_of_at)
        entry = self._by_source.get(sid)
        if entry is None or not entry.enabled:
            return CryptoLicenseVerdict(
                source_id=sid,
                authorized=False,
                reason_code="CRYPTO.SOURCE_LICENSE_UNAPPROVED",
                allowed_uses=(),
            )
        if entry.license_status not in self._APPROVED_LICENSES:
            return CryptoLicenseVerdict(
                source_id=sid,
                authorized=False,
                reason_code="CRYPTO.SOURCE_LICENSE_UNAPPROVED",
                allowed_uses=tuple(sorted(entry.allowed_uses)),
            )
        if cutoff < entry.effective_from or (
            entry.effective_to is not None and cutoff > entry.effective_to
        ):
            return CryptoLicenseVerdict(
                source_id=sid,
                authorized=False,
                reason_code="CRYPTO.SOURCE_EXPIRED_AT_CUTOFF",
                allowed_uses=tuple(sorted(entry.allowed_uses)),
            )
        for purpose in purposes:
            if purpose == "HISTORICAL_TRAINING" and not (entry.allowed_uses & self._TRAINING_USES):
                return CryptoLicenseVerdict(
                    source_id=sid,
                    authorized=False,
                    reason_code="CRYPTO.TRAINING_USE_NOT_AUTHORIZED",
                    allowed_uses=tuple(sorted(entry.allowed_uses)),
                )
            if purpose == "PUBLIC_RESEARCH" and not (entry.allowed_uses & self._RESEARCH_USES):
                return CryptoLicenseVerdict(
                    source_id=sid,
                    authorized=False,
                    reason_code="CRYPTO.RESEARCH_USE_NOT_AUTHORIZED",
                    allowed_uses=tuple(sorted(entry.allowed_uses)),
                )
        return CryptoLicenseVerdict(
            source_id=sid,
            authorized=True,
            reason_code=None,
            allowed_uses=tuple(sorted(entry.allowed_uses)),
        )

    def require_authorized(
        self,
        *,
        source_id: str,
        as_of_at: datetime | str,
        purposes: Sequence[CryptoLicensePurpose] = ("HISTORICAL_TRAINING", "PUBLIC_RESEARCH"),
    ) -> CryptoLicenseVerdict:
        verdict = self.evaluate(source_id=source_id, as_of_at=as_of_at, purposes=purposes)
        if not verdict.authorized:
            raise CryptoUniverseGovernanceError(
                verdict.reason_code or "CRYPTO.SOURCE_LICENSE_UNAPPROVED",
                f"source={source_id!r} rejected for {list(purposes)}",
            )
        return verdict


@dataclass(frozen=True, slots=True)
class CryptoAssetLifecycleSpec:
    """Evidenced listing, delisting, and token-migration metadata for one asset."""

    asset_code: str
    symbol: str
    canonical_id: str
    baseline_canonical_id: str
    status: str
    listing_at: datetime
    listing_announcement_available_at: datetime
    listing_boundary: str
    delisted_at: datetime | None
    delisting_announcement_available_at: datetime | None
    terminal_reason: str | None
    predecessor_asset: str | None
    successor_asset: str | None
    migration_conversion_ratio: Decimal | None
    first_open_ms_by_interval: Mapping[str, int]
    termination_open_ms_by_interval: Mapping[str, int | None]


@dataclass(frozen=True, slots=True)
class PitTurnoverObservation:
    """Point-in-time rolling 30d USD turnover snapshot with explicit vintage timestamp."""

    snapshot_id: str
    as_of_utc: datetime
    vintage_available_at: datetime
    rolling_30d_usd_turnover: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class VisibleCryptoUniverseMember:
    """One PIT-eligible crypto asset at historical instant ``as_of_at``."""

    asset_code: str
    symbol: str
    canonical_id: str
    baseline_canonical_id: str
    rolling_30d_usd_turnover: float
    rank: int
    listing_age_days: float
    predecessor_asset: str | None
    successor_asset: str | None
    migration_transition_active: bool
    delisting_announced_at_cutoff: bool
    reason_codes: tuple[str, ...]


class CryptoPitUniverseRegistry:
    """Survivorship-bias-free PIT universe selector governed by `crypto_pit_universe.json`."""

    def __init__(
        self,
        *,
        assets: Sequence[CryptoAssetLifecycleSpec],
        turnover_snapshots: Sequence[PitTurnoverObservation],
        min_listing_age_days: int = 30,
        min_rolling_30d_usd_turnover: float = 10_000_000.0,
        max_universe_size: int = 20,
        migration_transition_cooldown_days: int = 30,
    ) -> None:
        self._assets_by_code = {a.asset_code.upper(): a for a in assets}
        self._assets_by_symbol = {a.symbol.upper(): a for a in assets}
        self._turnover_snapshots = sorted(
            turnover_snapshots, key=lambda item: item.vintage_available_at
        )
        self.min_listing_age_days = min_listing_age_days
        self.min_rolling_30d_usd_turnover = min_rolling_30d_usd_turnover
        self.max_universe_size = max_universe_size
        self.migration_transition_cooldown_days = migration_transition_cooldown_days

    @classmethod
    def from_json_path(cls, path: Path = DEFAULT_PIT_UNIVERSE_PATH) -> CryptoPitUniverseRegistry:
        raw = json.loads(path.read_text(encoding="utf-8"))
        policy = raw.get("governance_policy") or {}
        assets: list[CryptoAssetLifecycleSpec] = []
        for item in raw.get("assets", []):
            intervals = item.get("intervals") or {}
            first_map: dict[str, int] = {}
            term_map: dict[str, int | None] = {}
            for iv_key, iv_spec in intervals.items():
                first_map[iv_key] = int(iv_spec["first_open_ms"])
                term_val = iv_spec.get("termination_open_ms")
                term_map[iv_key] = int(term_val) if term_val is not None else None
            ratio_raw = item.get("migration_conversion_ratio")
            assets.append(
                CryptoAssetLifecycleSpec(
                    asset_code=str(item["asset_code"]).upper(),
                    symbol=str(item["symbol"]).upper(),
                    canonical_id=str(item["canonical_id"]),
                    baseline_canonical_id=str(item["baseline_canonical_id"]),
                    status=str(item["status"]).upper(),
                    listing_at=_parse_utc(item["listing_at"]),
                    listing_announcement_available_at=_parse_utc(
                        item["listing_announcement_available_at"]
                    ),
                    listing_boundary=str(item["listing_boundary"]),
                    delisted_at=(
                        _parse_utc(item["delisted_at"]) if item.get("delisted_at") else None
                    ),
                    delisting_announcement_available_at=(
                        _parse_utc(item["delisting_announcement_available_at"])
                        if item.get("delisting_announcement_available_at")
                        else None
                    ),
                    terminal_reason=item.get("terminal_reason"),
                    predecessor_asset=(
                        str(item["predecessor_asset"]).upper()
                        if item.get("predecessor_asset")
                        else None
                    ),
                    successor_asset=(
                        str(item["successor_asset"]).upper()
                        if item.get("successor_asset")
                        else None
                    ),
                    migration_conversion_ratio=(
                        Decimal(str(ratio_raw)) if ratio_raw is not None else None
                    ),
                    first_open_ms_by_interval=first_map,
                    termination_open_ms_by_interval=term_map,
                )
            )
        snapshots: list[PitTurnoverObservation] = []
        for snap in raw.get("pit_turnover_snapshots", []):
            snapshots.append(
                PitTurnoverObservation(
                    snapshot_id=str(snap["snapshot_id"]),
                    as_of_utc=_parse_utc(snap["as_of_utc"]),
                    vintage_available_at=_parse_utc(snap["vintage_available_at"]),
                    rolling_30d_usd_turnover={
                        str(k).upper(): float(v)
                        for k, v in (snap.get("rolling_30d_usd_turnover") or {}).items()
                    },
                )
            )
        return cls(
            assets=assets,
            turnover_snapshots=snapshots,
            min_listing_age_days=int(policy.get("min_listing_age_days", 30)),
            min_rolling_30d_usd_turnover=float(
                policy.get("min_rolling_30d_usd_turnover", 10_000_000.0)
            ),
            max_universe_size=int(policy.get("max_universe_size", 20)),
            migration_transition_cooldown_days=int(
                policy.get("migration_transition_cooldown_days", 30)
            ),
        )

    @property
    def all_assets(self) -> tuple[CryptoAssetLifecycleSpec, ...]:
        return tuple(self._assets_by_code.values())

    def get_asset(self, code_or_symbol: str) -> CryptoAssetLifecycleSpec | None:
        key = str(code_or_symbol or "").strip().upper()
        return self._assets_by_code.get(key) or self._assets_by_symbol.get(key)

    def _resolve_pit_turnover_map(
        self,
        as_of_at: datetime,
        override_observation: PitTurnoverObservation | None,
    ) -> Mapping[str, float]:
        if override_observation is not None:
            if override_observation.vintage_available_at > as_of_at:
                raise CryptoUniverseGovernanceError(
                    "CRYPTO.UNIVERSE_LOOKAHEAD_REJECTED",
                    f"turnover snapshot {override_observation.snapshot_id} vintage "
                    f"{override_observation.vintage_available_at.isoformat()} > {as_of_at.isoformat()}",
                )
            return override_observation.rolling_30d_usd_turnover

        eligible = [
            snap for snap in self._turnover_snapshots if snap.vintage_available_at <= as_of_at
        ]
        if not eligible:
            raise CryptoUniverseGovernanceError(
                "CRYPTO.UNIVERSE_NO_PIT_TURNOVER_SNAPSHOT",
                f"no PIT turnover snapshot available at or before {as_of_at.isoformat()}",
            )
        return eligible[-1].rolling_30d_usd_turnover

    def visible_members_at(
        self,
        as_of_at: datetime | str,
        *,
        turnover_observation: PitTurnoverObservation | None = None,
        allow_migration_lineage_age_credit: bool = True,
    ) -> list[VisibleCryptoUniverseMember]:
        """Return the survivorship-bias-free universe visible at ``as_of_at``."""
        cutoff = _parse_utc(as_of_at)
        turnover_map = self._resolve_pit_turnover_map(cutoff, turnover_observation)

        candidates: list[
            tuple[CryptoAssetLifecycleSpec, float, float, bool, bool, tuple[str, ...]]
        ] = []
        for spec in self._assets_by_code.values():
            if cutoff < spec.listing_at or cutoff < spec.listing_announcement_available_at:
                continue
            if spec.delisted_at is not None and cutoff >= spec.delisted_at:
                continue

            direct_age_days = (cutoff - spec.listing_at).total_seconds() / 86400.0
            effective_age_days = direct_age_days
            migration_active = False
            reasons: list[str] = []

            if spec.predecessor_asset:
                pred = self._assets_by_code.get(spec.predecessor_asset)
                if direct_age_days < self.migration_transition_cooldown_days:
                    migration_active = True
                    reasons.append("CRYPTO.TOKEN_MIGRATION_TRANSITION_WINDOW")
                if (
                    allow_migration_lineage_age_credit
                    and pred is not None
                    and pred.delisted_at is not None
                    and cutoff >= spec.listing_at
                    and spec.listing_announcement_available_at <= cutoff
                ):
                    lineage_age = (cutoff - pred.listing_at).total_seconds() / 86400.0
                    effective_age_days = max(direct_age_days, lineage_age)

            delisting_announced = bool(
                spec.delisting_announcement_available_at is not None
                and spec.delisting_announcement_available_at <= cutoff
                and (spec.delisted_at is None or cutoff < spec.delisted_at)
            )
            if delisting_announced:
                reasons.append("CRYPTO.TERMINAL_EVENT_ANNOUNCED")
                if spec.terminal_reason == "TOKEN_MIGRATION":
                    migration_active = True

            if effective_age_days < float(self.min_listing_age_days):
                continue

            turnover = float(turnover_map.get(spec.asset_code, 0.0))
            if turnover < self.min_rolling_30d_usd_turnover:
                continue

            candidates.append(
                (
                    spec,
                    turnover,
                    direct_age_days,
                    migration_active,
                    delisting_announced,
                    tuple(reasons),
                )
            )

        candidates.sort(key=lambda item: (-item[1], item[0].asset_code))
        trimmed = candidates[: self.max_universe_size]
        return [
            VisibleCryptoUniverseMember(
                asset_code=spec.asset_code,
                symbol=spec.symbol,
                canonical_id=spec.canonical_id,
                baseline_canonical_id=spec.baseline_canonical_id,
                rolling_30d_usd_turnover=turnover,
                rank=idx,
                listing_age_days=round(direct_age_days, 4),
                predecessor_asset=spec.predecessor_asset,
                successor_asset=spec.successor_asset,
                migration_transition_active=migration_active,
                delisting_announced_at_cutoff=delisting_announced,
                reason_codes=reasons,
            )
            for idx, (
                spec,
                turnover,
                direct_age_days,
                migration_active,
                delisting_announced,
                reasons,
            ) in enumerate(trimmed, start=1)
        ]

    def migration_cutover_window(self, code_or_symbol: str) -> tuple[datetime, datetime] | None:
        """Return (predecessor_delisted_at, successor_cooldown_end_at) if migrated."""
        spec = self.get_asset(code_or_symbol)
        if spec is None:
            return None
        if spec.predecessor_asset:
            pred = self._assets_by_code.get(spec.predecessor_asset)
            start = pred.delisted_at if (pred and pred.delisted_at) else spec.listing_at
            end = spec.listing_at + timedelta(days=self.migration_transition_cooldown_days)
            return (start, end)
        if spec.successor_asset and spec.delisted_at is not None:
            succ = self._assets_by_code.get(spec.successor_asset)
            end = (
                succ.listing_at + timedelta(days=self.migration_transition_cooldown_days)
                if succ is not None
                else spec.delisted_at + timedelta(days=self.migration_transition_cooldown_days)
            )
            return (spec.delisted_at, end)
        return None
