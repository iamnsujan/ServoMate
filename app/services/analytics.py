import pandas as pd
import math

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
