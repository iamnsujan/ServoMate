from typing import Optional
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app.services.fuel_api import fetch_fuel_data, get_dummy_data
from app.services.analytics import process_fuel_data, predict_fuel_spike, calculate_distances
from app.services.map_generator import generate_cheapest_stations_map

app = FastAPI(title="ServoMate API", version="1.0.0")

BASE_DIR = Path(__file__).resolve().parent

# Set up templates and static files
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, lat: Optional[float] = None, lng: Optional[float] = None, fuel: str = "U91"):
    """
    Renders the ServoMate frontend dashboard.
    """
    # Fetch live data, fallback to dummy
    raw_data = fetch_fuel_data()
    if not raw_data:
        raw_data = get_dummy_data()
        
    # Process into DataFrame
    df = process_fuel_data(raw_data)
    
    if lat is not None and lng is not None:
        df = calculate_distances(df, lat, lng)
    
    # Run predictive engine
    prediction = predict_fuel_spike(df)
    
    # Calculate nearest and cheapest for the selected fuel
    cheapest = None
    closest = None
    
    import pandas as pd
    if not df.empty and "fueltype" in df.columns:
        f_df = df[df["fueltype"] == fuel]
        if not f_df.empty:
            if "price" in f_df.columns:
                c_idx = f_df["price"].idxmin()
                if pd.notna(c_idx):
                    row = f_df.loc[c_idx]
                    cheapest = {"name": row.get("stationname"), "price": row.get("price"), "dist": round(row.get("distance_km"), 2) if "distance_km" in row and pd.notna(row.get("distance_km")) else None}
            
            if "distance_km" in f_df.columns:
                d_idx = f_df["distance_km"].idxmin()
                if pd.notna(d_idx):
                    row = f_df.loc[d_idx]
                    closest = {"name": row.get("stationname"), "price": row.get("price"), "dist": round(row.get("distance_km"), 2)}

    # Generate Map HTML
    map_html = generate_cheapest_stations_map(df, top_n=10, fuel_type=fuel, user_lat=lat, user_lng=lng)
    
    return templates.TemplateResponse("index.html", {
        "request": request,
        "prediction": prediction,
        "map_html": map_html,
        "has_location": lat is not None and lng is not None,
        "current_fuel": fuel,
        "cheapest": cheapest,
        "closest": closest,
        "user_lat": lat,
        "user_lng": lng
    })

@app.get("/api/predict")
async def get_prediction():
    """
    JSON API endpoint to get the current prediction.
    """
    raw_data = fetch_fuel_data() or get_dummy_data()
    df = process_fuel_data(raw_data)
    return predict_fuel_spike(df)
