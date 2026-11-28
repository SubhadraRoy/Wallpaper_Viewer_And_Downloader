import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from PIL import Image

import tagger_server


class TestTaggerServer(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="lumina_srv_test_")
        self.pics_dir = os.path.join(self.tmp_dir, "Pictures")
        self.thumbs_dir = os.path.join(self.tmp_dir, "Thumbnails")
        os.makedirs(self.pics_dir, exist_ok=True)
        os.makedirs(self.thumbs_dir, exist_ok=True)

        img_fp = os.path.join(self.pics_dir, "alpha_test.png")
        Image.new("RGB", (80, 120), (30, 60, 90)).save(img_fp, "PNG")

        # Copy tagger.html into temp repo dir so GET / works inside test sandbox
        shutil.copy2(
            os.path.join(os.path.dirname(os.path.dirname(__file__)), "tagger.html"),
            os.path.join(self.tmp_dir, "tagger.html")
        )

        self.store_path = os.path.join(self.tmp_dir, "custom_tags.json")
        with open(self.store_path, "w", encoding="utf-8") as f:
            json.dump({"by_filename": {}, "by_hash": {}, "history": []}, f)

        self.server, self.backend = tagger_server.create_server(
            port=0, repo_dir=self.tmp_dir, store_path=self.store_path
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = dict(headers or {})
        raw_body = None
        if body is not None:
            raw_body = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=raw_body, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", errors="replace")
        resp_headers = dict(resp.getheaders())
        conn.close()
        return resp.status, resp_headers, data

    def test_html_served_with_csp_and_api_state(self):
        status, headers, html = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("LuminaWall Custom Hashtag Studio", html)
        self.assertIn("frame-ancestors 'none'", headers.get("Content-Security-Policy", ""))

        status2, _, state_raw = self._request("GET", "/api/state")
        self.assertEqual(status2, 200)
        state = json.loads(state_raw)
        self.assertEqual(state["total"], 1)
        self.assertEqual(state["images"][0]["filename"], "alpha_test.png")

    def test_apply_remove_and_import_json(self):
        same_origin_headers = {"Origin": f"http://127.0.0.1:{self.port}"}

        status, _, body = self._request(
            "POST", "/api/tags/apply",
            body={"filenames": ["alpha_test.png"], "rawTags": "#Hero, #Dark"},
            headers=same_origin_headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["updated"], 1)

        status2, _, state_raw = self._request("GET", "/api/state")
        state = json.loads(state_raw)
        self.assertEqual(state["images"][0]["customTags"], ["dark", "hero"])

        status3, _, _ = self._request(
            "POST", "/api/tags/remove",
            body={"filename": "alpha_test.png", "tag": "dark"},
            headers=same_origin_headers
        )
        self.assertEqual(status3, 200)

        status4, _, imp_raw = self._request(
            "POST", "/api/tags/import-json",
            body={"payload": {"alpha_test.png": ["#imported_tag"]}},
            headers=same_origin_headers
        )
        self.assertEqual(status4, 200)
        self.assertEqual(json.loads(imp_raw)["updated"], 1)

        _, _, final_state_raw = self._request("GET", "/api/state")
        final_tags = json.loads(final_state_raw)["images"][0]["customTags"]
        self.assertEqual(final_tags, ["hero", "imported_tag"])

    def test_focus_mode_save_and_saved_tags_sidebar(self):
        same_origin_headers = {"Origin": f"http://127.0.0.1:{self.port}"}

        # Add saved hashtag preset via Saved # +
        status_add, _, add_raw = self._request(
            "POST", "/api/saved-tags",
            body={"action": "add", "tag": "#FavoritePreset"},
            headers=same_origin_headers
        )
        self.assertEqual(status_add, 200)
        self.assertIn("favoritepreset", json.loads(add_raw)["savedHashtags"])

        # Save editable image name and hashtags in Focus Mode
        status_save, _, save_raw = self._request(
            "POST", "/api/focus/save",
            body={
                "filename": "alpha_test.png",
                "title": "Custom Inspected Alpine Wallpaper",
                "rawTags": "#favoritepreset #clean_tag",
                "markReviewed": True
            },
            headers=same_origin_headers
        )
        self.assertEqual(status_save, 200)
        save_data = json.loads(save_raw)
        self.assertEqual(save_data["title"], "Custom Inspected Alpine Wallpaper")
        self.assertEqual(save_data["customTags"], ["clean_tag", "favoritepreset"])
        self.assertEqual(save_data["reviewedCount"], 1)

        # Verify state reflects edited name, tags, and reviewed status
        _, _, st_raw = self._request("GET", "/api/state")
        st = json.loads(st_raw)
        self.assertEqual(st["images"][0]["title"], "Custom Inspected Alpine Wallpaper")
        self.assertTrue(st["images"][0]["reviewed"])
        self.assertEqual(st["reviewedCount"], 1)

        # Remove preset from Saved #
        status_rm, _, rm_raw = self._request(
            "POST", "/api/saved-tags",
            body={"action": "remove", "tag": "favoritepreset"},
            headers=same_origin_headers
        )
        self.assertEqual(status_rm, 200)
        self.assertNotIn("favoritepreset", json.loads(rm_raw)["savedHashtags"])

    def test_csrf_and_path_traversal_blocked(self):
        # External origin POST must return 403
        status, _, _ = self._request(
            "POST", "/api/tags/apply",
            body={"filenames": ["alpha_test.png"], "rawTags": "#evil"},
            headers={"Origin": "https://evil.example"}
        )
        self.assertEqual(status, 403)

        # Traversal outside Pictures/ must fail
        status_trav, _, _ = self._request("GET", "/Pictures/../custom_tags.json")
        self.assertIn(status_trav, (403, 404))


if __name__ == "__main__":
    unittest.main(verbosity=2)
