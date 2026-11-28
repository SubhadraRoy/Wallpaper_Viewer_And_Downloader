import argparse
import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from PIL import Image, ImageOps, ImageTk

import sanitize_and_tag


SUGGESTED_TAGS = [
    "nature", "spiritual", "movies", "anime", "amoled", "minimal",
    "gaming", "cars", "quotes", "space", "cyberpunk", "photography"
]

BG_DARK = "#080c14"
BG_CARD = "#0f172a"
BG_INPUT = "#1e293b"
BORDER_COLOR = "#334155"
TEXT_PRIMARY = "#f8fafc"
TEXT_MUTED = "#94a3b8"
ACCENT_INDIGO = "#6366f1"
ACCENT_CYAN = "#06b6d4"
ACCENT_GREEN = "#10b981"
ACCENT_RED = "#ef4444"


def resolve_repo_dir():
    return os.path.realpath(os.path.dirname(os.path.abspath(__file__)))


def resolve_pictures_dir():
    return os.path.realpath(os.path.join(resolve_repo_dir(), "Pictures"))


def find_unindexed_images(pictures_dir):
    """Return paths of valid images in Pictures/ not yet present in wallpapers.json."""
    json_path = os.path.join(resolve_repo_dir(), "wallpapers.json")
    indexed_filenames = set()
    if os.path.exists(json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                indexed_filenames = {str(item.get("filename", "")).lower() for item in data}
        except Exception:
            pass

    if not os.path.exists(pictures_dir):
        return []

    found = []
    for name in sorted(os.listdir(pictures_dir)):
        fp = os.path.realpath(os.path.join(pictures_dir, name))
        if os.path.commonpath([pictures_dir, fp]) != pictures_dir or not os.path.isfile(fp):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif") and name.lower() not in indexed_filenames:
            found.append(fp)
    return found


def list_all_images(pictures_dir):
    """Return sorted list of all valid image paths in Pictures/."""
    if not os.path.exists(pictures_dir):
        return []
    items = []
    for name in sorted(os.listdir(pictures_dir)):
        fp = os.path.realpath(os.path.join(pictures_dir, name))
        if os.path.commonpath([pictures_dir, fp]) != pictures_dir or not os.path.isfile(fp):
            continue
        if os.path.splitext(name)[1].lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            items.append(fp)
    return items


class TagSession:
    """In-memory tagging session backed by custom_tags.json with JSON import support."""

    def __init__(self, image_paths, store_path=None):
        self.store_path = store_path
        self.store = sanitize_and_tag.load_custom_tags(store_path)
        self.images = []
        self.tags_by_path = {}
        self.sha_by_path = {}
        self.load_images(image_paths)

    def _get_sha(self, fp):
        if fp not in self.sha_by_path:
            try:
                self.sha_by_path[fp] = sanitize_and_tag.compute_file_sha256(fp)
            except Exception:
                self.sha_by_path[fp] = ""
        return self.sha_by_path[fp]

    def load_images(self, image_paths):
        """Load image paths and hydrate saved custom hashtags from custom_tags.json."""
        valid = []
        has_hash_entries = bool(self.store.get("by_hash"))
        for raw_p in image_paths:
            fp = os.path.realpath(raw_p)
            if not os.path.isfile(fp):
                continue
            name = os.path.basename(fp)
            fn_tags = self.store["by_filename"].get(name, [])
            hash_tags = self.store["by_hash"].get(self._get_sha(fp), []) if has_hash_entries else []

            existing = []
            seen = set()
            for t in fn_tags + hash_tags:
                norm = sanitize_and_tag.normalize_hashtag(t)
                if norm and norm not in seen:
                    seen.add(norm)
                    existing.append(norm)
            self.tags_by_path[fp] = existing
            valid.append(fp)
        self.images = valid

    def add_tags(self, fp, raw_text):
        """Parse raw hashtag string and attach normalized tags to a single image."""
        parsed = sanitize_and_tag.parse_hashtag_input(raw_text)
        if not parsed:
            return []
        current = self.tags_by_path.setdefault(fp, [])
        added = []
        for t in parsed:
            if t not in current:
                current.append(t)
                added.append(t)
            if t not in self.store["history"]:
                self.store["history"].insert(0, t)
        self.store["history"] = self.store["history"][:30]
        return added

    def add_tags_to_paths(self, target_paths, raw_text):
        """Attach normalized hashtags to an explicit subset of images."""
        parsed = sanitize_and_tag.parse_hashtag_input(raw_text)
        if not parsed:
            return 0
        joined = " ".join(parsed)
        count = 0
        for fp in target_paths:
            if fp in self.tags_by_path:
                self.add_tags(fp, joined)
                count += 1
        return count

    def add_tags_to_all(self, raw_text):
        """Attach normalized hashtags to every image in the current queue."""
        return self.add_tags_to_paths(self.images, raw_text)

    def remove_tag(self, fp, tag):
        """Remove a single hashtag from the image."""
        current = self.tags_by_path.get(fp, [])
        norm = sanitize_and_tag.normalize_hashtag(tag)
        self.tags_by_path[fp] = [t for t in current if t != norm]

    def clear_tags(self, fp):
        """Remove all custom hashtags from the image."""
        self.tags_by_path[fp] = []

    def import_json_file(self, json_path):
        """Import custom hashtags from a JSON file in any common schema."""
        with open(json_path, "r", encoding="utf-8") as f:
            payload = json.load(f)

        name_to_fp = {os.path.basename(fp).lower(): fp for fp in self.images}
        updated_files = 0

        def apply_pair(fname, raw_tags):
            nonlocal updated_files
            fp = name_to_fp.get(str(fname or "").strip().lower())
            if not fp:
                return
            if isinstance(raw_tags, list):
                raw_str = " ".join(str(x) for x in raw_tags)
            else:
                raw_str = str(raw_tags or "")
            if sanitize_and_tag.parse_hashtag_input(raw_str):
                self.add_tags(fp, raw_str)
                updated_files += 1

        if isinstance(payload, dict):
            if "by_filename" in payload and isinstance(payload["by_filename"], dict):
                for fname, tags in payload["by_filename"].items():
                    apply_pair(fname, tags)
            else:
                for fname, tags in payload.items():
                    if fname in ("by_hash", "history"):
                        continue
                    apply_pair(fname, tags)
        elif isinstance(payload, list):
            for entry in payload:
                if not isinstance(entry, dict):
                    continue
                fname = entry.get("filename") or entry.get("file_name") or ""
                tags = entry.get("customTags") or entry.get("hashtags") or entry.get("tags") or []
                apply_pair(fname, tags)
        else:
            raise ValueError("JSON root must be an object or array of image tag entries.")

        return updated_files

    def save(self):
        """Commit session tags atomically into custom_tags.json."""
        for fp in self.images:
            name = os.path.basename(fp)
            tags = sorted(list({
                t for t in (sanitize_and_tag.normalize_hashtag(x) for x in self.tags_by_path.get(fp, [])) if t
            }))
            if tags:
                sha = self._get_sha(fp)
                self.store["by_filename"][name] = tags
                if sha:
                    self.store["by_hash"][sha] = tags
            else:
                had_fn = name in self.store["by_filename"]
                if had_fn:
                    self.store["by_filename"].pop(name, None)
                if self.store["by_hash"]:
                    sha = self._get_sha(fp)
                    if sha:
                        self.store["by_hash"].pop(sha, None)
        sanitize_and_tag.save_custom_tags(self.store, self.store_path)


def sync_and_upload_json(commit_message=None):
    """Regenerate wallpapers.json + wallpapers.js and push JSON metadata to origin/main."""
    repo_dir = resolve_repo_dir()
    sanitize_and_tag.run_sanitization_and_tagging()

    subprocess.run(
        ["git", "add", "custom_tags.json", "wallpapers.json", "wallpapers.js"],
        cwd=repo_dir, check=True, capture_output=True, text=True
    )
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", "custom_tags.json", "wallpapers.json", "wallpapers.js"],
        cwd=repo_dir, check=True, capture_output=True, text=True
    )
    if not status.stdout.strip():
        return "updated_local_no_git_diff"

    msg = commit_message or "feat(tags): upload custom image hashtags via JSON"
    subprocess.run(["git", "commit", "-m", msg], cwd=repo_dir, check=True, capture_output=True, text=True)
    subprocess.run(["git", "push", "origin", "main"], cwd=repo_dir, check=True, capture_output=True, text=True)
    return "uploaded"


