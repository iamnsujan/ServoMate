# ServoMate ⛽

Predictive Fuel Cycle Tracker & Dashboard for New South Wales.

## Features
- **FastAPI Backend**: High-performance asynchronous API for fetching and processing fuel data.
- **Data Analytics Pipeline**: Pandas-powered processing to clean API responses and an extensible Engine for predicting price spikes.
- **Interactive Mapping**: Folium-generated map showing the top 10 cheapest stations in Sydney.
- **Premium UI**: Modern, glassmorphism-styled dashboard using HTML/CSS (Vanilla).

## Setup Instructions

1. **Clone the repository / Enter the directory**
   ```bash
   cd /Users/sujanneupane/Desktop/projects/ServoMate
   ```

2. **Create a virtual environment (Optional but recommended)**
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

3. **Install Dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Environment Variables**
   Create a `.env` file in the root directory based on `.env.example`:
   ```bash
   cp .env.example .env
   ```
   **Important:** Open `.env` and replace `YOUR_BASE64_CREDENTIALS_HERE` with your actual Base64 Basic Auth string for the NSW Fuel API (e.g., `NSW_AUTH_HEADER="Basic R0pVdlcx...="`).

5. **Run the Application**
   ```bash
   uvicorn app.main:app --reload
   ```

6. **View the Dashboard**
   Open your browser and navigate to: `http://127.0.0.1:8000`

## Expanding the Prediction Engine
The predictive logic is located in `app/services/analytics.py` -> `predict_fuel_spike(df)`. It currently uses a placeholder threshold logic. You can expand this by integrating an ML model or more complex time-series analysis logic!
