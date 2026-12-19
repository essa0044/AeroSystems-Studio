"""Leave one row out of a measured propeller table or a full-throttle static stand sweep.

The checks only read the source data. The endurance chain still uses the entire table or fit.
"""

import re
from dataclasses import dataclass, replace
from functools import lru_cache
from math import fsum, hypot, isfinite, pi, sqrt

import numpy as np

from . import endurance
from .measured_data import Dataset, Signal

MAX_STAND_ROWS = 256  # refitting for each row takes quadratic work on the desktop


@dataclass(frozen=True)
class Row:
    """One-based number in the table or complete turning rows. Inputs are J or rpm, respectively.

    Measured and predicted values follow the order of the check's metrics.
    """

    number: int
    at: float
    measured: tuple[float, ...]
    predicted: tuple[float, ...] | None = None
    refusal: str = ""

    @property
    def errors(self):
        if self.predicted is None:
            return None
        return tuple(p - m for p, m in zip(self.predicted, self.measured, strict=True))


@dataclass(frozen=True)
class Metric:
    name: str
    unit: str
    bias: float
    rmse: float


@dataclass(frozen=True)
class Check:
    basis: str
    total: int
    count: int = 0
    rows: tuple[Row, ...] = ()
    metrics: tuple[Metric, ...] = ()
    refusal: str = ""

    def summary(self):
        lines = [f"{self.basis} · {self.count} of {self.total} scored."]
        if self.metrics:
            values = []
            for metric in self.metrics:
                unit = f" {metric.unit}" if metric.unit else ""
                values.append(f"{metric.name} {metric.bias:+.3g}{unit} / {metric.rmse:.3g}{unit}")
            lines.append("Bias / RMSE (predicted minus measured) · " + " · ".join(values) + ".")
        if self.refusal:
            lines.append(self.refusal)
        causes = {}  # a refit's refusal names its own Kt and Rm: numbers do not make another cause
        for row in self.rows:
            if row.refusal:
                causes.setdefault(re.sub(r"-?\d[\d.,]*", "#", row.refusal), []).append(row.refusal)
        common = sorted(causes.values(), key=len, reverse=True)
        for texts in common[:2]:
            example = ", for example" if len(set(texts)) > 1 else ""
            lines.append(f"{len(texts)} skipped{example} · {texts[0]}")
        if others := sum(map(len, common[2:])):
            lines.append(f"{others} more skipped for other reasons.")
        return " ".join(lines)


def _score(basis, rows, quantities):
    errors = []
    for i, row in enumerate(rows):
        if row.predicted is not None:
            values = row.errors
            if all(map(isfinite, values)):
                errors.append(values)
            else:
                rows[i] = replace(row, predicted=None, refusal="The error is non-finite.")
    count = len(errors)
    metrics = tuple(
        Metric(
            name, unit, fsum(v / count for v in values), hypot(*(v / sqrt(count) for v in values))
        )
        for (name, unit), values in zip(quantities, zip(*errors))
    )
    return Check(basis, len(rows), count, tuple(rows), metrics)


@lru_cache(maxsize=1)
def propeller(table: endurance.PropellerTable) -> Check:
    """Linear interpolation between the two remaining neighbours of each interior J."""
    j = table.advance_ratio
    series = table.thrust_coefficient, table.power_coefficient
    rows = []
    for i, at in enumerate(j):
        row = Row(i + 1, at, tuple(values[i] for values in series))
        if i == 0 or i == len(j) - 1:
            rows.append(replace(row, refusal="An endpoint would require extrapolation in J."))
            continue
        fraction = (at - j[i - 1]) / (j[i + 1] - j[i - 1])
        predicted = tuple(
            (1 - fraction) * values[i - 1] + fraction * values[i + 1] for values in series
        )
        rows.append(replace(row, predicted=predicted))
    return _score(
        "Withheld one J row at a time (dimensionless coefficients)",
        rows,
        (("CT", ""), ("CP", "")),
    )


def _refit(dataset, columns, training, conditions):
    # stand_readings has already aligned the five signals. Use row positions to preserve that
    # alignment, including any repeated times. No other signal can supply an omitted value.
    positions = tuple(range(training.shape[1]))
    signals = tuple(
        Signal(name, unit, "measured", positions, tuple(map(float, values)), column)
        for (name, unit, _), values, column in zip(
            endurance.STAND_QUANTITIES, training, columns, strict=True
        )
    )
    return endurance.fit_thrust_stand(replace(dataset, signals=signals), *conditions)


def _predict(fit, rpm):
    """The measured rpm is the only input from the hidden row, even for the motor."""
    scale = fit.density_kg_m3 * (rpm / 60) ** 2 * fit.diameter_m**4
    thrust = fit.static_thrust_coefficient * scale
    torque = fit.static_power_coefficient * scale * fit.diameter_m / (2 * pi)
    motor = endurance.motor_point(
        torque, rpm, fit.kv_rpm_per_v, fit.no_load_current_a, fit.resistance_ohm
    )
    if not fit.current_range_a[0] <= motor.current_a <= fit.current_range_a[1]:
        raise ValueError("Predicted current is outside the remaining measurements.")
    return thrust, torque, motor.voltage_v, motor.current_a


def thrust_stand(
    dataset: Dataset,
    diameter_m: float,
    temperature_c: float = endurance.STAND_TEMPERATURE_C,
    pressure_pa: float = endurance.STAND_PRESSURE_PA,
) -> Check:
    """Refit the original model to all other complete turning rows at the same stand conditions."""
    basis = "Withheld one complete turning row at a time, using only its rpm"
    columns, values = endurance.stand_readings(dataset)
    turning = values[:, values[2] > 0]
    total = turning.shape[1]
    if total < 4:
        return Check(basis, total, refusal="At least four rows are needed to refit on three.")
    if total > MAX_STAND_ROWS:
        return Check(
            basis,
            total,
            refusal=f"The withheld check allows up to {MAX_STAND_ROWS} rows. The fit keeps every usable row.",
        )
    conditions = diameter_m, temperature_c, pressure_pa
    rows = []
    for i, readings in enumerate(turning.T):
        thrust, torque, rpm, voltage, current = map(float, readings)
        row = Row(i + 1, rpm, (thrust, torque, voltage, current))
        training = np.delete(turning, i, axis=1)
        if not training[2].min() <= rpm <= training[2].max():
            rows.append(replace(row, refusal="The rpm is outside the remaining measurements."))
            continue
        try:
            with np.errstate(over="raise", divide="raise", invalid="raise"):
                fit = _refit(dataset, columns, training, conditions)
                predicted = _predict(fit, rpm)
                if not all(map(isfinite, predicted)):
                    raise ValueError("The refit gave a non-finite prediction.")
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as error:
            rows.append(replace(row, refusal=str(error)))
        else:
            rows.append(replace(row, predicted=predicted))
    return _score(
        basis,
        rows,
        (("Thrust", "N"), ("torque", "N·m"), ("voltage", "V"), ("current", "A")),
    )
