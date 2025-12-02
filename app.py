import streamlit as st
import pandas as pd
import requests
import folium
from streamlit_folium import st_folium
from datetime import datetime, timedelta
import altair as alt

# -----------------------------------------------------------------------------
# 1. CONFIGURATION & CONSTANTS
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="StormWatch PH | Command Center",
    page_icon="🌪️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Geographic Constraints (Philippines)
PH_LAT_MIN, PH_LAT_MAX = 4.0, 22.0
PH_LON_MIN, PH_LON_MAX = 114.0, 128.0

# Major Cities (Added Tacloban & Puerto Princesa)
CITIES = {
    "Manila": {"lat": 14.5995, "lon": 120.9842},
    "Cebu City": {"lat": 10.3157, "lon": 123.8854},
    "Davao City": {"lat": 7.1907, "lon": 125.4553},
    "Baguio": {"lat": 16.4023, "lon": 120.5960},
    "Tacloban": {"lat": 11.2433, "lon": 125.0047},
    "Puerto Princesa": {"lat": 9.7392, "lon": 118.7833}
}

# API Endpoints
USGS_API_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
TECTONIC_PLATES_URL = "https://raw.githubusercontent.com/fraxen/tectonicplates/master/GeoJSON/PB2002_boundaries.json"

# -----------------------------------------------------------------------------
# 2. CUSTOM CSS (Cyberpunk / Command Center Aesthetic)
# -----------------------------------------------------------------------------
st.markdown("""
    <style>
    /* Global Dark Theme */
    .stApp {
        background-color: #0b0c10;
        color: #c5c6c7;
    }
    
    /* Metrics Cards */
    div[data-testid="metric-container"] {
        background-color: #1f2833;
        border: 1px solid #45a29e;
        padding: 10px;
        border-radius: 5px;
        box-shadow: 0 0 10px rgba(69, 162, 158, 0.1);
        transition: transform 0.2s;
    }
    div[data-testid="metric-container"]:hover {
        transform: scale(1.02);
        border-color: #66fcf1;
    }
    
    /* Metric Text */
    div[data-testid="stMetricValue"] {
        color: #66fcf1;
        font-family: 'Courier New', monospace;
        font-weight: bold;
    }
    
    /* Sidebar */
    section[data-testid="stSidebar"] {
        background-color: #111;
        border-right: 1px solid #45a29e;
    }
    
    /* Alert Box Style */
    .alert-box {
        border-left: 5px solid #ff4b4b;
        background-color: #2b1111;
        padding: 15px;
        margin-bottom: 10px;
        border-radius: 3px;
        box-shadow: 2px 2px 5px rgba(0,0,0,0.5);
    }
    
    /* Footer Style */
    .footer-credit {
        position: fixed;
        bottom: 0;
        left: 0;
        width: 100%;
        color: #888;
        font-size: 0.8em;
        text-align: center;
        padding: 10px;
    }
    
    /* Headings */
    h1, h2, h3 {
        color: #fff;
        font-family: 'Helvetica Neue', sans-serif;
        text-transform: uppercase;
        letter-spacing: 1px;
    }
    </style>
    """, unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# 3. HELPER FUNCTIONS
# -----------------------------------------------------------------------------
def get_wind_direction(degrees):
    directions = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    idx = int((degrees + 22.5) / 45) % 8
    return directions[idx]

# -----------------------------------------------------------------------------
# 4. DATA INGESTION ENGINE
# -----------------------------------------------------------------------------

@st.cache_data(ttl=300)
def fetch_earthquake_data():
    try:
        response = requests.get(USGS_API_URL, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        parsed_data = []
        for item in data.get('features', []):
            lon = item['geometry']['coordinates'][0]
            lat = item['geometry']['coordinates'][1]
            mag = item['properties']['mag']
            
            # Filter for PH Bounding Box
            if (PH_LAT_MIN <= lat <= PH_LAT_MAX) and (PH_LON_MIN <= lon <= PH_LON_MAX):
                # Convert timestamp to PHT (UTC+8)
                utc_time = datetime.fromtimestamp(item['properties']['time'] / 1000)
                pht_time = utc_time + timedelta(hours=8)
                
                parsed_data.append({
                    "place": item['properties']['place'],
                    "magnitude": mag,
                    "time": pht_time,
                    "lat": lat,
                    "lon": lon,
                    "depth": item['geometry']['coordinates'][2],
                    "status": "CRITICAL" if mag >= 5.0 else "WARNING" if mag >= 4.0 else "NORMAL"
                })
        
        df = pd.DataFrame(parsed_data)
        if not df.empty:
            df = df.sort_values(by="time", ascending=False)
        return df
    except Exception as e:
        st.error(f"⚠️ Error fetching quake data: {e}")
        return pd.DataFrame()

@st.cache_data(ttl=900)
def fetch_weather_data():
    weather_data = []
    for city, coords in CITIES.items():
        try:
            params = {
                "latitude": coords["lat"],
                "longitude": coords["lon"],
                "current_weather": "true",
                "hourly": "relativehumidity_2m,surface_pressure,apparent_temperature"
            }
            response = requests.get(OPEN_METEO_URL, params=params, timeout=5)
            data = response.json()
            
            current = data.get("current_weather", {})
            hourly = data.get("hourly", {})
            
            # Get current hour index (approximate)
            current_hour_idx = 0 
            
            weather_data.append({
                "city": city,
                "lat": coords["lat"],
                "lon": coords["lon"],
                "temp": current.get("temperature"),
                "feels_like": hourly.get("apparent_temperature", [0])[current_hour_idx],
                "wind_speed": current.get("windspeed"),
                "wind_dir": get_wind_direction(current.get("winddirection", 0)),
                "humidity": hourly.get("relativehumidity_2m", [0])[current_hour_idx],
                "pressure": hourly.get("surface_pressure", [0])[current_hour_idx]
            })
        except Exception:
            continue
    return pd.DataFrame(weather_data)

# -----------------------------------------------------------------------------
# 5. VISUALIZATION ENGINE
# -----------------------------------------------------------------------------

def create_map(quake_df, weather_df):
    # Centered nicely on the archipelago
    m = folium.Map(
        location=[12.0, 122.0], 
        zoom_start=6, 
        tiles="CartoDB dark_matter",
        control_scale=True
    )

    # Layer: Tectonic Plates
    folium.GeoJson(
        TECTONIC_PLATES_URL,
        name="Tectonic Plates",
        style_function=lambda x: {'color': '#ff6f61', 'weight': 1.5, 'opacity': 0.4}
    ).add_to(m)

    # Layer: Earthquakes
    if not quake_df.empty:
        for _, row in quake_df.iterrows():
            color = "#45a29e" # Teal (Small)
            if row['magnitude'] >= 4.0: color = "#FFA500" # Orange
            if row['magnitude'] >= 5.0: color = "#FF0000" # Red
            
            folium.CircleMarker(
                location=[row['lat'], row['lon']],
                radius=row['magnitude'] * 3,
                color=color,
                fill=True,
                fill_color=color,
                fill_opacity=0.7,
                popup=f"M {row['magnitude']} | {row['place']}"
            ).add_to(m)

    # Layer: Weather Markers (Styled for Command Center)
    if not weather_df.empty:
        for _, row in weather_df.iterrows():
            # Compact HTML Label
            html = f"""
            <div style="
                background-color: rgba(0, 0, 0, 0.6);
                border: 1px solid #45a29e;
                color: #66fcf1;
                padding: 2px;
                border-radius: 4px;
                font-size: 9px;
                text-align: center;
                white-space: nowrap;
                font-family: sans-serif;">
                {row['city']}<br>
                <span style="color: white; font-weight:bold;">{row['temp']}°C</span>
            </div>
            """
            
            # Tooltip contains the detailed info (Mouse over to see)
            detailed_info = f"""
            <b>{row['city']}</b><br>
            Temp: {row['temp']}°C<br>
            Feels Like: {row['feels_like']}°C<br>
            Wind: {row['wind_speed']} km/h ({row['wind_dir']})<br>
            Humidity: {row['humidity']}%
            """
            
            icon = folium.DivIcon(html=html)
            folium.Marker(
                location=[row['lat'], row['lon']],
                icon=icon,
                tooltip=detailed_info
            ).add_to(m)

    return m

# -----------------------------------------------------------------------------
# 6. MAIN APPLICATION
# -----------------------------------------------------------------------------

def main():
    # --- Sidebar ---
    with st.sidebar:
        st.title("⚙️ SETTINGS")
        
        if st.button("🔄 Refresh Data"):
            st.cache_data.clear()
            
        min_mag = st.slider("Filter: Min Magnitude", 0.0, 7.0, 1.0)
        
        st.markdown("---")
        st.subheader("⚠️ LIVE ALERT FEED")
        
        # Ingest Data
        quake_df = fetch_earthquake_data()
        weather_df = fetch_weather_data()
        
        # Apply Filters
        if not quake_df.empty:
            filtered_df = quake_df[quake_df['magnitude'] >= min_mag]
        else:
            filtered_df = pd.DataFrame()

        # Render Feed
        if not filtered_df.empty:
            for _, row in filtered_df.head(5).iterrows():
                border_color = "#ff4b4b" if row['magnitude'] >= 4.5 else "#45a29e"
                st.markdown(f"""
                <div class="alert-box" style="border-left: 5px solid {border_color};">
                    <span style="font-size: 1.1em; font-weight: bold; color: {border_color};">M {row['magnitude']}</span>
                    <span style="color: #ccc;"> • {row['place']}</span><br>
                    <small style="color: #888;">{row['time'].strftime('%I:%M %p')} (PHT) | Depth: {row['depth']}km</small>
                </div>
                """, unsafe_allow_html=True)
        else:
            st.info("No active alerts matching criteria.")

        st.markdown("---")
        st.markdown("### 📞 HOTLINES")
        st.markdown("""
        <div style="font-size: 0.9em; color: #ccc;">
        <b>NDRRMC:</b> (02) 8911-5061<br>
        <b>RED CROSS:</b> 143 / (02) 8790-2300<br>
        <b>COAST GUARD:</b> (02) 8527-8481
        </div>
        """, unsafe_allow_html=True)
        
        # SIGNATURE AT BOTTOM
        st.markdown("<br><br><br>", unsafe_allow_html=True) # Spacer
        st.markdown("""
        <div style="text-align: center; color: #666; font-size: 0.8em;">
            Project StormWatch v1.0<br>
            Made by <b>Jann Elijah Limpiado</b>
        </div>
        """, unsafe_allow_html=True)

    # --- Main Content ---
    
    # Title Section
    col_header, col_time = st.columns([3, 1])
    with col_header:
        st.title("🌪️ STORM WATCH PH")
        st.caption("REAL-TIME DISASTER MONITORING & ANALYTICS")
    with col_time:
        st.markdown(f"""
        <div style="text-align: right; color: #45a29e; font-family: monospace;">
        SYSTEM TIME (PHT)<br>
        <span style="font-size: 1.5em;">{datetime.now().strftime('%H:%M:%S')}</span>
        </div>
        """, unsafe_allow_html=True)

    # 1. KPI Cards
    m1, m2, m3, m4 = st.columns(4)
    
    quake_count = len(filtered_df)
    max_mag_val = filtered_df['magnitude'].max() if not filtered_df.empty else 0
    avg_temp = weather_df['temp'].mean() if not weather_df.empty else 0
    
    # Find hottest city logic
    hottest_city = "N/A"
    max_heat_index = 0
    if not weather_df.empty:
        max_row = weather_df.loc[weather_df['feels_like'].idxmax()]
        hottest_city = max_row['city']
        max_heat_index = max_row['feels_like']

    m1.metric("DETECTED QUAKES (24H)", quake_count)
    m2.metric("MAX MAGNITUDE", f"{max_mag_val}", delta="Normal" if max_mag_val < 4 else "Alert", delta_color="inverse")
    m3.metric("AVG TEMP (PH)", f"{avg_temp:.1f}°C")
    m4.metric(f"MAX HEAT INDEX ({hottest_city})", f"{max_heat_index:.1f}°C", delta="Feels Like")

    # 2. Map Section
    st.markdown("### 🗺️ GEOSPATIAL OVERVIEW")
    map_obj = create_map(filtered_df, weather_df)
    st_folium(map_obj, width="100%", height=550)

    # 3. Analytics Section
    st.markdown("### 📊 SEISMIC TIMELINE (24H)")
    
    if not filtered_df.empty:
        # Altair Chart
        chart = alt.Chart(filtered_df).mark_bar(width=20).encode(
            x=alt.X('time:T', title='Time (PHT)', axis=alt.Axis(format='%H:%M')),
            y=alt.Y('magnitude:Q', title='Magnitude'),
            color=alt.Color('magnitude', scale=alt.Scale(domain=[2, 8], scheme='reds'), legend=None),
            tooltip=['place', 'magnitude', alt.Tooltip('time', format='%I:%M %p')]
        ).properties(
            height=250,
            background='transparent'
        ).configure_axis(
            labelColor='#c5c6c7',
            titleColor='#45a29e',
            gridColor='#333'
        ).configure_view(
            strokeWidth=0
        )
        
        st.altair_chart(chart, use_container_width=True)
    else:
        st.info("No seismic activity detected in the current timeframe.")

if __name__ == "__main__":
    main()