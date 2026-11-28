import os
import sanitize_and_tag

def build_index():
    """Delegates to authoritative sanitization, tagging, and thumbnail generation."""
    sanitize_and_tag.run_sanitization_and_tagging()

if __name__ == '__main__':
    build_index()
