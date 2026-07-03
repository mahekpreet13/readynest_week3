# 🚀 Streamlit Cloud Deployment Guide

## Step 1: Prepare Your Repository

Your files are already set up:
- ✅ `streamlit_app.py` - Your Streamlit app (entry point)
- ✅ `requirements.txt` - Python dependencies
- ✅ `.streamlit/config.toml` - Streamlit configuration
- ✅ `generate_analysis.py` - Analysis script
- ✅ `outputs/` - Pregenerated data and charts

**Important:** Make sure `outputs/` directory is committed to git with the CSV files and charts.

```bash
git add .
git commit -m "Add Streamlit app and deployment files"
git push
```

---

## Step 2: Create Streamlit Cloud Account

1. Go to **https://streamlit.io/cloud**
2. Click **"Sign up"** or **"Sign in"**
3. Choose **GitHub authentication** (recommended)
4. Authorize Streamlit to access your GitHub account

---

## Step 3: Deploy Your App

### Option A: Deploy via Streamlit Cloud UI (Easiest)

1. Visit **https://share.streamlit.io**
2. Click **"New app"** button (top right)
3. Fill in the deployment form:
   - **Repository:** `mahekpreet13/readynest_week3` (your GitHub repo)
   - **Branch:** `main`
   - **Main file path:** `streamlit_app.py`
4. Click **"Deploy!"**

Streamlit will:
- Clone your repo
- Install `requirements.txt`
- Run `streamlit_app.py`
- Deploy to a public URL in ~2-5 minutes

### Option B: Deploy via CLI

```bash
# Install Streamlit CLI
pip install streamlit

# Login to Streamlit (opens browser)
streamlit login

# Deploy
streamlit run streamlit_app.py --logger.level=debug
```

---

## Step 4: Verify Deployment

After deployment, you'll get a URL like:
```
https://readynest-week3.streamlit.app
```

✅ **Check that:**
- App loads without errors
- All tabs display data
- Filters work
- Charts appear in the "Charts" tab

---

## Step 5: Troubleshooting

### Error: "ModuleNotFoundError: No module named 'matplotlib'"
→ Already fixed in `requirements.txt`. Redeploy by pushing a new commit.

### Error: "No data found"
→ Run `generate_analysis.py` locally and commit the `outputs/` directory:
```bash
python generate_analysis.py
git add outputs/
git commit -m "Add generated analysis outputs"
git push
```

### App runs slowly
→ Data is cached with `@st.cache_data`, so second load is instant. First load (~30s) is normal.

### Charts not showing
→ Ensure `outputs/charts/` exists with PNG files. Run:
```bash
python generate_analysis.py
git add outputs/charts/
git commit -m "Add generated charts"
git push
```

---

## Step 6: Configure App Settings (Optional)

After deployment:

1. Go to your app URL → Click **"☰" menu** (top right)
2. Select **"Settings"**
3. Configure:
   - **General:** Rerun script on file change, etc.
   - **Secrets:** Add API keys (optional for this app)
   - **Advanced:** Memory, worker threads, etc.

---

## Step 7: Monitor Logs

After deployment, logs appear in Streamlit Cloud:

1. Open your app page (https://share.streamlit.io)
2. Click your app
3. Click **"Logs"** tab to debug issues

---

## Quick Checklist Before Deployment

- [ ] `streamlit_app.py` exists and runs locally
- [ ] `requirements.txt` has all dependencies (streamlit, matplotlib, pandas, openpyxl)
- [ ] `outputs/` directory is committed with CSV and PNG files
- [ ] Latest changes pushed to GitHub
- [ ] Streamlit Cloud account created
- [ ] GitHub repo is public or shared with Streamlit

---

## Run Locally (Before Deploying)

Test your app locally:

```bash
# Install dependencies
pip install -r requirements.txt

# Run the app
streamlit run streamlit_app.py
```

Browser will open to `http://localhost:8501`. Test filters, tabs, and downloads before deploying.

---

## Next Steps

- Monitor your app at **https://share.streamlit.io**
- Share the deployment URL with stakeholders
- Update app by pushing new commits to `main` (auto-deploys)
- For custom domain, upgrade to Streamlit Cloud Pro

---

**Need help?** Check Streamlit docs: https://docs.streamlit.io/deploy
