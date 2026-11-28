@echo off
cd /d "%~dp0"
echo Starting LuminaWall Custom Hashtag Tagger...
python hashtag_tagger.py --all --upload-json
pause
