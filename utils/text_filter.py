"""This is used to help filter certain phrases and chunks of text out of the subtitles/transcript.
I got this idea when I noticed Whisper hallucinating speaker labels from COTEN radio,and sometimes
in the middle of a sentence. So we're passing the text through a filter before putting it in the subs.

I lowk took this idea and made the filter with Gemini I'm not learning complex re syntax rn

I was originally gonna just run some banned phrases but this is a bit more robust"""


import re

banned_names = ["樋口", "深井", "ヤンヤン", "ひろゆき"]
names_pattern = "|".join(re.escape(n) for n in banned_names)

# Pass 1: Strip from the very front of the line
FRONT_PATTERN = re.compile(rf"^\s*(?:(?:{names_pattern})[:：・\s]*)+")

# Pass 2: Strip inline speaker tags (e.g., " ...ペールダスクが出てて 樋口 そうですよね")
# Looks for whitespace/boundary, the name, and a trailing space or colon
INLINE_PATTERN = re.compile(rf"(?<=\s)(?:{names_pattern})[:：\s]+")

def filter_text(text: str) -> str:
    clean = text.strip()
    # 1. Kill line-start headers
    clean = FRONT_PATTERN.sub("", clean)
    # 2. Kill inline tags inside multi-turn lines
    clean = INLINE_PATTERN.sub("", clean)
    # Clean up double spaces left behind
    return " ".join(clean.split())