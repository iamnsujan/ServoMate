import os
import folium
import pandas as pd
from dotenv import load_dotenv

load_dotenv()

CARTO_API_KEY = os.getenv("CARTO_API_KEY", "")

def generate_cheapest_stations_map(df: pd.DataFrame, top_n: int = 10, fuel_type: str = "U91", user_lat: float = None, user_lng: float = None) -> str:
    """
    Generates an interactive Folium map centered on user or Sydney.
    Plots the cheapest and closest stations.
    """
    center_coords = [user_lat, user_lng] if user_lat and user_lng else [-33.8688, 151.2093]
    
    if CARTO_API_KEY:
        tiles_url = f"https://basemaps.cartocdn.com/rastertiles/voyager/{{z}}/{{x}}/{{y}}.png?key={CARTO_API_KEY}"
        m = folium.Map(location=center_coords, zoom_start=12, tiles=tiles_url, attr='&copy; <a href="https://carto.com/attributions">CARTO</a>')
    else:
        m = folium.Map(location=center_coords, zoom_start=12, tiles="CartoDB positron")
        
    if df.empty:
        return m._repr_html_()
        
    if "fueltype" in df.columns and fuel_type:
        filtered_df = df[df["fueltype"] == fuel_type]
    else:
        filtered_df = df
        
    if user_lat and user_lng and "distance_km" in filtered_df.columns:
        # Add user marker
        folium.Marker(
            location=[user_lat, user_lng],
            popup="<b>Your Location</b>",
            icon=folium.Icon(color="blue", icon="user", prefix="fa")
        ).add_to(m)
        
        if "price" in filtered_df.columns:
            cheapest_df = filtered_df.sort_values(by="price").head(5)
            closest_df = filtered_df.sort_values(by="distance_km").head(5)
            stations_to_plot = pd.concat([cheapest_df, closest_df]).drop_duplicates(subset=["stationcode"]) if "stationcode" in filtered_df.columns else pd.concat([cheapest_df, closest_df]).drop_duplicates()
        else:
            stations_to_plot = filtered_df.head(top_n)
    else:
        if "price" in filtered_df.columns:
            stations_to_plot = filtered_df.sort_values(by="price").head(top_n)
        else:
            stations_to_plot = filtered_df.head(top_n)
            
    for _, row in stations_to_plot.iterrows():
        lat = row.get("lat")
        lng = row.get("lng")
        price = row.get("price")
        name = row.get("stationname", "Unknown Station")
        brand = row.get("brand", "Unknown Brand")
        dist = row.get("distance_km", None)
        
        if price < 180:
            color = "green"
        elif price < 190:
            color = "orange"
        else:
            color = "red"
            
        dist_text = f"<br><b>Distance:</b> {dist:.2f} km" if dist is not None else ""
        popup_html = f"<b>{name}</b><br>{brand}<br><b>Price: {price}c</b>{dist_text}"
        
        folium.Marker(
            location=[lat, lng],
            popup=popup_html,
            icon=folium.Icon(color=color, icon="tint", prefix="fa")
        ).add_to(m)
        
    return m._repr_html_()