class HashtagTaggerApp:
    """Minimal desktop app for assigning custom hashtags & uploading JSON metadata."""

    def __init__(self, root, session, is_upload_flow=False, standalone_json_upload=False):
        self.root = root
        self.session = session
        self.is_upload_flow = is_upload_flow
        self.standalone_json_upload = standalone_json_upload
        self.visible_indices = list(range(len(self.session.images)))
        self.current_index = 0
        self.preview_photo = None
        self.confirmed_upload = False
        self._busy = False

        self.root.title("LuminaWall — Custom Hashtag Tagger")
        self.root.configure(bg=BG_DARK)
        self.root.geometry("1040x720")
        self.root.minsize(800, 580)
        self.root.protocol("WM_DELETE_WINDOW", self.on_window_close)

        self._build_ui()
        self._bind_shortcuts()
        self._refresh_list()
        self._show_current()

    def _build_ui(self):
        # Header bar
        header = tk.Frame(self.root, bg=BG_CARD, padx=16, pady=10, highlightthickness=1, highlightbackground=BORDER_COLOR)
        header.pack(fill=tk.X)

        tk.Label(
            header, text="# LuminaWall Custom Hashtag Tagger",
            bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 13, "bold")
        ).pack(side=tk.LEFT)

        self.batch_info_lbl = tk.Label(
            header, text="", bg=BG_CARD, fg=ACCENT_CYAN, font=("Consolas", 10, "bold")
        )
        self.batch_info_lbl.pack(side=tk.LEFT, padx=(14, 0))

        tk.Button(
            header, text="Browse Images...", command=self.on_browse_images,
            bg=BG_INPUT, fg=TEXT_PRIMARY, activebackground="#334155", activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT, padx=10, pady=4, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.RIGHT)

        tk.Button(
            header, text="Import JSON...", command=self.on_import_json,
            bg=BG_INPUT, fg=ACCENT_CYAN, activebackground="#334155", activeforeground="#ffffff",
            relief=tk.FLAT, padx=10, pady=4, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.RIGHT, padx=(0, 8))

        # Main split workspace
        body = tk.Frame(self.root, bg=BG_DARK, padx=14, pady=12)
        body.pack(fill=tk.BOTH, expand=True)

        # Left column: Search + Multi-select image list
        left_col = tk.Frame(body, bg=BG_CARD, width=270, highlightthickness=1, highlightbackground=BORDER_COLOR)
        left_col.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        left_col.pack_propagate(False)

        tk.Label(
            left_col, text="Images (Ctrl/Shift-click for multi-select)", bg=BG_CARD, fg=TEXT_MUTED,
            font=("Segoe UI", 8, "bold"), anchor="w", padx=10, pady=6
        ).pack(fill=tk.X)

        self.filter_var = tk.StringVar(master=self.root)
        self.filter_var.trace_add("write", lambda *_: self._apply_queue_filter())
        filter_entry = tk.Entry(
            left_col, textvariable=self.filter_var, bg=BG_INPUT, fg=TEXT_PRIMARY,
            insertbackground="#ffffff", relief=tk.FLAT, font=("Segoe UI", 9)
        )
        filter_entry.pack(fill=tk.X, padx=8, pady=(0, 6), ipady=4)

        list_frame = tk.Frame(left_col, bg=BG_CARD)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 8))

        scrollbar = tk.Scrollbar(list_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.queue_listbox = tk.Listbox(
            list_frame, bg=BG_DARK, fg=TEXT_PRIMARY, selectbackground=ACCENT_INDIGO,
            selectforeground="#ffffff", relief=tk.FLAT, borderwidth=0,
            selectmode=tk.EXTENDED, exportselection=False,
            font=("Consolas", 9), yscrollcommand=scrollbar.set, activestyle="none"
        )
        self.queue_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.queue_listbox.yview)
        self.queue_listbox.bind("<<ListboxSelect>>", self.on_select_from_list)

        # Center + Right container
        right_area = tk.Frame(body, bg=BG_DARK)
        right_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Image preview card
        preview_card = tk.Frame(right_area, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_COLOR, padx=12, pady=10)
        preview_card.pack(fill=tk.BOTH, expand=True)

        self.meta_lbl = tk.Label(
            preview_card, text="No images loaded", bg=BG_CARD, fg=TEXT_MUTED, font=("Consolas", 9)
        )
        self.meta_lbl.pack(fill=tk.X, pady=(0, 6))

        self.canvas_lbl = tk.Label(preview_card, bg="#030508", text="Preview", fg=TEXT_MUTED)
        self.canvas_lbl.pack(fill=tk.BOTH, expand=True)

        # Hashtag editor card
        editor = tk.Frame(right_area, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_COLOR, padx=14, pady=12)
        editor.pack(fill=tk.X, pady=(10, 0))

        tk.Label(
            editor,
            text="Custom Hashtags (e.g. #spiderman, #amoled, #mycollection — Enter adds to image):",
            bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(fill=tk.X)

        input_row = tk.Frame(editor, bg=BG_CARD, pady=6)
        input_row.pack(fill=tk.X)

        self.tag_entry = tk.Entry(
            input_row, bg=BG_INPUT, fg=TEXT_PRIMARY, insertbackground="#ffffff",
            relief=tk.FLAT, font=("Segoe UI", 11)
        )
        self.tag_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 8))
        self.tag_entry.bind("<Return>", lambda _e: self.on_add_current())

        tk.Button(
            input_row, text="Add to Current", command=self.on_add_current,
            bg=ACCENT_INDIGO, fg="#ffffff", activebackground="#4f46e5", activeforeground="#ffffff",
            relief=tk.FLAT, padx=10, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.LEFT, padx=(0, 5))

        tk.Button(
            input_row, text="Apply to Selected", command=self.on_apply_selected,
            bg="#0e7490", fg="#ffffff", activebackground="#0891b2", activeforeground="#ffffff",
            relief=tk.FLAT, padx=10, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.LEFT, padx=(0, 5))

        tk.Button(
            input_row, text="Apply to ALL", command=self.on_apply_all,
            bg=ACCENT_CYAN, fg="#030508", activebackground="#0891b2", activeforeground="#ffffff",
            relief=tk.FLAT, padx=10, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.LEFT)

        tk.Label(
            editor, text="Assigned Hashtags on This Image (click a tag to remove):",
            bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 8, "bold"), anchor="w"
        ).pack(fill=tk.X, pady=(4, 2))

        self.active_tags_frame = tk.Frame(editor, bg=BG_CARD)
        self.active_tags_frame.pack(fill=tk.X, pady=(0, 8))

        tk.Label(
            editor, text="Quick Add (Your Recent & Suggested Hashtags):",
            bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 8, "bold"), anchor="w"
        ).pack(fill=tk.X, pady=(2, 2))

        self.quick_tags_frame = tk.Frame(editor, bg=BG_CARD)
        self.quick_tags_frame.pack(fill=tk.X)

        # Footer action bar
        footer = tk.Frame(self.root, bg=BG_CARD, padx=16, pady=10, highlightthickness=1, highlightbackground=BORDER_COLOR)
        footer.pack(fill=tk.X)

        tk.Button(
            footer, text="← Prev", command=self.on_prev,
            bg=BG_INPUT, fg=TEXT_PRIMARY, relief=tk.FLAT, padx=12, pady=6,
            font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.LEFT, padx=(0, 6))

        tk.Button(
            footer, text="Next →", command=self.on_next,
            bg=BG_INPUT, fg=TEXT_PRIMARY, relief=tk.FLAT, padx=12, pady=6,
            font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.LEFT, padx=(0, 12))

        tk.Button(
            footer, text="Clear Current", command=self.on_clear_current,
            bg=BG_INPUT, fg="#fca5a5", relief=tk.FLAT, padx=10, pady=6,
            font=("Segoe UI", 9), cursor="hand2"
        ).pack(side=tk.LEFT)

        self.status_lbl = tk.Label(
            footer, text="", bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 9, "bold")
        )
        self.status_lbl.pack(side=tk.LEFT, padx=14)

        if self.standalone_json_upload:
            self.primary_btn = tk.Button(
                footer, text="Save & Upload JSON Data", command=self.on_save_and_upload_json,
                bg=ACCENT_GREEN, fg="#030508", activebackground="#059669", activeforeground="#ffffff",
                relief=tk.FLAT, padx=16, pady=7, font=("Segoe UI", 10, "bold"), cursor="hand2"
            )
            self.primary_btn.pack(side=tk.RIGHT)
            tk.Button(
                footer, text="Save JSON Locally Only", command=self.on_save_and_finish,
                bg=BG_INPUT, fg=TEXT_PRIMARY, relief=tk.FLAT, padx=12, pady=7,
                font=("Segoe UI", 9, "bold"), cursor="hand2"
            ).pack(side=tk.RIGHT, padx=(0, 8))
        else:
            save_label = "Save Hashtags & Continue Upload" if self.is_upload_flow else "Save Hashtags & Close"
            self.primary_btn = tk.Button(
                footer, text=save_label, command=self.on_save_and_finish,
                bg=ACCENT_GREEN, fg="#030508", activebackground="#059669", activeforeground="#ffffff",
                relief=tk.FLAT, padx=16, pady=7, font=("Segoe UI", 10, "bold"), cursor="hand2"
            )
            self.primary_btn.pack(side=tk.RIGHT)
            if self.is_upload_flow:
                tk.Button(
                    footer, text="Cancel Upload", command=self.on_cancel,
                    bg="#450a0a", fg="#fecaca", activebackground=ACCENT_RED, activeforeground="#ffffff",
                    relief=tk.FLAT, padx=12, pady=7, font=("Segoe UI", 9, "bold"), cursor="hand2"
                ).pack(side=tk.RIGHT, padx=(0, 10))

        self.tag_entry.focus_set()

    def _bind_shortcuts(self):
        self.root.bind("<Control-Return>", lambda _e: self.on_save_and_upload_json() if self.standalone_json_upload else self.on_save_and_finish())
        self.root.bind("<Prior>", lambda _e: self.on_prev())
        self.root.bind("<Next>", lambda _e: self.on_next())

    def _apply_queue_filter(self):
        q = (self.filter_var.get() or "").strip().lstrip("#").lower()
        self.visible_indices = []
        for idx, fp in enumerate(self.session.images):
            name = os.path.basename(fp).lower()
            tags = self.session.tags_by_path.get(fp, [])
            if not q or q in name or any(q in t for t in tags):
                self.visible_indices.append(idx)
        self._refresh_list()

    def _refresh_list(self):
        self.queue_listbox.delete(0, tk.END)
        tagged_count = sum(1 for fp in self.session.images if self.session.tags_by_path.get(fp))
        active_list_row = None

        for list_row, real_idx in enumerate(self.visible_indices):
            fp = self.session.images[real_idx]
            tags = self.session.tags_by_path.get(fp, [])
            prefix = "✓ " if tags else "• "
            tag_preview = f" [{', '.join('#' + t for t in tags[:2])}]" if tags else ""
            self.queue_listbox.insert(tk.END, f"{prefix}{real_idx + 1}. {os.path.basename(fp)}{tag_preview}")
            if real_idx == self.current_index:
                active_list_row = list_row

        if active_list_row is not None:
            self.queue_listbox.selection_clear(0, tk.END)
            self.queue_listbox.selection_set(active_list_row)
            self.queue_listbox.see(active_list_row)

        total = len(self.session.images)
        shown = len(self.visible_indices)
        self.batch_info_lbl.config(text=f"{shown}/{total} shown | {tagged_count} tagged")

    def _render_quick_chips(self):
        for w in self.quick_tags_frame.winfo_children():
            w.destroy()

        chips = []
        seen = set()
        for t in self.session.store.get("history", []) + SUGGESTED_TAGS:
            if t not in seen:
                seen.add(t)
                chips.append(t)
            if len(chips) >= 12:
                break

        for t in chips:
            tk.Button(
                self.quick_tags_frame, text=f"#{t}",
                command=lambda tag=t: self._quick_toggle_tag(tag),
                bg=BG_INPUT, fg=ACCENT_CYAN, activebackground=ACCENT_INDIGO, activeforeground="#ffffff",
                relief=tk.FLAT, padx=8, pady=2, font=("Consolas", 9), cursor="hand2"
            ).pack(side=tk.LEFT, padx=(0, 5), pady=2)

    def _render_active_chips(self, fp):
        for w in self.active_tags_frame.winfo_children():
            w.destroy()

        tags = self.session.tags_by_path.get(fp, [])
        if not tags:
            tk.Label(
                self.active_tags_frame, text="(No custom hashtags yet)",
                bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 9, "italic")
            ).pack(side=tk.LEFT)
            return

        for t in tags:
            tk.Button(
                self.active_tags_frame, text=f"#{t} ×",
                command=lambda tag=t: self._remove_tag_and_refresh(tag),
                bg="#312e81", fg="#e0e7ff", activebackground="#7f1d1d", activeforeground="#ffffff",
                relief=tk.FLAT, padx=8, pady=2, font=("Consolas", 9, "bold"), cursor="hand2"
            ).pack(side=tk.LEFT, padx=(0, 6), pady=2)

    def _show_current(self):
        self._render_quick_chips()
        if not self.session.images:
            self.meta_lbl.config(text="No images selected — click 'Browse Images...' or add files first.")
            self.canvas_lbl.config(image="", text="No Preview")
            self._render_active_chips("")
            return

        self.current_index = max(0, min(self.current_index, len(self.session.images) - 1))
        fp = self.session.images[self.current_index]
        name = os.path.basename(fp)
        self._render_active_chips(fp)

        try:
            with Image.open(fp) as raw_img:
                img = ImageOps.exif_transpose(raw_img)
                w, h = img.size
                device = "Mobile (9:16)" if h >= w else "Desktop (16:9)"
                self.meta_lbl.config(
                    text=f"[{self.current_index + 1}/{len(self.session.images)}]  {name}  •  {w}x{h}  •  {device}"
                )
                preview = img.copy()
                if preview.mode not in ("RGB", "RGBA"):
                    preview = preview.convert("RGB")
                preview.thumbnail((560, 340), Image.Resampling.LANCZOS)
                self.preview_photo = ImageTk.PhotoImage(preview)
                self.canvas_lbl.config(image=self.preview_photo, text="")
        except Exception as exc:
            self.meta_lbl.config(text=f"{name} (preview error: {exc})")
            self.canvas_lbl.config(image="", text="Could not render preview")

    def _quick_toggle_tag(self, tag):
        if not self.session.images:
            return
        fp = self.session.images[self.current_index]
        if tag in self.session.tags_by_path.get(fp, []):
            self.session.remove_tag(fp, tag)
        else:
            self.session.add_tags(fp, tag)
        self._refresh_list()
        self._show_current()

    def _remove_tag_and_refresh(self, tag):
        if not self.session.images:
            return
        fp = self.session.images[self.current_index]
        self.session.remove_tag(fp, tag)
        self._refresh_list()
        self._show_current()

    def on_select_from_list(self, _event):
        sel = self.queue_listbox.curselection()
        if sel and sel[0] < len(self.visible_indices):
            self.current_index = self.visible_indices[sel[0]]
            self._show_current()

    def on_add_current(self):
        if not self.session.images:
            return
        raw = self.tag_entry.get().strip()
        if not raw:
            return
        fp = self.session.images[self.current_index]
        self.session.add_tags(fp, raw)
        self.tag_entry.delete(0, tk.END)
        if self.current_index < len(self.session.images) - 1:
            self.current_index += 1
        self._refresh_list()
        self._show_current()
        self.tag_entry.focus_set()

    def on_apply_selected(self):
        if not self.session.images:
            return
        raw = self.tag_entry.get().strip()
        if not raw:
            messagebox.showinfo("Custom Hashtag", "Type at least one hashtag before clicking 'Apply to Selected'.")
            return
        sel = self.queue_listbox.curselection()
        if not sel:
            target_paths = [self.session.images[self.current_index]]
        else:
            target_paths = [self.session.images[self.visible_indices[row]] for row in sel if row < len(self.visible_indices)]
        count = self.session.add_tags_to_paths(target_paths, raw)
        self.tag_entry.delete(0, tk.END)
        self._refresh_list()
        self._show_current()
        self.status_lbl.config(text=f"Tagged {count} selected image(s).")

    def on_apply_all(self):
        if not self.session.images:
            return
        raw = self.tag_entry.get().strip()
        if not raw:
            messagebox.showinfo("Custom Hashtag", "Type at least one hashtag before clicking 'Apply to ALL'.")
            return
        count = self.session.add_tags_to_all(raw)
        self.tag_entry.delete(0, tk.END)
        self._refresh_list()
        self._show_current()
        messagebox.showinfo("Applied to Batch", f"Added hashtag(s) to all {count} images in queue.")

    def on_clear_current(self):
        if not self.session.images:
            return
        fp = self.session.images[self.current_index]
        self.session.clear_tags(fp)
        self._refresh_list()
        self._show_current()

    def on_prev(self):
        if self.current_index > 0:
            self.current_index -= 1
            self._refresh_list()
            self._show_current()

    def on_next(self):
        if self.current_index < len(self.session.images) - 1:
            self.current_index += 1
            self._refresh_list()
            self._show_current()

    def on_browse_images(self):
        pics_dir = resolve_pictures_dir()
        chosen = filedialog.askopenfilenames(
            title="Select Wallpaper Images to Tag",
            initialdir=pics_dir if os.path.exists(pics_dir) else os.path.expanduser("~"),
            filetypes=[("Image files", "*.jpg *.jpeg *.png *.webp *.gif")]
        )
        if chosen:
            self.session.load_images(chosen)
            self.visible_indices = list(range(len(self.session.images)))
            self.current_index = 0
            self._refresh_list()
            self._show_current()

    def on_import_json(self):
        json_file = filedialog.askopenfilename(
            title="Import Custom Hashtags from JSON",
            initialdir=resolve_repo_dir(),
            filetypes=[("JSON files", "*.json")]
        )
        if not json_file:
            return
        try:
            count = self.session.import_json_file(json_file)
            self._refresh_list()
            self._show_current()
            self.status_lbl.config(text=f"Imported JSON tags for {count} image(s).")
            messagebox.showinfo("JSON Imported", f"Loaded custom hashtags for {count} matching image(s).")
        except Exception as exc:
            messagebox.showerror("JSON Import Error", f"Failed to import JSON:\n{exc}")

    def _flush_pending_entry(self):
        pending_raw = self.tag_entry.get().strip()
        if pending_raw and self.session.images:
            self.session.add_tags(self.session.images[self.current_index], pending_raw)
            self.tag_entry.delete(0, tk.END)
        self.session.save()

    def on_save_and_finish(self):
        if self._busy:
            return
        self._flush_pending_entry()
        if self.standalone_json_upload:
            sanitize_and_tag.run_sanitization_and_tagging()
            messagebox.showinfo("Saved Locally", "Saved custom_tags.json and updated wallpapers.json + wallpapers.js.")
            return
        self.confirmed_upload = True
        self.root.destroy()

    def on_save_and_upload_json(self):
        if self._busy:
            return
        self._busy = True
        self._flush_pending_entry()
        self.primary_btn.config(state=tk.DISABLED, text="Uploading JSON...")
        self.status_lbl.config(text="Syncing JSON & pushing to GitHub...")

        def worker():
            try:
                result = sync_and_upload_json()
                self.root.after(0, lambda: self._on_upload_complete(True, result))
            except Exception as exc:
                err_msg = str(exc)
                self.root.after(0, lambda: self._on_upload_complete(False, err_msg))

        threading.Thread(target=worker, daemon=True).start()

    def _on_upload_complete(self, ok, detail):
        self._busy = False
        self.primary_btn.config(state=tk.NORMAL, text="Save & Upload JSON Data")
        if ok:
            self.confirmed_upload = True
            msg = (
                "JSON hashtag data updated and pushed to GitHub origin/main!"
                if detail == "uploaded"
                else "wallpapers.json and wallpapers.js synced (no new JSON changes to push)."
            )
            self.status_lbl.config(text=msg)
            messagebox.showinfo("JSON Upload Complete", msg)
        else:
            self.status_lbl.config(text="JSON upload failed.")
            messagebox.showerror("JSON Upload Failed", f"Could not push JSON update:\n{detail}")

    def on_cancel(self):
        if self._busy:
            return
        self.confirmed_upload = False
        self.root.destroy()

    def on_window_close(self):
        if self._busy:
            return
        if self.is_upload_flow:
            choice = messagebox.askyesnocancel(
                "Finish Tagging?",
                "Save custom hashtags and continue uploading?\n(Yes = Save & Upload, No = Cancel Upload)"
            )
            if choice is None:
                return
            if choice:
                self.on_save_and_finish()
            else:
                self.on_cancel()
        elif self.standalone_json_upload:
            choice = messagebox.askyesnocancel(
                "Upload JSON Before Closing?",
                "Save tags & upload JSON data to GitHub before closing?\n(Yes = Save & Upload JSON, No = Close Without Uploading)"
            )
            if choice is None:
                return
            if choice:
                self._flush_pending_entry()
                try:
                    sync_and_upload_json()
                except Exception as exc:
                    messagebox.showerror("Upload Failed", str(exc))
                    return
            self.root.destroy()
        else:
            self._flush_pending_entry()
            self.confirmed_upload = True
            self.root.destroy()


