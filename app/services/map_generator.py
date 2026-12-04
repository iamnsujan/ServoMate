import folium
import pandas as pd
from html import escape

def generate_cheapest_stations_map(df: pd.DataFrame, top_n: int = 10, fuel_type: str = "U91", user_lat: float = None, user_lng: float = None) -> str:
    """
    Generates an interactive Folium map centered on user or Sydney.
    Plots the cheapest and closest stations.
    """
    has_location = user_lat is not None and user_lng is not None
    center_coords = [user_lat, user_lng] if has_location else [-33.8688, 151.2093]
    
    m = folium.Map(location=center_coords, zoom_start=12, tiles="OpenStreetMap")
        
    if df.empty:
        return m._repr_html_()
        
    if "fueltype" in df.columns and fuel_type:
        filtered_df = df[df["fueltype"] == fuel_type]
    else:
        filtered_df = df
        
    if has_location:
        # Add user marker
        folium.Marker(
            location=[user_lat, user_lng],
            popup="<b>Your Location</b>",
            icon=folium.Icon(color="blue", icon="user", prefix="fa")
        ).add_to(m)
        
        cheapest_df = (
            filtered_df.sort_values(by="price").head(top_n)
            if "price" in filtered_df.columns
            else filtered_df.head(top_n)
        )
        closest_df = (
            filtered_df.sort_values(by="distance_km").head(top_n)
            if "distance_km" in filtered_df.columns
            else filtered_df.iloc[0:0]
        )
        stations_to_plot = pd.concat([cheapest_df, closest_df])
        if "stationcode" in filtered_df.columns:
            stations_to_plot = stations_to_plot.drop_duplicates(subset=["stationcode"])
        else:
            stations_to_plot = stations_to_plot.drop_duplicates()
        cheapest_indices = set(cheapest_df.index)
        closest_indices = set(closest_df.index)
    else:
        if "price" in filtered_df.columns:
            stations_to_plot = filtered_df.sort_values(by="price").head(top_n)
        else:
            stations_to_plot = filtered_df.head(top_n)
        cheapest_indices = set(stations_to_plot.index)
        closest_indices = set()
            
    for _, row in stations_to_plot.iterrows():
        lat = pd.to_numeric(row.get("lat"), errors="coerce")
        lng = pd.to_numeric(row.get("lng"), errors="coerce")
        if pd.isna(lat) or pd.isna(lng):
            continue
        price = row.get("price")
        name = escape(str(row.get("stationname", "Unknown Station")))
        brand = escape(str(row.get("brand", "Unknown Brand")))
        dist = row.get("distance_km", None)
        if pd.notna(price) and price < 180:
            color = "green"
        elif pd.notna(price) and price < 190:
            color = "orange"
        else:
            color = "red"

        if row.name in cheapest_indices and row.name in closest_indices:
            category = "Top cheapest and nearest"
        elif row.name in closest_indices:
            category = "Top nearest"
        else:
            category = "Top cheapest"
        dist_text = (
            f"<br><b>Distance:</b> {dist:.2f} km"
            if pd.notna(dist)
            else ""
        )
        price_text = f"<br><b>Price:</b> {price}c" if pd.notna(price) else ""
        popup_html = (
            f"<b>{name}</b><br>{brand}<br>{category}"
            f"{price_text}{dist_text}"
        )
        
        folium.Marker(
            location=[lat, lng],
            popup=popup_html,
            icon=folium.Icon(color=color, icon="tint", prefix="fa")
        ).add_to(m)
        
    return m._repr_html_()
