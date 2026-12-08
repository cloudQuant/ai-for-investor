"""1h HAR-RV + Asymmetric GJR-GARCH(1,1) multi-horizon scale forecaster (`IT209-21` / WP09).

Combines gap-aware Heterogeneous Autoregressive Realized Volatility (1d/7d/30d)
with a stationary asymmetric GJR-GARCH(1,1) conditional variance filter
$\\sigma_t^2 = \\omega + (\\alpha + \\gamma \\mathbb{I}\\{r_{t-1}<0\\}) r_{t-1}^2 + \\beta \\sigma_{t-1}^2$
to produce positive, deterministic horizon scales $\\hat{\\sigma}_{t,h}$ for
`1d`, `7d`, `30d`, and `90d` direct quantile regression.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import numpy as np
from scipy.optimize import minimize

SHORT_MID_HORIZON_DAYS: Final[Mapping[str, int]] = {
    "1d": 1,
    "7d": 7,
    "30d": 30,
    "90d": 90,
}

_MIN_DAILY_SIGMA: Final[float] = 1e-4
_MAX_DAILY_SIGMA: Final[float] = 2.50
_STATIONARITY_CAP: Final[float] = 0.992


def _clamp(value: float, lo: float, hi: float) -> float:
    return min(max(float(value), lo), hi)


@dataclass(frozen=True, slots=True)
class HarGjrGarchScaleForecast:
    """Deterministic scale and downside-asymmetry covariates for one timestamp and horizon."""

    horizon_code: str
    horizon_days: int
    har_daily_sigma: float
    gjr_daily_sigma: float
    blended_horizon_sigma: float
    downside_asymmetry_ratio: float
    volatility_regime_cat: int  # 0=LOW, 1=MID, 2=HIGH


@dataclass(frozen=True, slots=True)
class HarGjrGarchScaleModel:
    """Pure-JSON serializable 1h HAR-RV + GJR-GARCH(1,1) horizon volatility model."""

    har_intercept: float
    har_weights: tuple[float, float, float]  # (log_rv_1d, log_rv_7d, log_rv_30d)
    omega: float
    alpha: float
    gamma: float
    beta: float
    unconditional_daily_var: float
    low_vol_threshold: float
    high_vol_threshold: float
    har_blend_weight: float = 0.55

    @property
    def persistence(self) -> float:
        return self.alpha + 0.5 * self.gamma + self.beta

    @property
    def downside_asymmetry_ratio(self) -> float:
        denom = self.alpha + self.gamma + 1e-8
        return float(self.gamma / denom)

    @classmethod
    def default_prior(cls, daily_sigma: float = 0.035) -> HarGjrGarchScaleModel:
        sig = _clamp(daily_sigma, _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA)
        var0 = sig * sig
        alpha, gamma, beta = 0.07, 0.06, 0.85
        phi = alpha + 0.5 * gamma + beta
        omega = max(1e-10, var0 * (1.0 - phi))
        return cls(
            har_intercept=0.05 * math.log(max(sig, 1e-6)),
            har_weights=(0.45, 0.30, 0.20),
            omega=omega,
            alpha=alpha,
            gamma=gamma,
            beta=beta,
            unconditional_daily_var=var0,
            low_vol_threshold=sig * 0.75,
            high_vol_threshold=sig * 1.35,
        )

    @classmethod
    def fit(
        cls,
        *,
        daily_returns: Sequence[float],
        har_rv_1d: Sequence[float],
        har_rv_7d: Sequence[float],
        har_rv_30d: Sequence[float],
        target_next_rv: Sequence[float] | None = None,
        ridge_l2: float = 1.0,
    ) -> HarGjrGarchScaleModel:
        """Fit HAR-RV log-volatility Ridge regression + bounded QML GJR-GARCH(1,1) deterministically."""
        rets = np.asarray(daily_returns, dtype=np.float64)
        rets = rets[np.isfinite(rets)]
        if rets.size < 12:
            fallback_sig = float(np.std(rets)) if rets.size >= 2 else 0.035
            return cls.default_prior(max(fallback_sig, 0.01))

        sample_var = max(float(np.var(rets)), _MIN_DAILY_SIGMA * _MIN_DAILY_SIGMA)
        sample_sig = math.sqrt(sample_var)

        # 1. Deterministic Ridge OLS on log HAR-RV components (1d, 7d, 30d)
        rv1 = np.asarray(har_rv_1d, dtype=np.float64)
        rv7 = np.asarray(har_rv_7d, dtype=np.float64)
        rv30 = np.asarray(har_rv_30d, dtype=np.float64)
        if target_next_rv is not None:
            y_rv = np.asarray(target_next_rv, dtype=np.float64)
        elif rv1.size >= 2:
            y_rv = np.concatenate([rv1[1:], rv1[-1:]])
        else:
            y_rv = rv1

        n_har = min(rv1.size, rv7.size, rv30.size, y_rv.size)
        har_b0 = 0.05 * math.log(max(sample_sig, 1e-6))
        har_w = (0.45, 0.30, 0.20)
        low_thr = sample_sig * 0.75
        high_thr = sample_sig * 1.35

        if n_har >= 12:
            v1 = np.clip(rv1[:n_har], _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA)
            v7 = np.clip(rv7[:n_har], _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA)
            v30 = np.clip(rv30[:n_har], _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA)
            vy = np.clip(y_rv[:n_har], _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA)
            mask = np.isfinite(v1) & np.isfinite(v7) & np.isfinite(v30) & np.isfinite(vy)
            if int(np.sum(mask)) >= 12:
                design = np.column_stack(
                    [
                        np.ones(int(np.sum(mask)), dtype=np.float64),
                        np.log(v1[mask]),
                        np.log(v7[mask]),
                        np.log(v30[mask]),
                    ]
                )
                target_log = np.log(vy[mask])
                reg = np.diag([0.0, ridge_l2, ridge_l2, ridge_l2])
                # Shrink toward stationary prior (0, 0.45, 0.30, 0.20)
                prior_vec = np.asarray([har_b0, 0.45, 0.30, 0.20], dtype=np.float64)
                lhs = design.T @ design + reg
                rhs = design.T @ target_log + reg @ prior_vec
                coef = np.linalg.solve(lhs, rhs)
                w1 = _clamp(float(coef[1]), 0.0, 0.90)
                w7 = _clamp(float(coef[2]), 0.0, 0.90)
                w30 = _clamp(float(coef[3]), 0.0, 0.90)
                w_sum = w1 + w7 + w30
                if w_sum > 0.98:
                    scale = 0.98 / w_sum
                    w1, w7, w30 = w1 * scale, w7 * scale, w30 * scale
                mean_x = float(
                    w1 * np.mean(np.log(v1[mask]))
                    + w7 * np.mean(np.log(v7[mask]))
                    + w30 * np.mean(np.log(v30[mask]))
                )
                har_b0 = float(np.mean(target_log)) - mean_x
                har_w = (w1, w7, w30)
                low_thr = float(np.quantile(v1[mask], 0.33))
                high_thr = float(np.quantile(v1[mask], 0.67))
                if high_thr <= low_thr + 1e-6:
                    high_thr = low_thr * 1.25 + 1e-4

        # 2. Bounded QML GJR-GARCH(1,1) with variance targeting on unconditional sample_var
        centered = rets - float(np.mean(rets))
        sq = centered * centered
        neg_ind = (centered < 0.0).astype(np.float64)

        def _neg_qml(theta: np.ndarray) -> float:
            a_val = float(theta[0])
            g_val = float(theta[1])
            b_val = float(theta[2])
            phi_val = a_val + 0.5 * g_val + b_val
            if phi_val >= _STATIONARITY_CAP:
                return 1e12 + (phi_val - _STATIONARITY_CAP) * 1e14
            om = max(1e-12, sample_var * (1.0 - phi_val))
            h_cur = sample_var
            nll = 0.0
            for idx in range(1, sq.size):
                shock = (a_val + g_val * neg_ind[idx - 1]) * sq[idx - 1]
                h_cur = max(1e-12, om + shock + b_val * h_cur)
                nll += 0.5 * (math.log(h_cur) + sq[idx] / h_cur)
            return float(nll)

        opt = minimize(
            _neg_qml,
            x0=np.asarray([0.07, 0.05, 0.84], dtype=np.float64),
            method="L-BFGS-B",
            bounds=[(0.005, 0.35), (0.0, 0.35), (0.40, 0.96)],
            options={"maxiter": 80, "ftol": 1e-9},
        )
        a_hat = float(opt.x[0])
        g_hat = float(opt.x[1])
        b_hat = float(opt.x[2])
        phi_hat = a_hat + 0.5 * g_hat + b_hat
        if phi_hat >= _STATIONARITY_CAP:
            shrink = (_STATIONARITY_CAP - 0.01) / phi_hat
            a_hat, g_hat, b_hat = a_hat * shrink, g_hat * shrink, b_hat * shrink
            phi_hat = a_hat + 0.5 * g_hat + b_hat
        omega_hat = max(1e-12, sample_var * (1.0 - phi_hat))

        return cls(
            har_intercept=har_b0,
            har_weights=har_w,
            omega=omega_hat,
            alpha=a_hat,
            gamma=g_hat,
            beta=b_hat,
            unconditional_daily_var=sample_var,
            low_vol_threshold=max(_MIN_DAILY_SIGMA, low_thr),
            high_vol_threshold=max(low_thr + 1e-5, high_thr),
        )

    def filter_next_daily_variance(self, recent_daily_returns: Sequence[float]) -> float:
        """Run the GJR-GARCH(1,1) recursion forward to forecast $\\sigma_{t+1}^2$."""
        h_cur = max(1e-12, self.unconditional_daily_var)
        for r_raw in recent_daily_returns:
            if not math.isfinite(r_raw):
                continue
            r_val = float(r_raw)
            neg = 1.0 if r_val < 0.0 else 0.0
            h_cur = max(
                1e-12,
                self.omega + (self.alpha + self.gamma * neg) * (r_val * r_val) + self.beta * h_cur,
            )
        return h_cur

    def forecast_scale(
        self,
        *,
        horizon_code: str,
        rv_1d: float | None,
        rv_7d: float | None,
        rv_30d: float | None,
        recent_daily_returns: Sequence[float] = (),
    ) -> HarGjrGarchScaleForecast:
        """Forecast cumulative horizon volatility scale $\\hat{\\sigma}_{t,h}$ and regime category."""
        if horizon_code not in SHORT_MID_HORIZON_DAYS:
            raise ValueError(f"Unsupported short/mid crypto horizon: {horizon_code}")
        h_days = SHORT_MID_HORIZON_DAYS[horizon_code]
        uncond_sig = math.sqrt(max(1e-12, self.unconditional_daily_var))

        c1 = _clamp(
            rv_1d if rv_1d and math.isfinite(rv_1d) else uncond_sig,
            _MIN_DAILY_SIGMA,
            _MAX_DAILY_SIGMA,
        )
        c7 = _clamp(
            rv_7d if rv_7d and math.isfinite(rv_7d) else c1, _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA
        )
        c30 = _clamp(
            rv_30d if rv_30d and math.isfinite(rv_30d) else c7, _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA
        )

        log_har = (
            self.har_intercept
            + self.har_weights[0] * math.log(c1)
            + self.har_weights[1] * math.log(c7)
            + self.har_weights[2] * math.log(c30)
        )
        har_daily_sig = _clamp(math.exp(log_har), _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA)
        har_cum_var = float(h_days) * (har_daily_sig * har_daily_sig)

        sigma2_next = self.filter_next_daily_variance(recent_daily_returns)
        gjr_daily_sig = _clamp(math.sqrt(sigma2_next), _MIN_DAILY_SIGMA, _MAX_DAILY_SIGMA)
        phi = min(self.persistence, _STATIONARITY_CAP)
        geom_sum = (1.0 - (phi**h_days)) / max(1.0 - phi, 1e-6)
        gjr_cum_var = max(
            1e-10,
            float(h_days) * self.unconditional_daily_var
            + (sigma2_next - self.unconditional_daily_var) * geom_sum,
        )

        w_har = _clamp(self.har_blend_weight, 0.0, 1.0)
        blended_var = w_har * har_cum_var + (1.0 - w_har) * gjr_cum_var
        blended_horizon_sig = _clamp(
            math.sqrt(max(blended_var, 1e-10)),
            _MIN_DAILY_SIGMA * math.sqrt(h_days),
            _MAX_DAILY_SIGMA * math.sqrt(h_days),
        )

        spot_daily = 0.5 * (har_daily_sig + gjr_daily_sig)
        if spot_daily <= self.low_vol_threshold:
            regime_cat = 0
        elif spot_daily >= self.high_vol_threshold:
            regime_cat = 2
        else:
            regime_cat = 1

        return HarGjrGarchScaleForecast(
            horizon_code=horizon_code,
            horizon_days=h_days,
            har_daily_sigma=har_daily_sig,
            gjr_daily_sigma=gjr_daily_sig,
            blended_horizon_sigma=blended_horizon_sig,
            downside_asymmetry_ratio=self.downside_asymmetry_ratio,
            volatility_regime_cat=regime_cat,
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "schema": "crypto-har-gjr-garch-v1",
            "har_intercept": self.har_intercept,
            "har_weights": list(self.har_weights),
            "omega": self.omega,
            "alpha": self.alpha,
            "gamma": self.gamma,
            "beta": self.beta,
            "unconditional_daily_var": self.unconditional_daily_var,
            "low_vol_threshold": self.low_vol_threshold,
            "high_vol_threshold": self.high_vol_threshold,
            "har_blend_weight": self.har_blend_weight,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> HarGjrGarchScaleModel:
        if payload.get("schema") != "crypto-har-gjr-garch-v1":
            raise ValueError("HAR_GJR_GARCH_SCHEMA_INVALID")
        hw = payload["har_weights"]
        return cls(
            har_intercept=float(payload["har_intercept"]),
            har_weights=(float(hw[0]), float(hw[1]), float(hw[2])),
            omega=float(payload["omega"]),
            alpha=float(payload["alpha"]),
            gamma=float(payload["gamma"]),
            beta=float(payload["beta"]),
            unconditional_daily_var=float(payload["unconditional_daily_var"]),
            low_vol_threshold=float(payload["low_vol_threshold"]),
            high_vol_threshold=float(payload["high_vol_threshold"]),
            har_blend_weight=float(payload.get("har_blend_weight", 0.55)),
        )
