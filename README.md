# 615 Analytics FP&A Toolkit (web)

Upload a raw general ledger (plus budget, opening trial balance and HR file if you have them), confirm the
column and account guesses, and get a monthly P&L tied to the GL, balance sheet, flux analysis, control
checks and department Opex packs, with Excel downloads in live formulas. Files are used for the visit
only and never saved.

Streamlit: main file `Home.py`. This copy always runs upload-only (settings.yaml: demo_mode: true).
Built from the full toolkit with `python make_web_package.py`; change the full toolkit, not this copy.
