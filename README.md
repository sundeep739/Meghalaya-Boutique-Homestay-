# Meghalaya Boutique Homestay Model V3

A Streamlit-based investment decision support tool for Meghalaya homestay projects. The app compares Buy, Lease, and JV structures and shows cash flow, IRR, NPV, payback, break-even occupancy, and other project metrics.

## Contents

- `app.py` - main Streamlit application
- `requirements.txt` - Python dependencies

## Requirements

- Python 3.10+ recommended
- `pip` installed

## Installation

1. Open a terminal in the project folder.
2. Create a virtual environment (recommended):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

3. Install dependencies:

```powershell
pip install -r requirements.txt
```

## Run the app

From the project folder, run:

```powershell
streamlit run app.py
```

Then open the local URL shown in the terminal, typically `http://localhost:8501`.

## How to use it

1. Choose your interface:
   - `Simple Mode` for guided, high-level assumptions
   - `Expert Mode` for full underwriting controls
2. Select the location: `Shillong`, `Tura`, `Jowai`, or `Custom`.
3. Enter project assumptions in the sidebar and main pane.
4. Pick the incentive scenario: `None`, `Conservative`, `Base`, or `Optimistic`.
5. Read the top-level decision panel:
   - `Decision` shows `GO`, `MAYBE`, or `NO-GO`
   - `Cash ROI`, `IRR`, `NPV`, `Payback`, `Break-even Occ.`
6. Explore the tabs:
   - `Decision Dashboard` for structure comparison charts
   - `Structure Comparison` for a deep view of Buy / Lease / JV
   - `Monthly Detail` for full monthly and annual schedules
   - `Downloads` to export CSV, Excel, or scenario JSON

## What it models

- Revenue from rooms, food & beverage, tours, and other sources
- Operating costs including payroll, utilities, OTA fees, housekeeping, and replacement reserves
- Capital structure: project debt and equity, land debt, and financing costs
- Incentives such as tourism EMI support, bonuses, capex subsidies, interest subvention, and GST reimbursement
- Performance metrics including NPV, IRR, cash ROI, DSCR, and break-even occupancy

## Notes

- This tool is decision support only, not legal, tax, or underwriting advice.
- Use `Custom` location to override default assumptions for your own project.
- The `Download` tab lets you export scenario outputs and review them in Excel or CSV.

## Troubleshooting

- If Streamlit is not installed, run `pip install streamlit`.
- If the app fails to start, check that you activated the virtual environment and installed the dependencies.
- Use `pip install -r requirements.txt` again if a required package is missing.
