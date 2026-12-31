"""Lightweight English / Bangla (bn) translation helper for nfile."""
from __future__ import annotations

import locale
import os
from typing import Dict

_LANG = "en"

_BN: Dict[str, str] = {
    "Favorites": "প্রিয়",
    "FAVORITES": "প্রিয়",
    "Bookmarks": "বুকমার্ক",
    "BOOKMARKS": "বুকমার্ক",
    "Devices": "ডিভাইস",
    "DEVICES": "ডিভাইস",
    "Network": "নেটওয়ার্ক",
    "NETWORK": "নেটওয়ার্ক",
    "Tags": "ট্যাগ",
    "TAGS": "ট্যাগ",
    "Home": "হোম",
    "Desktop": "ডেস্কটপ",
    "Documents": "ডকুমেন্টস",
    "Downloads": "ডাউনলোডস",
    "Pictures": "ছবি",
    "Videos": "ভিডিও",
    "Music": "মিউজিক",
    "Trash": "ট্র্যাশ",
    "File System": "ফাইল সিস্টেম",
    "Connect to Server…": "সার্ভারে সংযুক্ত হন…",
    "New": "নতুন",
    "Sort": "সাজান",
    "View": "ভিউ",
    "Preview": "প্রিভিউ",
    "Open": "খুলুন",
    "Open With…": "অন্য অ্যাপ দিয়ে খুলুন…",
    "Open in New Tab": "নতুন ট্যাবে খুলুন",
    "Open in New Window": "নতুন উইন্ডোতে খুলুন",
    "Open in Other Pane": "অন্য প্যানে খুলুন",
    "Cut": "কাট",
    "Copy": "কপি",
    "Paste": "পেস্ট",
    "Duplicate": "ডুপ্লিকেট",
    "Rename…  (F2)": "নাম পরিবর্তন…  (F2)",
    "Move to Trash  (Del)": "ট্র্যাশে পাঠান  (Del)",
    "Delete Permanently": "স্থায়ীভাবে মুছে ফেলুন",
    "Empty Trash": "ট্র্যাশ খালি করুন",
    "Restore": "পুনরুদ্ধার",
    "Copy Path": "পাথ কপি",
    "Properties…  (Alt+Enter)": "প্রোপার্টিজ…  (Alt+Enter)",
    "Preferences…": "পছন্দসমূহ…",
    "Search": "খুঁজুন",
    "This Folder Is Empty": "এই ফোল্ডারটি খালি",
    "No Matching Files": "কোনো মিল পাওয়া যায়নি",
    "Trash Is Empty": "ট্র্যাশ খালি",
    "Close": "বন্ধ করুন",
    "Cancel": "বাতিল",
    "Set as Default": "ডিফল্ট সেট করুন",
    "Open Now": "এখনই খুলুন",
    "General": "সাধারণ",
    "Open With": "খোলার অ্যাপ",
    "Permissions": "অনুমতি",
    "Checksums": "চেকসাম",
    "Appearance": "চেহারা",
    "Behavior": "আচরণ",
    "Language": "ভাষা",
    "Detach to New Window": "নতুন উইন্ডোতে আলাদা করুন",
    "Duplicate Tab": "ট্যাব ডুপ্লিকেট করুন",
    "Close Tab": "ট্যাব বন্ধ করুন",
    "Close Other Tabs": "অন্য ট্যাবগুলো বন্ধ করুন",
    "Clear Tag": "ট্যাগ মুছুন",
    "Red": "লাল",
    "Orange": "কমলা",
    "Yellow": "হলুদ",
    "Green": "সবুজ",
    "Blue": "নীল",
    "Purple": "বেগুনি",
    "Gray": "ধূসর",
}


def detect_system_lang() -> str:
    env = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    if not env:
        try:
            env = locale.getdefaultlocale()[0] or ""
        except Exception:
            env = ""
    return "bn" if env.lower().startswith("bn") else "en"


def set_language(lang: str) -> None:
    global _LANG
    if lang == "auto":
        _LANG = detect_system_lang()
    elif lang in ("en", "bn"):
        _LANG = lang
    else:
        _LANG = "en"


def get_language() -> str:
    return _LANG


def tr(text: str) -> str:
    if _LANG == "bn":
        return _BN.get(text, text)
    return text
