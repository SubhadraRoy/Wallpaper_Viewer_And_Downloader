import argparse
import os
import re
import shutil
import subprocess
import sys
from PIL import Image, ImageOps

import sanitize_and_tag
import hashtag_tagger


DEFAULT_INCOMING_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "WP")


def compute_dhash(filepath, hash_size=8):
    """Compute a 64-bit perceptual difference hash (dHash) for near-duplicate detection."""
    try:
        with Image.open(filepath) as raw_img:
            img = ImageOps.exif_transpose(raw_img).convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
            pixels = list(img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata())
        diff = 0
        for row in range(hash_size):
            offset = row * (hash_size + 1)
            for col in range(hash_size):
                diff = (diff << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
        return diff
    except Exception:
        return None


def hamming_distance(h1, h2):
    if h1 is None or h2 is None:
        return 999
    return (h1 ^ h2).bit_count()


def deduplicate_and_import(source_dir, pictures_dir):
    """Deduplicate incoming images against Pictures/ and move unique valid images in."""
    os.makedirs(pictures_dir, exist_ok=True)
    if not source_dir or not os.path.exists(source_dir):
        return [], 0

    existing_hashes = set()
    existing_dhashes = []
    existing_names = set()

    for name in sorted(os.listdir(pictures_dir)):
        fp = os.path.realpath(os.path.join(pictures_dir, name))
        if os.path.isfile(fp) and os.path.splitext(name)[1].lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            existing_names.add(name.lower())
            try:
                existing_hashes.add(sanitize_and_tag.compute_file_sha256(fp))
                dh = compute_dhash(fp)
                if dh is not None:
                    existing_dhashes.append(dh)
            except Exception:
                pass

    imported_paths = []
    duplicates_removed = 0

    for entry in sorted(os.listdir(source_dir)):
        src_fp = os.path.realpath(os.path.join(source_dir, entry))
        if not os.path.isfile(src_fp):
            continue
        if os.path.splitext(entry)[1].lower() not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            continue
        if not sanitize_and_tag.is_valid_image_file(src_fp):
            continue
        if os.path.getsize(src_fp) > sanitize_and_tag.MAX_FILE_SIZE:
            continue

        sha = sanitize_and_tag.compute_file_sha256(src_fp)
        dh = compute_dhash(src_fp)

        is_dup = (sha in existing_hashes) or any(hamming_distance(dh, ex_dh) <= 1 for ex_dh in existing_dhashes)
        if is_dup:
            try:
                os.remove(src_fp)
                duplicates_removed += 1
            except Exception:
                pass
            continue

        clean_name = sanitize_and_tag.sanitize_filename(entry)
        stem, ext = os.path.splitext(clean_name)
        candidate = clean_name
        suffix = 2
        while candidate.lower() in existing_names or os.path.exists(os.path.join(pictures_dir, candidate)):
            candidate = f"{stem}_{suffix}{ext}"
            suffix += 1

        dest_fp = os.path.realpath(os.path.join(pictures_dir, candidate))
        if os.path.commonpath([pictures_dir, dest_fp]) != pictures_dir:
            continue

        shutil.move(src_fp, dest_fp)
        existing_hashes.add(sha)
        if dh is not None:
            existing_dhashes.append(dh)
        existing_names.add(candidate.lower())
        imported_paths.append(dest_fp)

    return imported_paths, duplicates_removed


def prune_orphaned_thumbnails(pictures_dir, thumb_dir):
    """Remove thumbnails whose target wallpaper no longer exists."""
    if not os.path.exists(thumb_dir):
        return 0
    valid_stems = {
        os.path.splitext(f)[0]
        for f in os.listdir(pictures_dir)
        if os.path.isfile(os.path.join(pictures_dir, f))
    }
    removed = 0
    safe_stems = {re.sub(r'[^a-zA-Z0-9_-]', '_', s) for s in valid_stems}
    for tf in os.listdir(thumb_dir):
        m = re.match(r'^thumb_\d+_(.+)\.jpg$', tf)
        if not m or m.group(1) not in safe_stems:
            try:
                os.remove(os.path.join(thumb_dir, tf))
                removed += 1
            except Exception:
                pass
    return removed


def run_git_upload(new_count):
    """Commit updated wallpapers, tags, thumbnails, and push to origin/main."""
    repo_dir = os.path.dirname(os.path.abspath(__file__))
    subprocess.run(["git", "add", "-A"], cwd=repo_dir, check=True)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo_dir, capture_output=True, text=True, check=True)
    if not status.stdout.strip():
        print("Nothing changed to upload.")
        return
    msg = f"feat(catalog): add {new_count} tagged wallpaper(s) and update catalog"
    subprocess.run(["git", "commit", "-m", msg], cwd=repo_dir, check=True)
    subprocess.run(["git", "push", "origin", "main"], cwd=repo_dir, check=True)
    print("Successfully uploaded changes to GitHub origin/main.")


def main():
    parser = argparse.ArgumentParser(description="Import, deduplicate, custom-tag via GUI, index, and upload wallpapers.")
    parser.add_argument("--source", default=DEFAULT_INCOMING_DIR, help="Source folder containing new wallpapers")
    parser.add_argument("--no-tagger", action="store_true", help="Skip opening the interactive Hashtag Tagger GUI")
    parser.add_argument("--no-upload", action="store_true", help="Skip git commit and push after indexing")
    args = parser.parse_args()

    repo_dir = os.path.dirname(os.path.abspath(__file__))
    pictures_dir = os.path.realpath(os.path.join(repo_dir, "Pictures"))
    thumb_dir = os.path.realpath(os.path.join(repo_dir, "Thumbnails"))

    imported_paths, dups_removed = deduplicate_and_import(args.source, pictures_dir)
    if dups_removed:
        print(f"Removed {dups_removed} duplicate image(s) from incoming batch.")
    if imported_paths:
        print(f"Imported {len(imported_paths)} unique new wallpaper(s) into Pictures/.")

    # Also detect any newly dropped unindexed files already in Pictures/
    pending_to_tag = list(dict.fromkeys(imported_paths + hashtag_tagger.find_unindexed_images(pictures_dir)))

    if pending_to_tag and not args.no_tagger:
        print(f"Opening Custom Hashtag Tagger App for {len(pending_to_tag)} new wallpaper(s) before upload...")
        confirmed = hashtag_tagger.launch_tagger(pending_to_tag, is_upload_flow=not args.no_upload)
        if not confirmed:
            print("Upload cancelled by user inside Hashtag Tagger App.")
            return 1
    elif not pending_to_tag and not args.no_tagger:
        print("No new images found to tag.")

    prune_orphaned_thumbnails(pictures_dir, thumb_dir)
    sanitize_and_tag.run_sanitization_and_tagging()

    if not args.no_upload:
        run_git_upload(len(pending_to_tag))

    return 0


if __name__ == "__main__":
    sys.exit(main())
