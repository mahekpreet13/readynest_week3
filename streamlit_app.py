import streamlit as st
import pandas as pd
from pathlib import Path
import os

# Set page config
st.set_page_config(
    page_title="Jharkhand Business Analysis",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Load data
@st.cache_data
def load_data():
    output_dir = Path("outputs")
    data_file = output_dir / "cleaned_business_data.csv"
    
    if data_file.exists():
        return pd.read_csv(data_file)
    return None

@st.cache_data
def load_analysis():
    output_dir = Path("outputs")
    files = {
        "category": output_dir / "category_analysis.csv",
        "city": output_dir / "city_analysis.csv",
        "location": output_dir / "location_analysis.csv",
        "top_10": output_dir / "top_10_business_opportunities.csv",
    }
    results = {}
    for key, path in files.items():
        if path.exists():
            results[key] = pd.read_csv(path)
    return results

# Main app
st.title("📊 Jharkhand Business Digital Opportunity Analysis")
st.markdown("Identify high-potential businesses lacking digital presence in Jharkhand")

# Load data
data = load_data()
analysis = load_analysis()

if data is None:
    st.error("⚠️ No data found. Please run `generate_analysis.py` first to generate analysis files.")
    st.info("Run this in terminal: `python generate_analysis.py`")
else:
    # Sidebar filters
    st.sidebar.header("🔍 Filters")
    
    selected_category = st.sidebar.multiselect(
        "Category",
        options=sorted(data["Category"].unique()),
        default=None
    )
    
    selected_city = st.sidebar.multiselect(
        "City",
        options=sorted(data["City"].unique()),
        default=None
    )
    
    opportunity_level = st.sidebar.multiselect(
        "Opportunity Level",
        options=["High", "Medium", "Low"],
        default=["High"]
    )
    
    # Apply filters
    filtered_data = data.copy()
    if selected_category:
        filtered_data = filtered_data[filtered_data["Category"].isin(selected_category)]
    if selected_city:
        filtered_data = filtered_data[filtered_data["City"].isin(selected_city)]
    if opportunity_level:
        filtered_data = filtered_data[filtered_data["Opportunity_Level"].isin(opportunity_level)]
    
    # Key metrics
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        total = len(filtered_data)
        st.metric("Total Businesses", f"{total:,}")
    with col2:
        no_website = len(filtered_data[~filtered_data["Has_Website"]])
        st.metric("No Website", f"{no_website:,}", f"{(no_website/total*100):.1f}%" if total > 0 else "0%")
    with col3:
        high_opp = len(filtered_data[filtered_data["Opportunity_Level"] == "High"])
        st.metric("High Opportunity", f"{high_opp:,}")
    with col4:
        avg_rating = filtered_data["Rating"].mean()
        st.metric("Avg Rating", f"{avg_rating:.2f}⭐")
    
    # Tabs
    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        ["🎯 Top Opportunities", "📈 Analysis", "🗂️ Browse", "📍 Charts", "📋 Raw Data"]
    )
    
    # Tab 1: Top Opportunities
    with tab1:
        if "top_10" in analysis:
            st.dataframe(
                analysis["top_10"],
                use_container_width=True,
                hide_index=True
            )
        else:
            st.info("Top 10 analysis not available")
    
    # Tab 2: Summary Analysis
    with tab2:
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Category Analysis")
            if "category" in analysis:
                st.dataframe(
                    analysis["category"],
                    use_container_width=True,
                    hide_index=True
                )
        with col2:
            st.subheader("City Analysis")
            if "city" in analysis:
                st.dataframe(
                    analysis["city"],
                    use_container_width=True,
                    hide_index=True
                )
    
    # Tab 3: Browse Data
    with tab3:
        st.subheader(f"Browsing {len(filtered_data):,} businesses")
        
        sort_by = st.selectbox(
            "Sort by",
            ["Opportunity_Score", "Rating", "Business_Name"],
            index=0
        )
        
        display_cols = [
            "Business_Name", "Category", "City", "Locality", 
            "Rating", "Has_Website", "Opportunity_Score", "Opportunity_Level"
        ]
        
        sorted_data = filtered_data.sort_values(sort_by, ascending=False)
        st.dataframe(
            sorted_data[display_cols],
            use_container_width=True,
            hide_index=True
        )
    
    # Tab 4: Charts
    with tab4:
        charts_dir = Path("outputs/charts")
        if charts_dir.exists():
            chart_files = sorted(charts_dir.glob("*.png"))
            if chart_files:
                cols = st.columns(2)
                for idx, chart_file in enumerate(chart_files):
                    with cols[idx % 2]:
                        st.image(str(chart_file), use_container_width=True)
            else:
                st.info("No charts available. Run `generate_analysis.py` to generate them.")
        else:
            st.info("Charts directory not found.")
    
    # Tab 5: Raw Data Export
    with tab5:
        st.subheader("Download Data")
        
        # CSV export
        csv = filtered_data.to_csv(index=False).encode()
        st.download_button(
            label="📥 Download as CSV",
            data=csv,
            file_name="filtered_business_data.csv",
            mime="text/csv"
        )
        
        st.divider()
        st.info(f"Total records: {len(filtered_data):,}")

# Footer
st.divider()
st.caption("📊 Jharkhand Commercial POI Dataset | Generated with Streamlit")
