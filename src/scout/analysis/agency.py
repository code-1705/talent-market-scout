"""Spots recruitment agencies among the companies posting ads.

An agency ad is not a competing employer: it is another recruiter filling a client's job. The brief marks them so a
recruiter can see who the real employers are. Rules only: a known agency name, an agency word in the name, or
the usual agency phrases in the ad text.
"""

from __future__ import annotations

import re

KNOWN = {
    "adecco", "allegis", "aston carter", "harnham", "hays", "hydrogen", "kforce", "manpower", "michael page",
    "page personnel", "randstad", "reed specialist", "robert half", "robert walters", "experis", "hudson",
    "data idols", "nigel frank", "jefferson frank", "frank recruitment", "tek systems", "teksystems", "insight global",
    "cielo", "kelly services", "spencer ogden", "morgan mckinley", "cpl", "sthree", "huxley", "computer futures",
    "progressive recruitment", "goodman masson", "la fosse", "oliver bernard", "venturi", "pontoon",
}
NAME_WORDS = re.compile(r"\b(recruit\w*|staffing|resourcing|personnel|headhunt\w*|talent (?:solutions|partners)|search (?:partners|group)|hiring solutions|employment (?:agency|services)|hyrhub)\b", re.I)
AD_PHRASES = re.compile(r"\b(on behalf of (?:our|my|a) client|our client(?: is|,| are)|my client(?: is|,| are)|we are recruiting for|client of ours|our (?:valued|leading) client)\b", re.I)


def is_agency(company: str | None, description: str = "") -> bool:
    name = (company or "").lower().strip()
    if not name:
        return False
    if any(k in name for k in KNOWN) or NAME_WORDS.search(name):
        return True
    return bool(AD_PHRASES.search(description or ""))
