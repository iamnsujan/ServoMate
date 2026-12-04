import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median
from typing import Iterable, Literal, Mapping, TypedDict


MIN_HISTORY_DAYS = 14
FORECAST_DAYS = 7
MAX_CYCLE_DAYS = 14

Observation = tuple[date, float]
BacktestSample = tuple[float, float]


class ForecastPoint(TypedDict):
    date: str
    cents: float
    lower80: float
    upper80: float


class ForecastResult(TypedDict):
    status: Literal["no_data", "limited_data", "ready"]
    limited_data: bool
    cycle_length_days: int | None
    model: str | None
    backtest: dict[str, float | None]
    forecast: list[ForecastPoint]
    recommendation: str
    best_day: str | None
    expected_savings_cents: float | None


def _normalise_observations(
    observations: Mapping[date, float] | Iterable[Observation],
) -> dict[date, float]:
    items = observations.items() if isinstance(observations, Mapping) else observations
    by_day: dict[date, list[float]] = defaultdict(list)
    for observed_day, cents in items:
        if isinstance(observed_day, datetime):
            observed_day = observed_day.date()
        if not isinstance(observed_day, date):
            raise ValueError("Observation dates must be datetime.date values.")
        price = float(cents)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("Observed prices must be finite positive cents per litre.")
        by_day[observed_day].append(price)
    return {
        observed_day: sum(prices) / len(prices)
        for observed_day, prices in by_day.items()
    }


def _linear_residuals(series: dict[date, float]) -> dict[date, float]:
    days = sorted(series)
    if len(days) < 3:
        return {day: series[day] for day in days}

    origin = days[0].toordinal()
    xs = [float(day.toordinal() - origin) for day in days]
    ys = [series[day] for day in days]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    denominator = sum((x - mean_x) ** 2 for x in xs)
    if denominator == 0:
        return {day: series[day] for day in days}
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denominator
    intercept = mean_y - slope * mean_x
    return {
        day: series[day] - (intercept + slope * x)
        for day, x in zip(days, xs)
    }


def detect_cycle_length(
    observations: Mapping[date, float] | Iterable[Observation],
) -> int | None:
    """Return the strongest reliable detrended autocorrelation lag in days."""
    series = _normalise_observations(observations)
    if len(series) < 8:
        return None
    residuals = _linear_residuals(series)
    candidates: list[tuple[float, int]] = []

    for lag in range(2, min(MAX_CYCLE_DAYS, (max(series) - min(series)).days // 2) + 1):
        pairs = [
            (residual, residuals[day - timedelta(days=lag)])
            for day, residual in residuals.items()
            if day - timedelta(days=lag) in residuals
        ]
        if len(pairs) < 4:
            continue
        mean_left = sum(left for left, _ in pairs) / len(pairs)
        mean_right = sum(right for _, right in pairs) / len(pairs)
        left_variance = sum((left - mean_left) ** 2 for left, _ in pairs)
        right_variance = sum((right - mean_right) ** 2 for _, right in pairs)
        if left_variance == 0 or right_variance == 0:
            continue
        correlation = sum(
            (left - mean_left) * (right - mean_right)
            for left, right in pairs
        ) / math.sqrt(left_variance * right_variance)
        if correlation >= 0.35:
            candidates.append((correlation, lag))

    if not candidates:
        return None
    best_correlation = max(correlation for correlation, _ in candidates)
    tied_lags = [
        lag for correlation, lag in candidates
        if correlation >= best_correlation - 1e-6
    ]
    return min(tied_lags)


def _robust_ew_trend(series: dict[date, float]) -> float:
    days = sorted(series)
    changes = [
        (series[current] - series[previous]) / (current - previous).days
        for previous, current in zip(days, days[1:])
        if (current - previous).days > 0
    ]
    if not changes:
        return 0.0

    center = median(changes)
    deviations = [abs(change - center) for change in changes]
    mad = median(deviations)
    scale = 1.4826 * mad
    if scale == 0:
        robust_changes = [center if change != center else change for change in changes]
    else:
        limit = 3 * scale
        robust_changes = [
            min(max(change, center - limit), center + limit)
            for change in changes
        ]

    alpha = 0.3
    trend = robust_changes[0]
    for change in robust_changes[1:]:
        trend = alpha * change + (1 - alpha) * trend
    return trend


def _seasonal_value(
    series: dict[date, float],
    target_day: date,
    cycle_length: int | None,
) -> float:
    if cycle_length is not None:
        seasonal_day = target_day - timedelta(days=cycle_length)
        if seasonal_day in series:
            return series[seasonal_day]
        previous = [day for day in series if day <= seasonal_day]
        if previous:
            return series[max(previous)]
    return series[max(series)]


def _forecast_values(
    series: dict[date, float],
    cycle_length: int | None,
    use_trend: bool,
    days: int = FORECAST_DAYS,
) -> list[float]:
    last_day = max(series)
    trend = _robust_ew_trend(series) if use_trend else 0.0
    return [
        _seasonal_value(
            series,
            last_day + timedelta(days=step),
            cycle_length,
        )
        + trend * step
        for step in range(1, days + 1)
    ]


def _backtest(series: dict[date, float]) -> dict[str, list[BacktestSample]]:
    days = sorted(series)
    seasonal_samples: list[BacktestSample] = []
    trend_samples: list[BacktestSample] = []

    for origin_index in range(6, len(days) - 1):
        origin = days[origin_index]
        history = {day: series[day] for day in days[: origin_index + 1]}
        cycle = detect_cycle_length(history)
        seasonal = _forecast_values(history, cycle, use_trend=False)
        trend = _forecast_values(history, cycle, use_trend=True)
        for step, (seasonal_value, trend_value) in enumerate(zip(seasonal, trend), start=1):
            actual = series.get(origin + timedelta(days=step))
            if actual is None:
                continue
            seasonal_samples.append((actual - seasonal_value, actual))
            trend_samples.append((actual - trend_value, actual))

    return {"seasonal": seasonal_samples, "trend": trend_samples}


def _mae(errors: list[float]) -> float | None:
    return sum(abs(error) for error in errors) / len(errors) if errors else None


def _metrics(samples: list[BacktestSample]) -> dict[str, float | None]:
    if not samples:
        return {"mae": None, "mape": None}
    errors = [error for error, _ in samples]
    valid_pairs = [(error, actual) for error, actual in samples if actual > 0]
    mape = (
        sum(abs(error) / actual for error, actual in valid_pairs)
        / len(valid_pairs)
        * 100
        if valid_pairs
        else None
    )
    return {
        "mae": round(_mae(errors) or 0.0, 3),
        "mape": round(mape, 3) if mape is not None else None,
    }


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, math.ceil(probability * len(ordered)) - 1))
    return ordered[index]


