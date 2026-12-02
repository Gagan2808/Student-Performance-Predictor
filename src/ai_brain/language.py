"""Detect whether a message is Hindi (Devanagari), Hinglish (Hindi in Roman letters) or English."""

from __future__ import annotations

import re

LANGUAGES = {"en": "English", "hi": "Hindi", "hinglish": "Hinglish"}

# Common Hindi words written in Roman letters. Short or ambiguous English words ("to", "me", "is") are left out.
# fmt: off
HINGLISH_WORDS = {
    "hai", "hain", "hoon", "hu", "kya", "kyaa", "kyu", "kyun", "kyon", "kaise", "kaisa", "kaisi", "kab", "kahan",
    "kitna", "kitne", "kitni", "nahi", "nahin", "nhi", "mujhe", "mujhko", "mera", "meri", "mere", "tum", "tumhara",
    "aap", "aapka", "aapki", "apna", "apni", "batao", "bataiye", "bata", "samjhao", "samjha", "samajh", "karo",
    "karna", "karu", "karoon", "kar", "raha", "rahi", "rahe", "tha", "thi", "the", "acha", "accha", "achha",
    "theek", "thik", "yaar", "bhai", "padhai", "padhna", "padh", "pehle", "baad", "abhi", "kuch", "bahut",
    "zyada", "jyada", "kam", "chahiye", "sakta", "sakti", "sakte", "matlab", "lekin", "aur", "ya", "phir",
    "isliye", "kyunki", "wala", "wali", "wale", "kaun", "kaunsa", "konsa", "haan", "ji", "dost", "sab", "koi",
    "ek", "do", "teen", "din", "raat", "subah", "shaam", "ghanta", "ghante", "exam", "marks",
}
# fmt: on
# "exam"/"marks"/"do"/"the" alone are English too, so they only count next to clearly Hindi words.
AMBIGUOUS = {"exam", "marks", "do", "the", "ya", "kar", "hu", "ji", "ek", "kam", "koi", "sab", "din"}

DEVANAGARI = re.compile(r"[\u0900-\u097F]")  # the Devanagari Unicode block
LATIN_WORD = re.compile(r"[A-Za-z]+")


def detect_language(text: str) -> str:
    """Return "hi", "hinglish" or "en". Mixed Devanagari text counts as Hindi."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    devanagari = len(DEVANAGARI.findall(text))
    if devanagari / len(letters) >= 0.3:
        return "hi"
    words = [w.lower() for w in LATIN_WORD.findall(text)]
    strong = sum(1 for w in words if w in HINGLISH_WORDS and w not in AMBIGUOUS)
    if strong >= 2 or (strong >= 1 and len(words) <= 4):
        return "hinglish"
    return "en"


def reply_instruction(language: str) -> str:
    return {
        "hi": "The student wrote in Hindi. Reply in clear, simple Hindi using Devanagari script.",
        "hinglish": (
            "The student wrote in Hinglish (Hindi in Roman letters mixed with English). Reply in natural Hinglish "
            "in Roman letters, the way Indian students chat, not in Devanagari."
        ),
        "en": "Reply in clear, simple English.",
    }[language]
