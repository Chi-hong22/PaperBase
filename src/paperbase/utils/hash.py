"""Hash 工具函数"""

import hashlib
from pathlib import Path


def sha256_string(text: str) -> str:
    """计算字符串的 SHA256"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    """计算文件的 SHA256"""
    sha256_hash = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256_hash.update(chunk)
    return sha256_hash.hexdigest()


def normalize_lf(text: str) -> str:
    """Convert CRLF and CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def sha256_text_lf(text: str) -> str:
    """Hash UTF-8 text with LF line endings."""
    return sha256_string(normalize_lf(text))


def sha256_markdown_file(path: Path) -> str:
    """Hash the LF-normalized UTF-8 content of a Markdown file."""
    return sha256_text_lf(path.read_text(encoding="utf-8"))
