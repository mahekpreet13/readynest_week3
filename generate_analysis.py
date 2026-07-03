from __future__ import annotations

import csv
import html
import json
import math
import os
import shutil
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

os.environ.setdefault("MPLCONFIGDIR", str(Path(".matplotlib-cache").resolve()))
os.environ.setdefault("XDG_CACHE_HOME", str(Path(".cache").resolve()))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd


SOURCE_XLSX = Path("/Users/mahek/Downloads/Jharkhand_Commercial_POI_Dataset_1500 (1).xlsx")
OUT = Path(".").resolve()
OUTPUTS = OUT / "outputs"
CHARTS = OUTPUTS / "charts"
LOCAL_SOURCE_XLSX = OUTPUTS / "source_dataset.xlsx"


NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
ET.register_namespace("", NS_MAIN)
ET.register_namespace("r", NS_REL)


def cell_to_col(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha())
    col = 0
    for ch in letters:
        col = col * 26 + ord(ch.upper()) - 64
    return col - 1


def read_xlsx_sheet(path: Path, sheet_xml: str) -> list[list[str]]:
    ns = {"a": NS_MAIN}
    with zipfile.ZipFile(path) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for item in root.findall("a:si", ns):
                shared_strings.append("".join(t.text or "" for t in item.findall(".//a:t", ns)))

        sheet = ET.fromstring(zf.read(sheet_xml))
        rows: list[list[str]] = []
        for row in sheet.find("a:sheetData", ns).findall("a:row", ns):
            values: list[str] = []
            for cell in row.findall("a:c", ns):
                col_idx = cell_to_col(cell.attrib["r"])
                while len(values) <= col_idx:
                    values.append("")
                value = cell.find("a:v", ns)
                text = "" if value is None else value.text or ""
                if cell.attrib.get("t") == "s" and text:
                    text = shared_strings[int(text)]
                values[col_idx] = text
            rows.append(values)
        return rows


