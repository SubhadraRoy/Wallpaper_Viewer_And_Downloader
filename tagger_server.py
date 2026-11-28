import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
import sys
import threading
import urllib.parse
from PIL import Image, ImageOps

import sanitize_and_tag
import hashtag_tagger


DEFAULT_PORT = 8765
MAX_JSON_BODY = 10 * 1024 * 1024  # 10 MB


class TaggerBackend:
    """Thread-safe controller backing the Local Hashtag Tagger web UI."""

    def __init__(self, repo_dir=None, store_path=None):
        self.repo_dir = os.path.realpath(repo_dir or hashtag_tagger.resolve_repo_dir())
        self.pictures_dir = os.path.realpath(os.path.join(self.repo_dir, "Pictures"))
        self.thumbs_dir = os.path.realpath(os.path.join(self.repo_dir, "Thumbnails"))
        self.store_path = store_path or os.path.realpath(os.path.join(self.repo_dir, "custom_tags.json"))
        self._lock = threading.Lock()

    def _load_wallpapers_meta_map(self):
        json_path = os.path.join(self.repo_dir, "wallpapers.json")
        by_name = {}
        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    for item in data:
                        fn = str(item.get("filename", "")).lower()
                        if fn:
                            by_name[fn] = item
            except Exception:
                pass
        return by_name

    def _build_session(self):
        all_paths = hashtag_tagger.list_all_images(self.pictures_dir)
        return hashtag_tagger.TagSession(all_paths, store_path=self.store_path)

    def get_state(self):
        with self._lock:
            session = self._build_session()
            meta_map = self._load_wallpapers_meta_map()
            images = []
            tagged_count = 0

            for fp in session.images:
                fname = os.path.basename(fp)
                meta = meta_map.get(fname.lower())
                custom_tags = list(session.tags_by_path.get(fp, []))
                if custom_tags:
                    tagged_count += 1

                if meta:
                    thumb_rel = meta.get("encodedThumbnail") or f"Pictures/{urllib.parse.quote(fname)}"
                    full_rel = meta.get("encodedPath") or f"Pictures/{urllib.parse.quote(fname)}"
                    title = meta.get("title") or fname
                    width = meta.get("width") or 1080
                    height = meta.get("height") or 1920
                    category = meta.get("category") or "phone"
                    primary_genre = meta.get("primaryGenre") or "animated_graphical"
                    all_tags = meta.get("tags") or []
                    is_new = False
                else:
                    try:
                        with Image.open(fp) as raw_im:
                            im = ImageOps.exif_transpose(raw_im)
                            width, height = im.size
                    except Exception:
                        width, height = 1080, 1920
                    category = "desktop" if width >= height * 1.25 else "phone"
                    thumb_rel = f"Pictures/{urllib.parse.quote(fname)}"
                    full_rel = thumb_rel
                    title = fname
                    primary_genre = "new"
                    all_tags = []
                    is_new = True

                images.append({
                    "filename": fname,
                    "title": title,
                    "thumbUrl": "/" + thumb_rel.lstrip("/"),
                    "fullUrl": "/" + full_rel.lstrip("/"),
                    "width": width,
                    "height": height,
                    "category": category,
                    "primaryGenre": primary_genre,
                    "customTags": custom_tags,
                    "tags": all_tags,
                    "isNew": is_new
                })

            return {
                "total": len(images),
                "taggedCount": tagged_count,
                "history": list(session.store.get("history", [])),
                "images": images
            }

    def apply_tags(self, filenames, raw_tags):
        with self._lock:
            session = self._build_session()
            name_to_fp = {os.path.basename(fp).lower(): fp for fp in session.images}
            targets = []
            for fn in filenames:
                fp = name_to_fp.get(str(fn or "").lower())
                if fp:
                    targets.append(fp)
            if not targets:
                return {"updated": 0, "history": session.store.get("history", [])}
            updated = session.add_tags_to_paths(targets, raw_tags)
            session.save()
            return {"updated": updated, "history": session.store.get("history", [])}

    def remove_tag(self, filename, tag="", clear=False):
        with self._lock:
            session = self._build_session()
            name_to_fp = {os.path.basename(fp).lower(): fp for fp in session.images}
            fp = name_to_fp.get(str(filename or "").lower())
            if not fp:
                return {"removed": False}
            if clear:
                session.clear_tags(fp)
            else:
                session.remove_tag(fp, tag)
            session.save()
            return {"removed": True, "customTags": session.tags_by_path.get(fp, [])}

    def import_json_payload(self, payload):
        with self._lock:
            session = self._build_session()
            name_to_fp = {os.path.basename(fp).lower(): fp for fp in session.images}
            updated = 0

            def apply_entry(fname, raw_tags):
                nonlocal updated
                fp = name_to_fp.get(str(fname or "").strip().lower())
                if not fp:
                    return
                raw_str = " ".join(str(x) for x in raw_tags) if isinstance(raw_tags, list) else str(raw_tags or "")
                if sanitize_and_tag.parse_hashtag_input(raw_str):
                    session.add_tags(fp, raw_str)
                    updated += 1

            if isinstance(payload, dict):
                if "by_filename" in payload and isinstance(payload["by_filename"], dict):
                    for fn, tags in payload["by_filename"].items():
                        apply_entry(fn, tags)
                else:
                    for fn, tags in payload.items():
                        if fn in ("by_hash", "history"):
                            continue
                        apply_entry(fn, tags)
            elif isinstance(payload, list):
                for entry in payload:
                    if isinstance(entry, dict):
                        fn = entry.get("filename") or entry.get("file_name") or ""
                        tags = entry.get("customTags") or entry.get("hashtags") or entry.get("tags") or []
                        apply_entry(fn, tags)
            else:
                raise ValueError("JSON root must be an object or array of image tag records.")

            session.save()
            return {"updated": updated, "history": session.store.get("history", [])}

    def sync_and_upload(self, push_to_github=False):
        with self._lock:
            if push_to_github:
                status = hashtag_tagger.sync_and_upload_json()
                return {
                    "ok": True,
                    "status": status,
                    "message": (
                        "Updated custom_tags.json, wallpapers.json, wallpapers.js and pushed JSON update to GitHub!"
                        if status == "uploaded"
                        else "Synced wallpapers.json & wallpapers.js locally (no uncommitted JSON changes to push)."
                    )
                }
            sanitize_and_tag.run_sanitization_and_tagging()
            return {
                "ok": True,
                "status": "synced_local",
                "message": "Saved custom_tags.json and updated wallpapers.json & wallpapers.js locally!"
            }


