import math
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd


SYDNEY_TIMEZONE = ZoneInfo("Australia/Sydney")

def process_fuel_data(api_response: dict) -> pd.DataFrame:
    """
    Ingests API JSON response into a Pandas DataFrame.
    Merges station details (location, address, brand, name) with price records.
    Filters for common fuel types and cleans the data.
    """
    if not api_response or "prices" not in api_response:
        return pd.DataFrame()

    prices = api_response.get("prices", [])
    if not prices:
        return pd.DataFrame()

    df = pd.DataFrame(prices)
    if df.empty:
        return df

    # If stations metadata is included, extract location and details to merge
    stations = api_response.get("stations", [])
    if stations:
        station_list = []
        for s in stations:
            loc = s.get("location", {}) or {}
            station_list.append({
                "stationcode": str(s.get("code")),
                "stationname": s.get("name"),
                "brand": s.get("brand"),
                "address": s.get("address"),
                "lat": loc.get("latitude"),
                "lng": loc.get("longitude")
            })
        df_stations = pd.DataFrame(station_list)
        if "stationcode" in df.columns and not df_stations.empty:
            df["stationcode"] = df["stationcode"].astype(str)
            # Remove any overlapping columns from prices to avoid collision
            overlap = [c for c in ["stationname", "brand", "address", "lat", "lng"] if c in df.columns]
            if overlap:
                df = df.drop(columns=overlap)
            df = pd.merge(df, df_stations, on="stationcode", how="inner")

    # Filter common fuel types
    common_fuels = ["U91", "E10", "P98", "P95", "DL"]
    if "fueltype" in df.columns:
        df = df[df["fueltype"].isin(common_fuels)]

    # Remove null or <=0 prices
    if "price" in df.columns:
        df = df.dropna(subset=["price"])
        df = df[df["price"] > 0]

    # Ensure coordinates exist and are numeric
    if "lat" in df.columns and "lng" in df.columns:
        df["lat"] = pd.to_numeric(df["lat"], errors="coerce")
        df["lng"] = pd.to_numeric(df["lng"], errors="coerce")
        df = df.dropna(subset=["lat", "lng"])

    return df

def predict_fuel_spike(df: pd.DataFrame) -> dict:
    """
    Spike Predictor Engine (Placeholder logic).
    Evaluates current average prices to determine if a spike is imminent.
    """
    if df.empty:
        return {"imminent_spike": False, "probability": 0.0, "recommendation": "No data available."}
        
    u91_df = df[df["fueltype"] == "U91"] if "fueltype" in df.columns else pd.DataFrame()
    
    if not u91_df.empty:
        avg_price = u91_df["price"].mean()
        
        # Simple threshold logic for Sydney fuel cycle
        if avg_price < 185.0:
            return {"imminent_spike": True, "probability": 85.0, "recommendation": "Fill Up Now!"}
        elif avg_price > 195.0:
            return {"imminent_spike": False, "probability": 15.0, "recommendation": "Safe to Wait (Peak cycle)"}
        else:
            return {"imminent_spike": False, "probability": 45.0, "recommendation": "Monitor Prices"}
            
    return {"imminent_spike": False, "probability": 0.0, "recommendation": "Insufficient data"}


def build_weekly_forecast(
    df: pd.DataFrame,
    fuel_type: str,
    today: date | None = None,
) -> dict:
    """Build this week's daily actual averages and simple remaining-week estimates."""
    today = today or datetime.now(SYDNEY_TIMEZONE).date()
    week_start = today - timedelta(days=today.weekday())
    week_dates = [week_start + timedelta(days=offset) for offset in range(7)]

    weekly_df = (
        df[df["fueltype"] == fuel_type].copy()
        if not df.empty and "fueltype" in df.columns
        else pd.DataFrame()
    )
    actual_by_date: dict[date, float] = {}
    if "lastupdated" in weekly_df.columns and "price" in weekly_df.columns:
        def local_date(value: object) -> date | None:
            timestamp = pd.to_datetime(value, errors="coerce")
            if pd.isna(timestamp):
                return None
            if timestamp.tzinfo is not None:
                timestamp = timestamp.tz_convert(SYDNEY_TIMEZONE)
            return timestamp.date()

        weekly_df["_actual_date"] = weekly_df["lastupdated"].map(local_date)
        observed_mask = weekly_df["_actual_date"].map(
            lambda observed_date: observed_date is not None
            and week_start <= observed_date <= today
        )
        observed = weekly_df[observed_mask].copy()
        observed["price"] = pd.to_numeric(observed["price"], errors="coerce")
        observed = observed.dropna(subset=["price"])
        actual_by_date = (
            observed.groupby("_actual_date")["price"].mean().to_dict()
        )

    current_prices = (
        pd.to_numeric(weekly_df.get("price", pd.Series(dtype=float)), errors="coerce")
        .dropna()
    )
    forecast_by_date: dict[date, float] = {}
    if not current_prices.empty:
        baseline_date = max(actual_by_date) if actual_by_date else today
        baseline = (
            actual_by_date[baseline_date]
            if actual_by_date
            else float(current_prices.mean())
        )
        slope = 0.0
        if len(actual_by_date) >= 2:
            first_date, last_date = min(actual_by_date), max(actual_by_date)
            elapsed_days = (last_date - first_date).days
            if elapsed_days:
                slope = (actual_by_date[last_date] - actual_by_date[first_date]) / elapsed_days

        for day in week_dates:
            if day >= today:
                forecast_by_date[day] = round(
                    baseline + slope * (day - baseline_date).days, 1
                )

    rows = [
        {
            "label": day.strftime("%a, %d %b"),
            "actual": round(actual_by_date[day], 1) if day in actual_by_date else None,
            "forecast": forecast_by_date.get(day),
        }
        for day in week_dates
    ]
    return {
        "labels": [row["label"] for row in rows],
        "actual": [row["actual"] for row in rows],
        "forecast": [row["forecast"] for row in rows],
        "rows": rows,
        "has_data": not current_prices.empty,
        "has_actuals": bool(actual_by_date),
    }


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

def calculate_distances(df: pd.DataFrame, user_lat: float, user_lng: float) -> pd.DataFrame:
    if df.empty or user_lat is None or user_lng is None:
        return df
    
    user_lat, user_lng = float(user_lat), float(user_lng)
    df['distance_km'] = df.apply(lambda row: haversine(user_lat, user_lng, row['lat'], row['lng']), axis=1)
    return df
