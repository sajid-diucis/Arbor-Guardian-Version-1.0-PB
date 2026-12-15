from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import stats

NU = 5.0


def design_matrix(cov: dict[str, Any]) -> np.ndarray:
    hour = float(cov.get("hour", 0.0))
    temp_c = float(cov.get("temp_c", 0.0))
    noise_db = float(cov.get("noise_db", 0.0))
    med_change = 1.0 if cov.get("med_change", False) else 0.0
    return np.asarray(
        [
            1.0,
            temp_c,
            noise_db,
            math.sin(2.0 * math.pi * hour / 24.0),
            math.cos(2.0 * math.pi * hour / 24.0),
            med_change,
        ],
        dtype=np.float64,
    )


@dataclass(frozen=True)
class Prediction:
    eta: float
    mu_hat: float
    sigma_pred: float
    z: float
    tail_probability: float


class HierarchicalBayesianModel:
    """Hourly hierarchical Bayesian Student-t (nu=5) restlessness model.

    Disclaimer: the covariate graph is clinician-specified -- it encodes
    associations only and performs no online causal discovery.
    """

    def __init__(
        self,
        cohort_prior_mean: np.ndarray,
        cohort_prior_cov: np.ndarray,
        nu: float = NU,
        phi: float = 0.3,
        residual_sigma: float = 1.0,
    ) -> None:
        self.prior_mean = np.asarray(cohort_prior_mean, dtype=np.float64).reshape(-1)
        self.prior_cov_inv = np.linalg.inv(
            np.asarray(cohort_prior_cov, dtype=np.float64)
        )
        self.nu = nu
        self.phi = phi
        self.residual_sigma = residual_sigma
        self.beta = self.prior_mean.copy()
        self.frozen = False
        self._prev_residual = 0.0

    def fit(
        self, covariates: list[dict[str, Any]], observed: list[float]
    ) -> HierarchicalBayesianModel:
        if self.frozen:
            return self
        x_matrix = np.vstack([design_matrix(cov) for cov in covariates])
        response = np.asarray(observed, dtype=np.float64)
        sigma2 = self.residual_sigma ** 2
        precision = x_matrix.T @ x_matrix / sigma2 + self.prior_cov_inv
        mean = x_matrix.T @ response / sigma2 + self.prior_cov_inv @ self.prior_mean
        self.beta = np.linalg.solve(precision, mean)
        return self

    def predict(
        self,
        observed: float,
        covariates: dict[str, Any],
        *,
        prev_flagged: bool = False,
        prev_episode_active: bool = False,
        sigma_pred: float | None = None,
    ) -> Prediction:
        x = design_matrix(covariates)
        eta = float(x @ self.beta)
        carry = 0.0 if (prev_flagged or prev_episode_active) else self._prev_residual
        mu_hat = eta + self.phi * carry
        sigma = self.residual_sigma if sigma_pred is None else float(sigma_pred)
        z = (float(observed) - mu_hat) / sigma
        tail = float(stats.t.cdf(z, df=self.nu))
        self._prev_residual = float(observed) - eta
        return Prediction(
            eta=eta, mu_hat=mu_hat, sigma_pred=sigma, z=z, tail_probability=tail
        )


class NightlyCUSUM:
    """Nightly upper CUSUM for slow P4 drift: S_d = max(0, S_{d-1} + (zbar_d - 0.5))."""

    def __init__(self, threshold: float = 4.0, restart_drift: float = 0.5) -> None:
        self.threshold = threshold
        self.restart_drift = restart_drift
        self.value = 0.0

    def update(self, z_bar: float) -> float:
        self.value = max(0.0, self.value + (z_bar - self.restart_drift))
        return self.value

    def triggered(self) -> bool:
        return self.value >= self.threshold

    def reset(self) -> None:
        self.value = 0.0