def forecast_prices(
    observations: Mapping[date, float] | Iterable[Observation],
    days: int = FORECAST_DAYS,
) -> ForecastResult:
    """Forecast daily prices from observations; no observations produce no estimates."""
    if not 1 <= days <= 14:
        raise ValueError("Forecast horizon must be between 1 and 14 days.")
    series = _normalise_observations(observations)
    if not series:
        return {
            "status": "no_data",
            "limited_data": True,
            "cycle_length_days": None,
            "model": None,
            "backtest": {"mae": None, "mape": None},
            "forecast": [],
            "recommendation": "No price history available.",
            "best_day": None,
            "expected_savings_cents": None,
        }

    ordered_days = sorted(series)
    limited_data = len(series) < MIN_HISTORY_DAYS
    errors = _backtest(series) if len(series) >= MIN_HISTORY_DAYS else {
        "seasonal": [],
        "trend": [],
    }
    seasonal_mae = _mae([error for error, _ in errors["seasonal"]])
    trend_mae = _mae([error for error, _ in errors["trend"]])
    use_trend = (
        trend_mae is not None
        and seasonal_mae is not None
        and trend_mae < seasonal_mae
    )
    cycle_length = detect_cycle_length(series)
    predictions = _forecast_values(series, cycle_length, use_trend, days)
    selected_samples = errors["trend" if use_trend else "seasonal"]

    if selected_samples:
        uncertainty = _quantile(
            [abs(error) for error, _ in selected_samples],
            0.8,
        )
    else:
        daily_changes = [
            abs(series[current] - series[previous])
            for previous, current in zip(ordered_days, ordered_days[1:])
        ]
        uncertainty = _quantile(daily_changes, 0.8)

    forecast: list[ForecastPoint] = []
    for step, value in enumerate(predictions, start=1):
        radius = uncertainty * math.sqrt(step)
        forecast.append(
            {
                "date": (ordered_days[-1] + timedelta(days=step)).isoformat(),
                "cents": round(value, 1),
                "lower80": round(max(0.0, value - radius), 1),
                "upper80": round(value + radius, 1),
            }
        )

    current_price = series[ordered_days[-1]]
    best_index, best_point = min(
        enumerate(forecast),
        key=lambda item: item[1]["cents"],
    )
    savings = round(current_price - float(best_point["cents"]), 1)
    daily_changes = [
        abs(series[current] - series[previous])
        for previous, current in zip(ordered_days, ordered_days[1:])
    ]
    noise = median(daily_changes) if daily_changes else 0.0
    if savings > noise:
        recommendation = (
            f"Wait {best_index + 1} days (expected -{savings:g}c)."
        )
        best_day = best_point["date"]
    elif savings < -noise:
        recommendation = "Fill up now."
        best_day = ordered_days[-1].isoformat()
    else:
        recommendation = "Prices stable."
        best_day = best_point["date"]

    metrics = _metrics(selected_samples) if selected_samples else {
        "mae": None,
        "mape": None,
    }
    return {
        "status": "limited_data" if limited_data else "ready",
        "limited_data": limited_data,
        "cycle_length_days": cycle_length,
        "model": "seasonal_naive_plus_ew_trend" if use_trend else "seasonal_naive",
        "backtest": metrics,
        "forecast": forecast,
        "recommendation": recommendation,
        "best_day": best_day,
        "expected_savings_cents": savings if savings > 0 else 0.0,
    }
