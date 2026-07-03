"""
Jharkhand Business Analysis Dashboard
Main Streamlit app for Streamlit Cloud deployment
"""

import streamlit as st
from pathlib import Path
import sys

# Configure page
st.set_page_config(
    page_title="Jharkhand Business Analysis",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Add styling
st.markdown("""
    <style>
        [data-testid="stMetric"] {
            background-color: #f0f2f6;
            padding: 10px;
            border-radius: 5px;
        }
    </style>
""", unsafe_allow_html=True)

def run_analysis_if_needed():
    """Run generate_analysis.py if outputs don't exist"""
    outputs_dir = Path("outputs")
    
    # Check if key outputs exist
    required_files = [
        outputs_dir / "cleaned_business_data.csv",
        outputs_dir / "dashboard.html",
    ]
    
    if not all(f.exists() for f in required_files):
        st.info("⏳ Generating analysis... This may take a moment.")
        try:
            # Import generate_analysis module
            import generate_analysis
            # Call the main() function to generate analysis
            generate_analysis.main()
            st.success("✓ Analysis generated successfully!")
        except FileNotFoundError as e:
            st.error(f"⚠️ Source data file not found: {str(e)}")
            st.info("Please ensure the Jharkhand dataset file is available or run the analysis locally first.")
            st.stop()
        except Exception as e:
            st.error(f"Error generating analysis: {str(e)}")
            import traceback
            st.code(traceback.format_exc())
            st.stop()

def main():
    st.title("📊 Jharkhand Google Maps Business Analysis")
    st.markdown("---")
    
    # Generate analysis if needed
    run_analysis_if_needed()
    
    # Load and display the dashboard HTML
    dashboard_path = Path("outputs/dashboard.html")
    
    if dashboard_path.exists():
        with open(dashboard_path, "r", encoding="utf-8") as f:
            html_content = f.read()
        
        # Display the HTML dashboard
        st.components.v1.html(html_content, height=2000, scrolling=True)
    else:
        st.warning("Dashboard HTML not found. Please run the analysis.")

if __name__ == "__main__":
    main()
