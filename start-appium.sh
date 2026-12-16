#!/bin/zsh
# Starts the Appium server for snap_save.py. Leave this window open.
cd "$(dirname "$0")"
export APPIUM_HOME="$PWD/.appium"
exec ./node_modules/.bin/appium --relaxed-security
