import argparse
import os
import sys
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


def resolve_pictures_dir():
    return os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "Pictures"))


def find_unindexed_images(pictures_dir):
    """Return paths of valid images in Pictures/ not yet present in wallpapers.json."""
    json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wallpapers.json")
    indexed_filenames = set()
    if os.path.exists(json_path):
        try:
            import json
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
    """Return sorted list of all image paths in Pictures/."""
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
    """In-memory tagging session backed by custom_tags.json."""

    def __init__(self, image_paths, store_path=None):
        self.store_path = store_path
        self.store = sanitize_and_tag.load_custom_tags(store_path)
        self.images = []
        self.tags_by_path = {}
        self.sha_by_path = {}
        self.load_images(image_paths)

    def load_images(self, image_paths):
        """Load image metadata and any previously saved custom hashtags."""
        valid = []
        for raw_p in image_paths:
            fp = os.path.realpath(raw_p)
            if not os.path.isfile(fp):
                continue
            name = os.path.basename(fp)
            try:
                sha = sanitize_and_tag.compute_file_sha256(fp)
            except Exception:
                sha = ""
            self.sha_by_path[fp] = sha

            existing = []
            seen = set()
            for t in self.store["by_filename"].get(name, []) + self.store["by_hash"].get(sha, []):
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

    def add_tags_to_all(self, raw_text):
        """Attach normalized hashtags to every image in the current batch."""
        parsed = sanitize_and_tag.parse_hashtag_input(raw_text)
        if not parsed:
            return 0
        for fp in self.images:
            self.add_tags(fp, " ".join(parsed))
        return len(self.images)

    def remove_tag(self, fp, tag):
        """Remove a single hashtag from the image."""
        current = self.tags_by_path.get(fp, [])
        norm = sanitize_and_tag.normalize_hashtag(tag)
        self.tags_by_path[fp] = [t for t in current if t != norm]

    def clear_tags(self, fp):
        """Remove all custom hashtags from the image."""
        self.tags_by_path[fp] = []

    def save(self):
        """Commit session tags cleanly into custom_tags.json."""
        for fp in self.images:
            name = os.path.basename(fp)
            sha = self.sha_by_path.get(fp, "")
            tags = sorted(list({
                t for t in (sanitize_and_tag.normalize_hashtag(x) for x in self.tags_by_path.get(fp, [])) if t
            }))
            if tags:
                self.store["by_filename"][name] = tags
                if sha:
                    self.store["by_hash"][sha] = tags
            else:
                self.store["by_filename"].pop(name, None)
                if sha:
                    self.store["by_hash"].pop(sha, None)
        sanitize_and_tag.save_custom_tags(self.store, self.store_path)