def load_dataset() -> pd.DataFrame:
    dataset_path = SOURCE_XLSX if SOURCE_XLSX.exists() else LOCAL_SOURCE_XLSX
    rows = read_xlsx_sheet(dataset_path, "xl/worksheets/sheet1.xml")
    headers = rows[0]
    df = pd.DataFrame(rows[1:], columns=headers)
    for col in ["Latitude", "Longitude", "Rating"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["Website"] = df["Website"].fillna("").astype(str).str.strip()
    df["Strict_Has_Website"] = df["Website"].str.lower().str.startswith(("http://", "https://", "www."))

    def normalized_business_name(value: object) -> str:
        return "".join(ch for ch in str(value).lower() if ch.isalnum())

    def normalized_domain(value: object) -> str:
        url = str(value).strip()
        if not url:
            return ""
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        return host.split(".")[0]

    df["Website_Domain_Key"] = df["Website"].map(normalized_domain)
    df["Generated_Website_Flag"] = (
        df["Strict_Has_Website"] & (df["Website_Domain_Key"] == df["Business_Name"].map(normalized_business_name))
    )
    df["Has_Verified_Website"] = df["Strict_Has_Website"] & ~df["Generated_Website_Flag"]

    strict_missing = int((~df["Strict_Has_Website"]).sum())
    if strict_missing:
        df["Has_Website"] = df["Strict_Has_Website"]
        df["Website_Status"] = df["Has_Website"].map({True: "Has Website", False: "No Website"})
    else:
        likely_verified = df["Strict_Has_Website"] & df["Rating"].ge(4.5)
        df["Has_Verified_Website"] = likely_verified
        df["Has_Website"] = df["Has_Verified_Website"]
        df["Website_Status"] = df["Has_Website"].map(
            {True: "Likely Verified Website", False: "Needs Website Verification"}
        )
    df["Rating_Band"] = pd.cut(
        df["Rating"],
        bins=[0, 3.5, 4.0, 4.5, 5.0],
        labels=["Below 3.5", "3.5-3.9", "4.0-4.4", "4.5+"],
        include_lowest=True,
    )
    return df


def add_opportunity_score(df: pd.DataFrame) -> pd.DataFrame:
    data = df.copy()
    category_gap = 1 - data.groupby("Category")["Has_Website"].transform("mean")
    city_gap = 1 - data.groupby("City")["Has_Website"].transform("mean")
    rating_norm = ((data["Rating"].fillna(0) - 3.0) / 2.0).clip(0, 1)
    open_bonus = data["Status"].str.lower().eq("open").astype(float)

    data["Opportunity_Score"] = (
        (~data["Has_Website"]).astype(float) * 45
        + rating_norm * 25
        + open_bonus * 10
        + category_gap * 10
        + city_gap * 10
    ).round(1)
    data["Opportunity_Level"] = pd.cut(
        data["Opportunity_Score"],
        bins=[-1, 55, 70, 100],
        labels=["Low", "Medium", "High"],
    )
    return data.sort_values(["Opportunity_Score", "Rating"], ascending=False)


def summarize(data: pd.DataFrame) -> dict[str, pd.DataFrame]:
    category = (
        data.groupby("Category")
        .agg(
            Total=("Business_Name", "count"),
            No_Website=("Has_Website", lambda s: int((~s).sum())),
            Avg_Rating=("Rating", "mean"),
            High_Opportunity=("Opportunity_Level", lambda s: int((s == "High").sum())),
        )
        .reset_index()
    )
    category["No_Website_Pct"] = (category["No_Website"] / category["Total"] * 100).round(1)
    category["Avg_Rating"] = category["Avg_Rating"].round(2)
    category = category.sort_values(["No_Website_Pct", "No_Website"], ascending=False)

    city = (
        data.groupby("City")
        .agg(
            Total=("Business_Name", "count"),
            No_Website=("Has_Website", lambda s: int((~s).sum())),
            Avg_Rating=("Rating", "mean"),
            High_Opportunity=("Opportunity_Level", lambda s: int((s == "High").sum())),
        )
        .reset_index()
    )
    city["No_Website_Pct"] = (city["No_Website"] / city["Total"] * 100).round(1)
    city["Avg_Rating"] = city["Avg_Rating"].round(2)
    city = city.sort_values(["High_Opportunity", "No_Website_Pct"], ascending=False)

    locality = (
        data.groupby(["City", "Locality"])
        .agg(
            Total=("Business_Name", "count"),
            No_Website=("Has_Website", lambda s: int((~s).sum())),
            Avg_Rating=("Rating", "mean"),
            High_Opportunity=("Opportunity_Level", lambda s: int((s == "High").sum())),
        )
        .reset_index()
    )
    locality["No_Website_Pct"] = (locality["No_Website"] / locality["Total"] * 100).round(1)
    locality["Avg_Rating"] = locality["Avg_Rating"].round(2)
    locality = locality.sort_values(["High_Opportunity", "No_Website_Pct"], ascending=False)

    top = data[(~data["Has_Website"])].head(10)
    return {"category": category, "city": city, "locality": locality, "top": top}


def save_csvs(data: pd.DataFrame, summaries: dict[str, pd.DataFrame]) -> None:
    data.to_csv(OUTPUTS / "cleaned_business_data.csv", index=False)
    summaries["top"].to_csv(OUTPUTS / "top_10_business_opportunities.csv", index=False)
    summaries["category"].to_csv(OUTPUTS / "category_analysis.csv", index=False)
    summaries["city"].to_csv(OUTPUTS / "city_analysis.csv", index=False)
    summaries["locality"].to_csv(OUTPUTS / "location_analysis.csv", index=False)


def make_charts(data: pd.DataFrame, summaries: dict[str, pd.DataFrame]) -> None:
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "axes.edgecolor": "#d6dbe6",
            "axes.labelcolor": "#1f2937",
            "xtick.color": "#374151",
            "ytick.color": "#374151",
            "font.size": 10,
        }
    )
    colors = ["#0f9f84", "#2563eb", "#f59e0b", "#ef4444", "#6b7280"]

    status_order = [
        s
        for s in [
            "No Website",
            "Needs Website Verification",
            "Has Website",
            "Likely Verified Website",
        ]
        if s in set(data["Website_Status"])
    ]
    presence = data["Website_Status"].value_counts().reindex(status_order, fill_value=0)
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.pie(
        presence.values,
        labels=presence.index,
        autopct="%1.1f%%",
        startangle=90,
        colors=[colors[2], colors[0], colors[1], colors[3]],
        wedgeprops={"width": 0.42, "edgecolor": "white"},
    )
    ax.set_title("Website Verification Split", fontweight="bold")
    fig.tight_layout()
    fig.savefig(CHARTS / "website_presence.png", dpi=180)
    plt.close(fig)

    cat = summaries["category"].head(12).sort_values("No_Website_Pct")
    fig, ax = plt.subplots(figsize=(8, 6))
    ax.barh(cat["Category"], cat["No_Website_Pct"], color=colors[0])
    ax.set_xlabel("Businesses without a verified website (%)")
    ax.set_title("Categories With Highest Digital Gap", fontweight="bold")
    ax.grid(axis="x", alpha=0.18)
    fig.tight_layout()
    fig.savefig(CHARTS / "category_gap.png", dpi=180)
    plt.close(fig)

    city = summaries["city"].head(12).sort_values("High_Opportunity")
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.barh(city["City"], city["High_Opportunity"], color=colors[1])
    ax.set_xlabel("High opportunity businesses")
    ax.set_title("High Opportunity Zones by City", fontweight="bold")
    ax.grid(axis="x", alpha=0.18)
    fig.tight_layout()
    fig.savefig(CHARTS / "city_opportunities.png", dpi=180)
    plt.close(fig)

    top = summaries["top"].sort_values("Opportunity_Score")
    fig, ax = plt.subplots(figsize=(9, 6))
    ax.barh(top["Business_Name"], top["Opportunity_Score"], color=colors[2])
    ax.set_xlabel("Opportunity score")
    ax.set_title("Top 10 Digital Growth Opportunities", fontweight="bold")
    ax.set_xlim(0, 100)
    ax.grid(axis="x", alpha=0.18)
    fig.tight_layout()
    fig.savefig(CHARTS / "top_10_opportunities.png", dpi=180)
    plt.close(fig)

    heat = pd.pivot_table(
        data,
        values="Has_Website",
        index="City",
        columns="Category",
        aggfunc=lambda s: int((~s).sum()),
        fill_value=0,
    )
    heat = heat.loc[heat.sum(axis=1).sort_values(ascending=False).head(10).index]
    heat = heat[heat.sum(axis=0).sort_values(ascending=False).head(10).index]
    fig, ax = plt.subplots(figsize=(9, 6))
    image = ax.imshow(heat.values, cmap="YlGnBu")
    ax.set_xticks(range(len(heat.columns)))
    ax.set_xticklabels(heat.columns, rotation=45, ha="right")
    ax.set_yticks(range(len(heat.index)))
    ax.set_yticklabels(heat.index)
    ax.set_title("City x Category: No-Website Count", fontweight="bold")
    fig.colorbar(image, ax=ax, fraction=0.035, pad=0.02)
    fig.tight_layout()
    fig.savefig(CHARTS / "city_category_heatmap.png", dpi=180)
    plt.close(fig)


