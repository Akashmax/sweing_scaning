@echo off
rem ---- Apni settings yahan badlein (run_scan.bat aur scheduled_scan.bat dono yahi use karte hain) ----

rem Trading capital (Rs) aur har trade me kitna % risk
set "CAPITAL=500000"
set "RISK=1"

rem Extra options, jaise:  --universe nifty500   --top 5   --all-regimes   --min-adtv 5
set "EXTRA="

rem 1 = scheduled run ke baad report GitHub par push karo (SETUP.md ka "Raasta B" dekhein), 0 = nahi
set "PUBLISH=0"
