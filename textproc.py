"""Subtitle reading: image cleanup, OCR and change detection. No GStreamer here."""
import difflib
import re
import subprocess

import cv2
import numpy as np


def text_mask(gray, threshold=200):
    """Keep bright, letter-sized blobs; returns 0/255 mask."""
    _, mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    h, w = gray.shape
    keep = np.zeros(n, np.uint8)
    for i in range(1, n):
        bw, bh, area = stats[i, 2], stats[i, 3], stats[i, 4]
        if area >= 4 and 2 <= bh <= h * 0.4 and bw <= w * 0.12:
            keep[i] = 255
    return keep[labels]


def has_text(mask):
    return cv2.countNonZero(mask) > mask.size * 0.002


def changed(a, b):
    """True when two masks differ by more than 12% of their ink."""
    if a is None or b is None:
        return True
    ink = max(cv2.countNonZero(a), cv2.countNonZero(b), 1)
    return cv2.countNonZero(cv2.absdiff(a, b)) / ink > 0.12


def ocr(mask, scale=1.5):
    img = cv2.resize(255 - mask, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    img = cv2.copyMakeBorder(img, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    png = cv2.imencode(".png", img)[1].tobytes()
    out = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
        input=png, capture_output=True, timeout=10, check=True,
    ).stdout.decode("utf-8", "replace")
    return clean(confident(out))


def confident(tsv):
    """Text from tesseract's table, or '' when it is mostly guessing (menus, scenery)."""
    words = []
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[11].strip():
            words.append((float(c[10]), c[11].strip()))
    total = sum(len(w) for _, w in words)
    if not total or sum(p * len(w) for p, w in words) / total < 70:
        return ""
    return " ".join(w for p, w in words if p >= 30)


def clean(text):
    text = re.sub(r"[^A-Za-z0-9 .,!?'\":;$%&()\-\n]", " ", text.replace("’", "'").replace("|", "I"))
    text = re.sub(r"\s+", " ", text).strip()
    words = re.findall(r"[A-Za-z']{2,}", text)
    letters = sum(c.isalpha() for c in text)
    if not words or letters < 0.6 * len(text.replace(" ", "")):
        return ""
    return text


def same(a, b):
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() > 0.9
