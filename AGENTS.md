# Repository Workflow Rules

## Adding & Uploading New Wallpapers

Whenever new wallpaper images are added (for example, from `C:\Users\roysu\Downloads\WP` or directly into `Pictures/`):

1. Deduplicate and import them into `Pictures/` (`add_wallpapers.py`).
2. **BEFORE committing or pushing (`uploading`)**, provide the Custom Hashtag Tagger so the user can assign their own custom `#hashtags`:
   - If running on the user's native Windows desktop (`Add_And_Upload_Wallpapers.bat` or `Open_Hashtag_Tagger.bat`), launch `python hashtag_tagger.py --files ... --upload-flow`.
   - When invoked from an AI agent shell (whose processes run inside a sandboxed desktop), start `python tagger_server.py` on `http://127.0.0.1:8765` and open it via the `browser` subagent so the user can tag images visibly and trigger JSON upload.
3. Only after the user saves and confirms should `sanitize_and_tag.py` regenerate `wallpapers.json`, `wallpapers.js`, and `Thumbnails/`, followed by `git commit` and `git push`.
