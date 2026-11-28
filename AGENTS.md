# Repository Workflow Rules

## Adding & Uploading New Wallpapers

Whenever new wallpaper images are added (for example, from `C:\Users\roysu\Downloads\WP` or directly into `Pictures/`):

1. Deduplicate and import them into `Pictures/` (`add_wallpapers.py`).
2. **BEFORE committing or pushing (`uploading`)**, automatically launch the Custom Hashtag Tagger GUI (`python hashtag_tagger.py --files ... --upload-flow`) on the newly added images so the user can assign their own custom `#hashtags`.
3. Only after the user saves and confirms in the tagger app should `sanitize_and_tag.py` regenerate `wallpapers.json`, `wallpapers.js`, and `Thumbnails/`, followed by `git commit` and `git push`.
