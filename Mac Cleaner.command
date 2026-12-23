#!/bin/bash
# Double-click me in Finder to open Mac Cleaner.
cd "$(dirname "$0")" || exit 1
python3 maccleaner.py
