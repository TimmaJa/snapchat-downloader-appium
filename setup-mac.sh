#!/bin/zsh
# One-time setup on a Mac: Appium + iOS driver (in this folder), Python packages.
set -e
cd "$(dirname "$0")"

need() { command -v "$1" >/dev/null || { echo "Missing $1. $2"; exit 1; } }
need xcodebuild "Install Xcode from the App Store and open it once."
need python3    "Install Python 3 (brew install python)."
need node       "Install Node.js (brew install node)."
need exiftool   "Install exiftool (brew install exiftool)."

echo "== Appium (local to this folder) =="
npm install --no-audit --no-fund
export APPIUM_HOME="$PWD/.appium"
if ./node_modules/.bin/appium driver list --installed 2>&1 | grep -q xcuitest; then
  echo "xcuitest driver already installed"
else
  ./node_modules/.bin/appium driver install xcuitest@12.22.8
fi

echo "== Python packages =="
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt

if [ ! -f my_settings.json ]; then
  cp my_settings.example.json my_settings.json
  echo
  echo "Created my_settings.json: put your Team ID and a bundle id in it (README step 3)."
fi
echo "Setup done."
