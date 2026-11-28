$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess -or $env:OS -ne 'Windows_NT') { throw 'Use 64-bit Windows Python' }
Set-Location (Split-Path $PSScriptRoot -Parent)
python tools/fetch-native.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
python -m PyInstaller --noconfirm --clean --windowed --onedir --name Open25SDRCalibrate --paths src --icon assets/radio.ico --add-data 'assets;assets' --add-data 'native;native' Open25SDRCalibrate.pyw
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Copy-Item README.md dist/Open25SDRCalibrate/README.md
New-Item -ItemType Directory -Force dist/Open25SDRCalibrate/docs/images | Out-Null
Copy-Item docs/images/open25-calibrate.png dist/Open25SDRCalibrate/docs/images/open25-calibrate.png
Copy-Item examples/calibration.conf dist/Open25SDRCalibrate/example-calibration.conf
python tools/package-windows.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