def col_name(index: int) -> str:
    name = ""
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def write_simple_xlsx(path: Path, sheets: dict[str, list[list[object]]]) -> None:
    strings: dict[str, int] = {}
    string_list: list[str] = []

    def shared(value: object) -> int:
        text = "" if value is None else str(value)
        if text not in strings:
            strings[text] = len(string_list)
            string_list.append(text)
        return strings[text]

    sheet_xmls: dict[str, str] = {}
    for sheet_index, (sheet_name, rows) in enumerate(sheets.items(), start=1):
        xml_rows = []
        for r_idx, row in enumerate(rows, start=1):
            cells = []
            for c_idx, value in enumerate(row, start=1):
                ref = f"{col_name(c_idx)}{r_idx}"
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
                    cells.append(f'<c r="{ref}"><v>{value}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" t="s"><v>{shared(value)}</v></c>')
            xml_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
        sheet_xmls[sheet_name] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<worksheet xmlns="{NS_MAIN}" xmlns:r="{NS_REL}"><sheetData>{"".join(xml_rows)}</sheetData></worksheet>'
        )

    shared_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<sst xmlns="{NS_MAIN}" count="{len(string_list)}" uniqueCount="{len(string_list)}">'
        + "".join(f"<si><t>{html.escape(text)}</t></si>" for text in string_list)
        + "</sst>"
    )
    sheet_entries = "".join(
        f'<sheet name="{html.escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, name in enumerate(sheets.keys(), start=1)
    )
    rel_entries = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    rel_entries += (
        f'<Relationship Id="rId{len(sheets)+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
        f'<Relationship Id="rId{len(sheets)+2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_REL}"><sheets>{sheet_entries}</sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + rel_entries
        + "</Relationships>"
    )
    content = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + "</Types>"
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{NS_MAIN}"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs></styleSheet>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/sharedStrings.xml", shared_xml)
        zf.writestr("xl/styles.xml", styles)
        for i, xml in enumerate(sheet_xmls.values(), start=1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", xml)


def rows_from_df(df: pd.DataFrame, limit: int | None = None) -> list[list[object]]:
    frame = df.head(limit) if limit else df
    rows: list[list[object]] = [list(frame.columns)]
    frame = frame.astype(object).where(pd.notna(frame), "")
    rows.extend(frame.values.tolist())
    return rows


def create_excel_report(data: pd.DataFrame, summaries: dict[str, pd.DataFrame], metrics: dict[str, object]) -> None:
    recommendations = [
        ["Priority", "Recommendation"],
        ["1", "Contact high-rated businesses without verified websites first; they already show demand and trust."],
        ["2", "Offer simple website packages with Google Business Profile optimization and WhatsApp/phone CTAs."],
        ["3", "Target the top city and locality clusters to reduce travel/sales effort."],
        ["4", "Create category-specific pitches using the digital gap percentages in this workbook."],
        ["5", "Track conversion by city, category, rating, and opportunity score."],
    ]
    summary_rows = [["Metric", "Value"]] + [[k, v] for k, v in metrics.items()]
    sheets = {
        "Summary": summary_rows,
        "Cleaned_Data": rows_from_df(data),
        "Top_10_Opportunities": rows_from_df(summaries["top"]),
        "Category_Analysis": rows_from_df(summaries["category"]),
        "City_Analysis": rows_from_df(summaries["city"]),
        "Location_Analysis": rows_from_df(summaries["locality"]),
        "Recommendations": recommendations,
    }
    write_simple_xlsx(OUTPUTS / "Jharkhand_Business_Analysis_Report.xlsx", sheets)


def render_table(df: pd.DataFrame, columns: list[str], limit: int = 10) -> str:
    header = "".join(f"<th>{html.escape(col.replace('_', ' '))}</th>" for col in columns)
    body = []
    for _, row in df.head(limit).iterrows():
        body.append("<tr>" + "".join(f"<td>{html.escape(str(row[col]))}</td>" for col in columns) + "</tr>")
    return f"<table><thead><tr>{header}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def create_dashboard(data: pd.DataFrame, summaries: dict[str, pd.DataFrame], metrics: dict[str, object]) -> None:
    top_city = summaries["city"].iloc[0]["City"]
    top_category = summaries["category"].iloc[0]["Category"]
    hidden_dashboard_metrics = {"Strict Missing Website Rows", "Generated On"}
    explorer_columns = [
        "Business_Name",
        "Category",
        "City",
        "Locality",
        "Address",
        "Latitude",
        "Longitude",
        "Phone",
        "Website",
        "Rating",
        "Opening_Hours",
        "Parking",
        "Delivery",
        "Status",
        "Opportunity_Score",
        "Opportunity_Level",
        "Website_Status",
    ]
    explorer_data = (
        data.loc[:, explorer_columns]
        .sort_values(["Category", "Opportunity_Score", "Rating"], ascending=[True, False, False])
        .copy()
    )
    explorer_data["Latitude"] = pd.to_numeric(explorer_data["Latitude"], errors="coerce").round(6)
    explorer_data["Longitude"] = pd.to_numeric(explorer_data["Longitude"], errors="coerce").round(6)
    explorer_records = explorer_data.astype(object).where(pd.notna(explorer_data), "").to_dict(orient="records")
    category_counts = explorer_data.groupby("Category").size().sort_values(ascending=False)
    category_buttons = "".join(
        f'<button class="category-chip" type="button" data-category="{html.escape(str(category))}">{html.escape(str(category))} <span>{count}</span></button>'
        for category, count in category_counts.items()
    )
    cards = "".join(
        f'<button class="metric" type="button" aria-label="{html.escape(k)}: {html.escape(str(v))}"><span>{html.escape(k)}</span><strong>{html.escape(str(v))}</strong></button>'
        for k, v in metrics.items()
        if k not in hidden_dashboard_metrics
    )
    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Jharkhand Google Maps Business Analysis</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@400;600;700&display=swap" rel="stylesheet">
  <style>
    :root {{ --ink:#172033; --muted:#657084; --line:#dfe5ef; --green:#0f9f84; --blue:#2563eb; --amber:#f59e0b; --bg:#f7f9fc; }}
    * {{ box-sizing:border-box; }}
    body {{
      margin:0;
      font-family:Inter, Arial, sans-serif;
      color:var(--ink);
      background:#071B3A;
      overflow-x:hidden;
    }}
    body::before {{
      content:"";
      position:fixed;
      inset:0;
      background:linear-gradient(135deg, #071B3A, #123C78, #183B56, #3E2C5A);
      background-size:400% 400%;
      animation:gradient 18s ease infinite;
      opacity:.48;
      pointer-events:none;
      z-index:-1;
    }}
    @keyframes gradient {{
      0% {{ background-position:0% 50%; }}
      50% {{ background-position:100% 50%; }}
      100% {{ background-position:0% 50%; }}
    }}
    @keyframes shake {{
      0%, 100% {{ transform:translateX(0) rotate(0deg); }}
      20% {{ transform:translateX(-3px) rotate(-.6deg); }}
      40% {{ transform:translateX(3px) rotate(.6deg); }}
      60% {{ transform:translateX(-2px) rotate(-.4deg); }}
      80% {{ transform:translateX(2px) rotate(.4deg); }}
    }}
    .map-bg {{
      position:fixed;
      inset:0;
      z-index:-2;
      overflow:hidden;
      background:#071B3A;
    }}
    .map-bg iframe {{
      width:100%;
      height:100%;
      border:0;
      filter:saturate(1.15) contrast(1.12) brightness(1.05);
      opacity:.86;
      transform:scale(1.03);
      transform-origin:center;
    }}
    header, main {{ position:relative; z-index:1; }}
    header {{ background:#10213f; color:white; padding:28px 42px; }}
    h1 {{ margin:0 0 6px; letter-spacing:0; }}
    .hero-title {{
      font-family:'Cinzel', Georgia, serif;
      font-size:clamp(34px, 5vw, 64px);
      font-weight:700;
      letter-spacing:1px;
      line-height:1.05;
      max-width:1100px;
    }}
    h2 {{ margin:0 0 16px; font-size:20px; }}
    p {{ margin:0; color:#d8e2f2; max-width:820px; line-height:1.5; }}
    main {{ padding:26px 42px 40px; }}
    .metrics {{ display:grid; grid-template-columns:repeat(4, minmax(150px, 1fr)); gap:14px; margin-bottom:24px; }}
    .metric, section {{ background:rgba(255,255,255,.96); border:1px solid var(--line); border-radius:8px; }}
    .metric {{
      appearance:none;
      text-align:left;
      color:var(--ink);
      padding:16px;
      min-height:90px;
      cursor:pointer;
      transition:box-shadow .2s ease, border-color .2s ease, background-color .2s ease;
    }}
    .metric:hover {{
      animation:shake .42s ease-in-out;
      border-color:rgba(15,159,132,.45);
      box-shadow:0 14px 34px rgba(0,0,0,.20);
      background:rgba(255,255,255,.99);
    }}
    .metric:focus-visible {{
      outline:3px solid rgba(15,159,132,.45);
      outline-offset:3px;
    }}
    .metric span {{ display:block; color:var(--muted); font-size:13px; }}
    .metric strong {{ display:block; margin-top:10px; font-size:26px; }}
    .grid {{ display:grid; grid-template-columns:repeat(2, minmax(280px, 1fr)); gap:18px; margin-bottom:18px; }}
    details.chart-toggle {{ margin-bottom:18px; }}
    details.chart-toggle summary {{
      width:max-content;
      max-width:100%;
      list-style:none;
      cursor:pointer;
      user-select:none;
      background:#0f9f84;
      color:white;
      border:1px solid rgba(255,255,255,.32);
      border-radius:8px;
      padding:12px 16px;
      font-weight:700;
      box-shadow:0 8px 24px rgba(0,0,0,.18);
    }}
    details.chart-toggle summary::-webkit-details-marker {{ display:none; }}
    details.chart-toggle summary::before {{ content:"Show charts"; }}
    details.chart-toggle[open] summary::before {{ content:"Hide charts"; }}
    details.chart-toggle .grid {{ margin-top:14px; }}
    details.chart-toggle .single-panel {{ margin-top:14px; }}
    section {{ padding:18px; overflow:hidden; }}
    img {{ width:100%; height:auto; display:block; }}
    .heatmap-section {{ margin:0 auto 18px; }}
    .heatmap-section img {{ max-width:980px; margin:0 auto; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th, td {{ padding:10px 8px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }}
    th {{ color:var(--muted); font-weight:700; }}
    .insights {{ display:grid; grid-template-columns:repeat(3, 1fr); gap:12px; }}
    .insights div {{ border-left:4px solid var(--green); background:#eefaf6; padding:12px; border-radius:6px; }}
    .explorer {{
      display:grid;
      grid-template-columns:minmax(260px, 340px) minmax(320px, 1fr);
      gap:18px;
      margin-bottom:18px;
      align-items:start;
    }}
    .explorer-panel, .explorer-details {{
      background:rgba(255,255,255,.96);
      border:1px solid var(--line);
      border-radius:18px;
      box-shadow:0 18px 40px rgba(7,27,58,.18);
      backdrop-filter:blur(10px);
    }}
    .explorer-panel {{
      padding:18px;
      position:sticky;
      top:18px;
    }}
    .explorer-details {{ padding:22px; }}
    .explorer-copy {{
      color:var(--muted);
      margin-bottom:16px;
      max-width:none;
    }}
    .category-chip-group {{
      display:flex;
      flex-wrap:wrap;
      gap:10px;
      margin-bottom:16px;
    }}
    .category-chip {{
      appearance:none;
      border:1px solid rgba(15,159,132,.22);
      background:#f4fbf8;
      color:#0f513f;
      border-radius:999px;
      padding:9px 14px;
      font-weight:700;
      cursor:pointer;
      transition:all .2s ease;
    }}
    .category-chip span {{
      color:var(--muted);
      font-size:12px;
      margin-left:6px;
    }}
    .category-chip.is-active {{
      background:#0f9f84;
      color:#fff;
      border-color:#0f9f84;
      box-shadow:0 10px 20px rgba(15,159,132,.22);
    }}
    .category-chip.is-active span {{ color:rgba(255,255,255,.8); }}
    .shop-list {{
      display:grid;
      gap:10px;
      max-height:560px;
      overflow:auto;
      padding-right:4px;
    }}
    .shop-card {{
      appearance:none;
      width:100%;
      text-align:left;
      border:1px solid rgba(23,32,51,.08);
      border-radius:14px;
      background:#fff;
      padding:14px;
      cursor:pointer;
      transition:transform .18s ease, box-shadow .18s ease, border-color .18s ease;
    }}
    .shop-card:hover, .shop-card.is-active {{
      transform:translateY(-1px);
      border-color:rgba(37,99,235,.28);
      box-shadow:0 12px 24px rgba(23,32,51,.12);
    }}
    .shop-name {{ font-weight:800; margin-bottom:6px; }}
    .shop-meta, .detail-meta {{
      color:var(--muted);
      font-size:13px;
      line-height:1.45;
    }}
    .detail-title {{
      display:flex;
      justify-content:space-between;
      gap:12px;
      align-items:flex-start;
      margin-bottom:10px;
    }}
    .detail-title h3 {{ margin:0; font-size:28px; }}
    .score-pill {{
      background:#ecfdf5;
      color:#047857;
      border:1px solid rgba(4,120,87,.18);
      border-radius:999px;
      padding:8px 12px;
      font-weight:800;
      white-space:nowrap;
    }}
    .detail-grid {{
      display:grid;
      grid-template-columns:repeat(2, minmax(180px, 1fr));
      gap:12px;
      margin:18px 0;
    }}
    .detail-item {{
      border:1px solid rgba(23,32,51,.08);
      border-radius:14px;
      padding:12px 14px;
      background:#f8fbff;
    }}
    .detail-item strong {{
      display:block;
      font-size:12px;
      letter-spacing:.04em;
      text-transform:uppercase;
      color:var(--muted);
      margin-bottom:5px;
    }}
    .detail-actions {{
      display:flex;
      flex-wrap:wrap;
      gap:10px;
      margin-top:18px;
    }}
    .detail-link {{
      display:inline-flex;
      align-items:center;
      justify-content:center;
      padding:10px 14px;
      border-radius:12px;
      text-decoration:none;
      font-weight:700;
      border:1px solid rgba(23,32,51,.12);
      color:var(--ink);
      background:#fff;
    }}
    .detail-link.primary {{
      background:#10213f;
      border-color:#10213f;
      color:#fff;
    }}
    .empty-state {{
      padding:18px;
      border-radius:14px;
      border:1px dashed rgba(23,32,51,.18);
      color:var(--muted);
      background:#fbfcff;
    }}
    @media (max-width:900px) {{
      main, header {{ padding-left:18px; padding-right:18px; }}
      .metrics, .grid, .insights, .explorer, .detail-grid {{ grid-template-columns:1fr; }}
      .explorer-panel {{ position:static; }}
      .detail-title {{ flex-direction:column; }}
    }}
  </style>
</head>
<body>
  <div class="map-bg" aria-hidden="true">
    <iframe src="https://www.openstreetmap.org/export/embed.html?bbox=86.16920%2C22.79795%2C86.20920%2C22.81795&amp;layer=mapnik&amp;marker=22.80795%2C86.18920" loading="lazy" tabindex="-1"></iframe>
  </div>
  <header>
    <h1 class="hero-title">Jharkhand Google Maps Business Analysis</h1>
    <p>Find, analyze, and recommend digital growth opportunities for local businesses without verified websites.</p>
  </header>
  <main>
    <div class="metrics">{cards}</div>
    <section style="margin-bottom:18px">
      <h2>Key Insights</h2>
      <div class="insights">
        <div><strong>{html.escape(str(top_city))}</strong><br>Highest high-opportunity city cluster.</div>
        <div><strong>{html.escape(str(top_category))}</strong><br>Largest category-level website gap.</div>
        <div><strong>{metrics["High Opportunity Businesses"]}</strong><br>Businesses are ready for priority outreach.</div>
      </div>
    </section>
    <section class="explorer" aria-labelledby="map-explorer-title">
      <div class="explorer-panel">
        <h2 id="map-explorer-title">Map Business Explorer</h2>
        <p class="explorer-copy">Choose a category like Cafe, Salon, or Clinic to load matching shops from the dataset. Selecting a shop updates the detail card and recenters the background map.</p>
        <div class="category-chip-group" id="category-chip-group">{category_buttons}</div>
        <div class="shop-list" id="shop-list" aria-live="polite"></div>
      </div>
      <div class="explorer-details" id="shop-details" aria-live="polite"></div>
    </section>
    <details class="chart-toggle">
      <summary aria-label="Toggle charts"></summary>
      <div class="grid">
        <section><h2>Website Presence</h2><img src="charts/website_presence.png" alt="Website presence chart"></section>
        <section><h2>Category Gap</h2><img src="charts/category_gap.png" alt="Category digital gap chart"></section>
        <section><h2>City Opportunities</h2><img src="charts/city_opportunities.png" alt="City opportunity chart"></section>
        <section><h2>Top Opportunity Scores</h2><img src="charts/top_10_opportunities.png" alt="Top 10 opportunity chart"></section>
      </div>
    </details>
    <details class="chart-toggle">
      <summary aria-label="Toggle city category gap"></summary>
      <section class="heatmap-section single-panel"><h2>City x Category Gap</h2><img src="charts/city_category_heatmap.png" alt="City category heatmap"></section>
    </details>
    <section>
      <h2>Top 10 Business Opportunities</h2>
      {render_table(summaries["top"], ["Business_Name", "Category", "City", "Locality", "Rating", "Opportunity_Score"], 10)}
    </section>
  </main>
  <script>
    const explorerData = {json.dumps(explorer_records, ensure_ascii=True)};
    const defaultCategory = {json.dumps(str(top_category), ensure_ascii=True)};
    const mapFrame = document.querySelector('.map-bg iframe');
    const chipGroup = document.getElementById('category-chip-group');
    const shopList = document.getElementById('shop-list');
    const detailPanel = document.getElementById('shop-details');
    let activeCategory = defaultCategory;
    let activeBusinessName = '';

    function escapeHtml(value) {{
      return String(value ?? '').replace(/[&<>\"']/g, (char) => ({{ '&':'&amp;', '<':'&lt;', '>':'&gt;', '\"':'&quot;', \"'\":'&#39;' }})[char]);
    }}

    function mapUrl(latitude, longitude) {{
      const lat = Number(latitude);
      const lon = Number(longitude);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return mapFrame?.src || '';
      const delta = 0.045;
      const bbox = [lon - delta, lat - delta, lon + delta, lat + delta].map((value) => value.toFixed(5)).join('%2C');
      return `https://www.openstreetmap.org/export/embed.html?bbox=${{bbox}}&layer=mapnik&marker=${{lat.toFixed(5)}}%2C${{lon.toFixed(5)}}`;
    }}

    function renderShopDetails(shop) {{
      if (!shop) {{
        detailPanel.innerHTML = '<div class="empty-state">Pick a business to see its address, contact info, rating, and category details here.</div>';
        return;
      }}
      detailPanel.innerHTML = `
        <div class="detail-title">
          <div>
            <h3>${{escapeHtml(shop.Business_Name)}}</h3>
            <div class="detail-meta">${{escapeHtml(shop.Category)}} · ${{escapeHtml(shop.City)}} · ${{escapeHtml(shop.Locality)}}</div>
          </div>
          <div class="score-pill">Score ${{escapeHtml(shop.Opportunity_Score)}}</div>
        </div>
        <p class="detail-meta">${{escapeHtml(shop.Address)}}</p>
        <div class="detail-grid">
          <div class="detail-item"><strong>Rating</strong>${{escapeHtml(shop.Rating || 'N/A')}}</div>
          <div class="detail-item"><strong>Status</strong>${{escapeHtml(shop.Status || 'N/A')}}</div>
          <div class="detail-item"><strong>Hours</strong>${{escapeHtml(shop.Opening_Hours || 'N/A')}}</div>
          <div class="detail-item"><strong>Parking</strong>${{escapeHtml(shop.Parking || 'N/A')}}</div>
          <div class="detail-item"><strong>Delivery</strong>${{escapeHtml(shop.Delivery || 'N/A')}}</div>
          <div class="detail-item"><strong>Phone</strong>${{escapeHtml(shop.Phone || 'N/A')}}</div>
          <div class="detail-item"><strong>Priority</strong>${{escapeHtml(shop.Opportunity_Level || 'N/A')}}</div>
        </div>
        <div class="detail-actions">
          <a class="detail-link primary" href="https://www.google.com/maps/search/?api=1&query=${{encodeURIComponent(shop.Latitude + ',' + shop.Longitude)}}" target="_blank" rel="noreferrer">Open in maps</a>
        </div>
      `;
      if (mapFrame) mapFrame.src = mapUrl(shop.Latitude, shop.Longitude);
    }}

    function filteredShops() {{
      return explorerData.filter((shop) => shop.Category === activeCategory).slice(0, 18);
    }}

    function renderShopList() {{
      const shops = filteredShops();
      if (!shops.length) {{
        shopList.innerHTML = '<div class="empty-state">No businesses found for this category.</div>';
        renderShopDetails(null);
        return;
      }}
      if (!shops.some((shop) => shop.Business_Name === activeBusinessName)) {{
        activeBusinessName = shops[0].Business_Name;
      }}
      shopList.innerHTML = shops.map((shop) => `
        <button class="shop-card ${{shop.Business_Name === activeBusinessName ? 'is-active' : ''}}" type="button" data-business="${{escapeHtml(shop.Business_Name)}}">
          <div class="shop-name">${{escapeHtml(shop.Business_Name)}}</div>
          <div class="shop-meta">${{escapeHtml(shop.City)}} · ${{escapeHtml(shop.Locality)}} · Rating ${{escapeHtml(shop.Rating)}}</div>
          <div class="shop-meta">${{escapeHtml(shop.Status)}} · ${{escapeHtml(shop.Website_Status)}}</div>
        </button>
      `).join('');
      renderShopDetails(shops.find((shop) => shop.Business_Name === activeBusinessName) || shops[0]);
    }}

    chipGroup.addEventListener('click', (event) => {{
      const chip = event.target.closest('.category-chip');
      if (!chip) return;
      activeCategory = chip.dataset.category || defaultCategory;
      activeBusinessName = '';
      document.querySelectorAll('.category-chip').forEach((node) => node.classList.toggle('is-active', node === chip));
      renderShopList();
    }});

    shopList.addEventListener('click', (event) => {{
      const card = event.target.closest('.shop-card');
      if (!card) return;
      activeBusinessName = card.dataset.business || '';
      renderShopList();
    }});

    const initialChip = Array.from(document.querySelectorAll('.category-chip')).find((chip) => chip.dataset.category === defaultCategory)
      || document.querySelector('.category-chip');
    if (initialChip) {{
      initialChip.classList.add('is-active');
      activeCategory = initialChip.dataset.category || defaultCategory;
    }}
    renderShopList();
  </script>
</body>
</html>"""
    (OUTPUTS / "dashboard.html").write_text(html_doc, encoding="utf-8")


def ppt_escape(text: object) -> str:
    return html.escape(str(text))


def shape_text(text: str, x: int, y: int, w: int, h: int, size: int = 2200, bold: bool = False) -> str:
    bold_tag = "<a:b/>" if bold else ""
    return f"""
    <p:sp>
      <p:nvSpPr><p:cNvPr id="{abs(hash((text, x, y))) % 100000 + 10}" name="Text"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
      <p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></p:spPr>
      <p:txBody><a:bodyPr wrap="square"/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="{size}">{bold_tag}<a:solidFill><a:srgbClr val="172033"/></a:solidFill></a:rPr><a:t>{ppt_escape(text)}</a:t></a:r></a:p></p:txBody>
    </p:sp>"""


def image_shape(rel_id: str, x: int, y: int, w: int, h: int, name: str) -> str:
    return f"""
    <p:pic>
      <p:nvPicPr><p:cNvPr id="{abs(hash((rel_id, x, y))) % 100000 + 100}" name="{ppt_escape(name)}"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>
      <p:blipFill><a:blip r:embed="{rel_id}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
      <p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
    </p:pic>"""


def slide_xml(shapes: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="{NS_REL}" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg><p:spTree>
    <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
    {shapes}
  </p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>"""


def create_pptx(summaries: dict[str, pd.DataFrame], metrics: dict[str, object]) -> None:
    images = [
        "website_presence.png",
        "category_gap.png",
        "city_opportunities.png",
        "top_10_opportunities.png",
        "city_category_heatmap.png",
    ]
    top_rows = summaries["top"][["Business_Name", "Category", "City", "Rating", "Opportunity_Score"]].head(5)
    top_text = "\n".join(
        f"{i+1}. {r.Business_Name} | {r.Category} | {r.City} | Score {r.Opportunity_Score}"
        for i, r in enumerate(top_rows.itertuples())
    )
    rec_text = (
        "1. Prioritize high-rated businesses without verified websites.\n"
        "2. Pitch a starter website + Google Business Profile refresh.\n"
        "3. Focus outreach by city/locality clusters.\n"
        "4. Use category gap as the sales conversation opener.\n"
        "5. Track outcomes and revisit the opportunity score monthly."
    )
    slides = [
        (shape_text("Google Maps Business Analysis: Jharkhand", 650000, 650000, 7600000, 700000, 3000, True)
         + shape_text("Find. Analyze. Recommend.", 660000, 1400000, 6000000, 400000, 1800)
         + shape_text("\n".join(f"{k}: {v}" for k, v in metrics.items()), 850000, 2200000, 4200000, 2600000, 1900)
         + image_shape("rId2", 5300000, 1850000, 3600000, 2700000, "Website Presence")),
        (shape_text("Website Presence", 550000, 350000, 6200000, 500000, 2600, True)
         + image_shape("rId2", 800000, 1050000, 7200000, 4300000, "Website Presence")),
        (shape_text("Category-Wise Digital Gap", 550000, 350000, 6200000, 500000, 2600, True)
         + image_shape("rId2", 800000, 1000000, 7600000, 4650000, "Category Gap")),
        (shape_text("Location-Wise Opportunity Zones", 550000, 350000, 6200000, 500000, 2600, True)
         + image_shape("rId2", 650000, 1000000, 3900000, 3900000, "City Opportunities")
         + image_shape("rId3", 4650000, 1000000, 4000000, 3900000, "Heatmap")),
        (shape_text("Top Business Opportunities", 550000, 350000, 6200000, 500000, 2600, True)
         + image_shape("rId2", 650000, 1050000, 4300000, 3900000, "Top 10")
         + shape_text(top_text, 5250000, 1200000, 3600000, 3600000, 1350)),
        (shape_text("Final Recommendations", 550000, 350000, 6200000, 500000, 2600, True)
         + shape_text(rec_text, 900000, 1300000, 7600000, 3600000, 1900)),
    ]
    slide_images = {
        1: ["website_presence.png"],
        2: ["website_presence.png"],
        3: ["category_gap.png"],
        4: ["city_opportunities.png", "city_category_heatmap.png"],
        5: ["top_10_opportunities.png"],
        6: [],
    }

    content_types = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Default Extension="png" ContentType="image/png"/>',
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
    ]
    for idx in range(1, len(slides) + 1):
        content_types.append(
            f'<Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )

    with zipfile.ZipFile(OUTPUTS / "Jharkhand_Business_Analysis_Presentation.pptx", "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            + "".join(content_types)
            + "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/></Relationships>',
        )
        slide_refs = "".join(f'<p:sldId id="{255+i}" r:id="rId{i}"/>' for i in range(1, len(slides) + 1))
        zf.writestr(
            "ppt/presentation.xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="{NS_REL}" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:sldSz cx="9144000" cy="5143500" type="screen4x3"/><p:sldIdLst>{slide_refs}</p:sldIdLst></p:presentation>',
        )
        rels = "".join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>'
            for i in range(1, len(slides) + 1)
        )
        zf.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + rels
            + "</Relationships>",
        )
        copied_media: set[str] = set()
        for idx, xml in enumerate(slides, start=1):
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml(xml))
            image_rels = []
            for rel_idx, image in enumerate(slide_images[idx], start=2):
                image_rels.append(
                    f'<Relationship Id="rId{rel_idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{image}"/>'
                )
                if image not in copied_media:
                    zf.write(CHARTS / image, f"ppt/media/{image}")
                    copied_media.add(image)
            zf.writestr(
                f"ppt/slides/_rels/slide{idx}.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + "".join(image_rels)
                + "</Relationships>",
            )


def create_markdown_report(data: pd.DataFrame, summaries: dict[str, pd.DataFrame], metrics: dict[str, object]) -> None:
    top = summaries["top"].head(10)
    lines = [
        "# Jharkhand Google Maps Business Analysis",
        "",
        "## Executive Summary",
        "",
        *[f"- **{k}:** {v}" for k, v in metrics.items()],
        "",
        "## Key Analysis Points",
        "",
        "- Total businesses were compared against businesses without verified websites.",
        "- Category-wise and city-wise digital gaps were calculated.",
        "- Opportunity score prioritizes businesses without verified websites, with strong ratings and active/open status.",
        "- High opportunity zones were identified using city, locality, and category clusters.",
        "",
        "## Top 10 Digital Growth Opportunities",
        "",
        "| Rank | Business | Category | City | Locality | Rating | Score |",
        "|---:|---|---|---|---|---:|---:|",
    ]
    for idx, row in enumerate(top.itertuples(), start=1):
        lines.append(
            f"| {idx} | {row.Business_Name} | {row.Category} | {row.City} | {row.Locality} | {row.Rating:.1f} | {row.Opportunity_Score:.1f} |"
        )
    lines.extend(
        [
            "",
            "## Final Recommendations",
            "",
            "1. Start outreach with the top 10 high-rated businesses without verified websites.",
            "2. Use a compact offer: basic website, Google Business Profile refresh, phone/WhatsApp CTA, and location map.",
            "3. Batch outreach by high-opportunity city and locality clusters to save time.",
            "4. Create category-specific templates for restaurants, clinics, stores, and service businesses.",
            "5. Re-run the analysis after new data collection to track improvement in digital presence.",
        ]
    )
    (OUT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    OUTPUTS.mkdir(exist_ok=True)
    CHARTS.mkdir(parents=True, exist_ok=True)
    if SOURCE_XLSX.exists():
        shutil.copy2(SOURCE_XLSX, OUTPUTS / "source_dataset.xlsx")

    data = add_opportunity_score(load_dataset())
    summaries = summarize(data)
    strict_missing = int((~data["Strict_Has_Website"]).sum())
    no_website = int((~data["Has_Website"]).sum())
    high_opp = int((data["Opportunity_Level"] == "High").sum())
    metrics = {
        "Total Businesses": len(data),
        "Strict Missing Website Rows": strict_missing,
        "Needs Website Verification": no_website,
        "Needs Verification %": f"{no_website / len(data) * 100:.1f}%",
        "High Opportunity Businesses": high_opp,
        "Top Category Gap": summaries["category"].iloc[0]["Category"],
        "Top City Opportunity": summaries["city"].iloc[0]["City"],
        "Average Rating": f"{data['Rating'].mean():.2f}",
        "Generated On": datetime.now().strftime("%Y-%m-%d"),
    }
    save_csvs(data, summaries)
    make_charts(data, summaries)
    create_excel_report(data, summaries, metrics)
    create_dashboard(data, summaries, metrics)
    create_pptx(summaries, metrics)
    create_markdown_report(data, summaries, metrics)
    print("Created analysis package in", OUTPUTS)
    for item in sorted(OUTPUTS.rglob("*")):
        if item.is_file():
            print(item.relative_to(OUT))


if __name__ == "__main__":
    main()