def launch_tagger(image_paths=None, is_upload_flow=False, standalone_json_upload=False):
    """Launch the Hashtag Tagger GUI window. Returns True if user saved/confirmed."""
    pics_dir = resolve_pictures_dir()
    if image_paths is None:
        image_paths = list_all_images(pics_dir)

    session = TagSession(image_paths)
    root = tk.Tk()
    app = HashtagTaggerApp(
        root, session,
        is_upload_flow=is_upload_flow,
        standalone_json_upload=standalone_json_upload
    )
    root.mainloop()
    return app.confirmed_upload


def main():
    parser = argparse.ArgumentParser(description="LuminaWall Basic Custom Hashtag Tagger App")
    parser.add_argument("--files", nargs="*", help="Specific image files to tag")
    parser.add_argument("--all", action="store_true", help="Load all existing wallpapers in Pictures/")
    parser.add_argument("--new-only", action="store_true", help="Only load unindexed/new wallpapers")
    parser.add_argument("--upload-flow", action="store_true", help="Run in pre-upload batch confirmation mode")
    parser.add_argument("--upload-json", action="store_true", help="Enable direct JSON sync & GitHub upload button")
    args = parser.parse_args()

    pics_dir = resolve_pictures_dir()
    if args.files:
        targets = args.files
    elif args.new_only:
        targets = find_unindexed_images(pics_dir)
        if not targets:
            print("No new untagged wallpapers detected.")
            return 0
    elif args.all:
        targets = list_all_images(pics_dir)
    else:
        targets = list_all_images(pics_dir)

    confirmed = launch_tagger(
        targets,
        is_upload_flow=args.upload_flow,
        standalone_json_upload=args.upload_json or (not args.upload_flow)
    )
    return 0 if confirmed else 1


if __name__ == "__main__":
    sys.exit(main())
