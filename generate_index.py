import argparse
import os
import sys
import sanitize_and_tag
import hashtag_tagger


def build_index(open_tagger=True):
    """Launch Custom Hashtag Tagger automatically for new images before indexing."""
    if open_tagger:
        pics_dir = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Pictures'))
        new_images = hashtag_tagger.find_unindexed_images(pics_dir)
        if new_images:
            print(f"Detected {len(new_images)} new image(s); opening Custom Hashtag Tagger App...")
            hashtag_tagger.launch_tagger(new_images, is_upload_flow=False)

    sanitize_and_tag.run_sanitization_and_tagging()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Build wallpaper catalog index and thumbnails.")
    parser.add_argument('--no-tagger', action='store_true', help="Skip launching the hashtag tagger GUI")
    args = parser.parse_args()
    build_index(open_tagger=not args.no_tagger)
