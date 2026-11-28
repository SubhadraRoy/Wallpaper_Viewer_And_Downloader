import os
import shutil
import tempfile
import unittest
import tkinter as tk
from PIL import Image

import sanitize_and_tag
import hashtag_tagger
import add_wallpapers


class TestHashtagTaggerAndPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="lumina_tag_test_")
        self.img_dir = os.path.join(self.tmp_dir, "src")
        self.pics_dir = os.path.join(self.tmp_dir, "Pictures")
        os.makedirs(self.img_dir, exist_ok=True)
        os.makedirs(self.pics_dir, exist_ok=True)

        self.img1 = os.path.join(self.img_dir, "Test Wallpaper One.png")
        self.img2 = os.path.join(self.img_dir, "Test Wallpaper Two.png")
        self.img_dup = os.path.join(self.img_dir, "Duplicate Copy.png")

        # Create distinct valid images
        im1 = Image.new("RGB", (60, 100), (10, 20, 30))
        for x in range(0, 60, 3):
            im1.putpixel((x, 20), (240, 240, 240))
        im1.save(self.img1, "PNG")
        im1.save(self.img_dup, "PNG")

        im2 = Image.new("RGB", (100, 60), (200, 50, 10))
        for y in range(0, 60, 4):
            im2.putpixel((30, y), (10, 10, 250))
        im2.save(self.img2, "PNG")

        self.store_path = os.path.join(self.tmp_dir, "custom_tags.json")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_parse_and_normalize_hashtags(self):
        parsed = sanitize_and_tag.parse_hashtag_input(" #Batman, ##AMOLED  My Collection! #batman ")
        self.assertEqual(parsed, ["batman", "amoled", "my", "collection"])

    def test_deduplicate_and_import(self):
        imported, dups = add_wallpapers.deduplicate_and_import(self.img_dir, self.pics_dir)
        self.assertEqual(len(imported), 2)
        self.assertEqual(dups, 1)
        self.assertEqual(len(os.listdir(self.img_dir)), 0)
        self.assertEqual(len(os.listdir(self.pics_dir)), 2)

    def test_tag_session_single_and_bulk_persistence(self):
        imported, _ = add_wallpapers.deduplicate_and_import(self.img_dir, self.pics_dir)
        session = hashtag_tagger.TagSession(imported, store_path=self.store_path)

        session.add_tags(imported[0], "#CustomHero #DarkMode")
        session.add_tags_to_all("#MyBatchTag")
        session.save()

        loaded = sanitize_and_tag.load_custom_tags(self.store_path)
        name0 = os.path.basename(imported[0])
        name1 = os.path.basename(imported[1])

        self.assertIn("customhero", loaded["by_filename"][name0])
        self.assertIn("darkmode", loaded["by_filename"][name0])
        self.assertIn("mybatchtag", loaded["by_filename"][name0])
        self.assertEqual(loaded["by_filename"][name1], ["mybatchtag"])
        self.assertIn("mybatchtag", loaded["history"])

        # Re-open and test removal
        session2 = hashtag_tagger.TagSession([imported[0]], store_path=self.store_path)
        session2.remove_tag(imported[0], "#darkmode")
        session2.save()
        loaded2 = sanitize_and_tag.load_custom_tags(self.store_path)
        self.assertNotIn("darkmode", loaded2["by_filename"][name0])
        self.assertIn("customhero", loaded2["by_filename"][name0])

    def test_tkinter_app_smoke_lifecycle(self):
        imported, _ = add_wallpapers.deduplicate_and_import(self.img_dir, self.pics_dir)
        session = hashtag_tagger.TagSession(imported, store_path=self.store_path)
        root = tk.Tk()
        app = hashtag_tagger.HashtagTaggerApp(root, session, is_upload_flow=True)

        def auto_interact_and_confirm():
            app.tag_entry.insert(0, "#smoke_tag")
            app.on_apply_all()
            app.on_save_and_finish()

        # Dismiss any messagebox or override showinfo for headless test cleanly
        orig_showinfo = hashtag_tagger.messagebox.showinfo
        hashtag_tagger.messagebox.showinfo = lambda *a, **kw: None
        try:
            root.after(120, auto_interact_and_confirm)
            root.mainloop()
        finally:
            hashtag_tagger.messagebox.showinfo = orig_showinfo

        self.assertTrue(app.confirmed_upload)
        loaded = sanitize_and_tag.load_custom_tags(self.store_path)
        name0 = os.path.basename(imported[0])
        self.assertIn("smoke_tag", loaded["by_filename"][name0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