def make_handler(backend):
    class TaggerRequestHandler(BaseHTTPRequestHandler):
        def _allowed_origins(self):
            bound_port = self.server.server_port
            return {
                f"http://127.0.0.1:{bound_port}",
                f"http://localhost:{bound_port}"
            }
        def log_message(self, format, *args):
            # Keep server stdout concise cleanly
            pass

        def _send_json(self, status, data):
            body = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, filepath, content_type=None):
            if not os.path.isfile(filepath):
                self.send_error(404, "File not found")
                return
            if not content_type:
                content_type, _ = mimetypes.guess_type(filepath)
                content_type = content_type or "application/octet-stream"
            with open(filepath, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if content_type.startswith("text/html"):
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none';"
                )
            elif content_type.startswith("image/"):
                self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(data)

        def _is_valid_same_origin(self):
            allowed = self._allowed_origins()
            origin = self.headers.get("Origin")
            referer = self.headers.get("Referer")
            if origin:
                return origin in allowed
            if referer:
                parsed = urllib.parse.urlparse(referer)
                return f"{parsed.scheme}://{parsed.netloc}" in allowed
            # Block bare cross-origin requests that omit Origin unless explicit same-host X-Tagger-Client header
            return self.headers.get("X-Tagger-Client") == "LuminaWall"

        def _read_json_body(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length <= 0 or length > MAX_JSON_BODY:
                return None
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            req_path = urllib.parse.unquote(parsed.path)

            if req_path in ("/", "/index.html", "/tagger.html"):
                html_path = os.path.realpath(os.path.join(backend.repo_dir, "tagger.html"))
                self._send_file(html_path, "text/html; charset=utf-8")
                return

            if req_path == "/api/state":
                self._send_json(200, backend.get_state())
                return

            if req_path.startswith("/Thumbnails/") or req_path.startswith("/Pictures/"):
                rel = req_path.lstrip("/")
                target = os.path.realpath(os.path.join(backend.repo_dir, rel))
                allowed_root = backend.thumbs_dir if req_path.startswith("/Thumbnails/") else backend.pictures_dir
                if os.path.commonpath([allowed_root, target]) != allowed_root:
                    self.send_error(403, "Forbidden")
                    return
                self._send_file(target)
                return

            self.send_error(404, "Not found")

        def do_POST(self):
            if not self._is_valid_same_origin():
                self._send_json(403, {"error": "Cross-origin POST rejected"})
                return

            parsed = urllib.parse.urlparse(self.path)
            req_path = parsed.path

            try:
                body = self._read_json_body()
                if body is None:
                    self._send_json(400, {"error": "Invalid or empty JSON payload"})
                    return

                if req_path == "/api/tags/apply":
                    res = backend.apply_tags(body.get("filenames", []), body.get("rawTags", ""))
                    self._send_json(200, res)
                    return

                if req_path == "/api/tags/remove":
                    res = backend.remove_tag(
                        body.get("filename", ""),
                        tag=body.get("tag", ""),
                        clear=bool(body.get("clear", False))
                    )
                    self._send_json(200, res)
                    return

                if req_path == "/api/tags/import-json":
                    res = backend.import_json_payload(body.get("payload"))
                    self._send_json(200, res)
                    return

                if req_path == "/api/upload-json":
                    res = backend.sync_and_upload(push_to_github=bool(body.get("pushToGitHub", False)))
                    self._send_json(200, res)
                    return

                self._send_json(404, {"error": "Unknown endpoint"})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

    return TaggerRequestHandler


def create_server(port=DEFAULT_PORT, repo_dir=None, store_path=None):
    backend = TaggerBackend(repo_dir=repo_dir, store_path=store_path)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(backend))
    return server, backend


def main():
    parser = argparse.ArgumentParser(description="Start LuminaWall Local Custom Hashtag Web Tagger server.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Localhost port (default 8765)")
    args = parser.parse_args()

    server, _ = create_server(port=args.port)
    actual_port = server.server_address[1]
    print(f"LuminaWall Hashtag Tagger Web UI running at http://127.0.0.1:{actual_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
