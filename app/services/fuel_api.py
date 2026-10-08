import os
import requests
import datetime
from dotenv import load_dotenv

load_dotenv()

NSW_AUTH_HEADER = os.getenv("NSW_AUTH_HEADER")
NSW_FUEL_API_URL = os.getenv("NSW_FUEL_API_URL", "https://api.onegov.nsw.gov.au/FuelCheckApp/v1/fuel/prices")

def fetch_fuel_data():
    """
    Calls the live NSW FuelCheck API.
    Requires NSW_AUTH_HEADER to be set in .env.
    """
    if not NSW_AUTH_HEADER or "YOUR_BASE64_CREDENTIALS" in NSW_AUTH_HEADER:
        print("Warning: Valid NSW_AUTH_HEADER not found. Falling back to dummy data.")
        return None

    headers = {
        "Authorization": NSW_AUTH_HEADER,
        "Transactionid": "ServoMate_Req",
        "request_timestamp": datetime.datetime.now().strftime("%d/%m/%Y %I:%M:%S %p"),
        "Content-Type": "application/json"
    }
    
    try:
        response = requests.get(NSW_FUEL_API_URL, headers=headers, timeout=10)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        print(f"Error fetching fuel data: {e}")
        return None

def get_dummy_data():
    """
    Dummy response for testing offline or without valid API credentials.
    """
    return {
        "prices": [
            {"stationcode": "1001", "fueltype": "U91", "price": 182.9, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8688, "lng": 151.2093, "stationname": "Sydney CBD Station", "brand": "Brand A"},
            {"stationcode": "1002", "fueltype": "E10", "price": 179.5, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8788, "lng": 151.2193, "stationname": "Surry Hills Station", "brand": "Brand B"},
            {"stationcode": "1003", "fueltype": "U91", "price": 189.9, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8888, "lng": 151.1993, "stationname": "Newtown Station", "brand": "Brand C"},
            {"stationcode": "1004", "fueltype": "P98", "price": 205.9, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8588, "lng": 151.2293, "stationname": "Bondi Station", "brand": "Brand D"},
            {"stationcode": "1005", "fueltype": "U91", "price": 181.5, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8488, "lng": 151.2093, "stationname": "North Sydney Station", "brand": "Brand E"},
            {"stationcode": "1006", "fueltype": "U91", "price": 195.9, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8988, "lng": 151.1893, "stationname": "Marrickville Station", "brand": "Brand F"},
        ]
    }