class HashtagTaggerApp:
    """Minimal desktop app for assigning custom hashtags to wallpapers before upload."""

    def __init__(self, root, session, is_upload_flow=False):
        self.root = root
        self.session = session
        self.is_upload_flow = is_upload_flow
        self.current_index = 0
        self.preview_photo = None
        self.confirmed_upload = False

        self.root.title("LuminaWall — Custom Hashtag Tagger")
        self.root.configure(bg=BG_DARK)
        self.root.geometry("980x680")
        self.root.minsize(780, 560)
        self.root.protocol("WM_DELETE_WINDOW", self.on_window_close)

        self._build_ui()
        self._bind_shortcuts()
        self._refresh_list()
        self._show_current()

    def _build_ui(self):
        # Header bar
        header = tk.Frame(self.root, bg=BG_CARD, padx=16, pady=10, highlightthickness=1, highlightbackground=BORDER_COLOR)
        header.pack(fill=tk.X)

        title_lbl = tk.Label(
            header, text="# LuminaWall Custom Hashtag Tagger",
            bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 13, "bold")
        )
        title_lbl.pack(side=tk.LEFT)

        self.batch_info_lbl = tk.Label(
            header, text="", bg=BG_CARD, fg=ACCENT_CYAN, font=("Consolas", 10, "bold")
        )
        self.batch_info_lbl.pack(side=tk.LEFT, padx=(14, 0))

        browse_btn = tk.Button(
            header, text="Browse Images...", command=self.on_browse_images,
            bg=BG_INPUT, fg=TEXT_PRIMARY, activebackground="#334155", activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT, padx=10, pady=4, font=("Segoe UI", 9, "bold"), cursor="hand2"
        )
        browse_btn.pack(side=tk.RIGHT)

        # Main split workspace
        body = tk.Frame(self.root, bg=BG_DARK, padx=14, pady=12)
        body.pack(fill=tk.BOTH, expand=True)

        # Left column: image list
        left_col = tk.Frame(body, bg=BG_CARD, width=230, highlightthickness=1, highlightbackground=BORDER_COLOR)
        left_col.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        left_col.pack_propagate(False)

        tk.Label(
            left_col, text="Images in Queue", bg=BG_CARD, fg=TEXT_MUTED,
            font=("Segoe UI", 9, "bold"), anchor="w", padx=10, pady=8
        ).pack(fill=tk.X)

        list_frame = tk.Frame(left_col, bg=BG_CARD)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 8))

        scrollbar = tk.Scrollbar(list_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.queue_listbox = tk.Listbox(
            list_frame, bg=BG_DARK, fg=TEXT_PRIMARY, selectbackground=ACCENT_INDIGO,
            selectforeground="#ffffff", relief=tk.FLAT, borderwidth=0,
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
            text="Custom Hashtags (type e.g. #spiderman, #amoled, #mycollection — Enter adds to image):",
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
            input_row, text="Add to Image", command=self.on_add_current,
            bg=ACCENT_INDIGO, fg="#ffffff", activebackground="#4f46e5", activeforeground="#ffffff",
            relief=tk.FLAT, padx=12, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.LEFT, padx=(0, 6))

        tk.Button(
            input_row, text="Apply to ALL", command=self.on_apply_all,
            bg=ACCENT_CYAN, fg="#030508", activebackground="#0891b2", activeforeground="#ffffff",
            relief=tk.FLAT, padx=12, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side=tk.LEFT)

        # Active hashtags on current image
        tk.Label(
            editor, text="Assigned Hashtags on This Image (click a tag to remove):",
            bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 8, "bold"), anchor="w"
        ).pack(fill=tk.X, pady=(4, 2))

        self.active_tags_frame = tk.Frame(editor, bg=BG_CARD)
        self.active_tags_frame.pack(fill=tk.X, pady=(0, 8))

        # Quick preset & history chips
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

        save_label = "Save Hashtags & Continue Upload" if self.is_upload_flow else "Save Hashtags & Close"
        tk.Button(
            footer, text=save_label, command=self.on_save_and_finish,
            bg=ACCENT_GREEN, fg="#030508", activebackground="#059669", activeforeground="#ffffff",
            relief=tk.FLAT, padx=16, pady=7, font=("Segoe UI", 10, "bold"), cursor="hand2"
        ).pack(side=tk.RIGHT)

        if self.is_upload_flow:
            tk.Button(
                footer, text="Cancel Upload", command=self.on_cancel,
                bg="#450a0a", fg="#fecaca", activebackground=ACCENT_RED, activeforeground="#ffffff",
                relief=tk.FLAT, padx=12, pady=7, font=("Segoe UI", 9, "bold"), cursor="hand2"
            ).pack(side=tk.RIGHT, padx=(0, 10))

        self.tag_entry.focus_set()

    def _bind_shortcuts(self):
        self.root.bind("<Control-Return>", lambda _e: self.on_save_and_finish())
        self.root.bind("<Prior>", lambda _e: self.on_prev())
        self.root.bind("<Next>", lambda _e: self.on_next())

    def _refresh_list(self):
        self.queue_listbox.delete(0, tk.END)
        tagged_count = 0
        for idx, fp in enumerate(self.session.images, start=1):
            tags = self.session.tags_by_path.get(fp, [])
            if tags:
                tagged_count += 1
            prefix = "✓ " if tags else "• "
            tag_preview = f" [{', '.join('#' + t for t in tags[:2])}]" if tags else ""
            self.queue_listbox.insert(tk.END, f"{prefix}{idx}. {os.path.basename(fp)}{tag_preview}")

        total = len(self.session.images)
        if total > 0:
            self.queue_listbox.selection_clear(0, tk.END)
            self.queue_listbox.selection_set(self.current_index)
            self.queue_listbox.see(self.current_index)
        self.batch_info_lbl.config(text=f"{total} image(s) | {tagged_count} tagged")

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
        if sel:
            self.current_index = sel[0]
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
        # Auto-advance if multiple images and not last image
        if self.current_index < len(self.session.images) - 1:
            self.current_index += 1
        self._refresh_list()
        self._show_current()
        self.tag_entry.focus_set()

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
            self.current_index = 0
            self._refresh_list()
            self._show_current()

    def on_save_and_finish(self):
        pending_raw = self.tag_entry.get().strip()
        if pending_raw and self.session.images:
            self.session.add_tags(self.session.images[self.current_index], pending_raw)
        self.session.save()
        self.confirmed_upload = True
        self.root.destroy()

    def on_cancel(self):
        self.confirmed_upload = False
        self.root.destroy()

    def on_window_close(self):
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
        else:
            self.on_save_and_finish()


def launch_tagger(image_paths=None, is_upload_flow=False):
    """Launch the Hashtag Tagger GUI window. Returns True if user saved/confirmed."""
    pics_dir = resolve_pictures_dir()
    if image_paths is None:
        image_paths = find_unindexed_images(pics_dir) or list_all_images(pics_dir)

    session = TagSession(image_paths)
    root = tk.Tk()
    app = HashtagTaggerApp(root, session, is_upload_flow=is_upload_flow)
    root.mainloop()
    return app.confirmed_upload


def main():
    parser = argparse.ArgumentParser(description="LuminaWall Basic Custom Hashtag Tagger App")
    parser.add_argument("--files", nargs="*", help="Specific image files to tag")
    parser.add_argument("--new-only", action="store_true", help="Only load unindexed/new wallpapers")
    parser.add_argument("--upload-flow", action="store_true", help="Run in pre-upload confirmation mode")
    args = parser.parse_args()

    pics_dir = resolve_pictures_dir()
    if args.files:
        targets = args.files
    elif args.new_only:
        targets = find_unindexed_images(pics_dir)
        if not targets:
            print("No new untagged wallpapers detected.")
            return 0
    else:
        targets = None

    confirmed = launch_tagger(targets, is_upload_flow=args.upload_flow)
    return 0 if confirmed else 1


if __name__ == "__main__":
    sys.exit(main())
