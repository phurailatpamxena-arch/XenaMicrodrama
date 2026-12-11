"""Parse uiautomator XML dumps of the KUKU TV app into show cards and show-detail info."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

_BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")

EPISODES_RE = re.compile(r"(\d[\d,]*)\s*\+?\s*(episodes?|eps?\b|ep\b|एपिसोड|பாகங்கள்|எபிசோடு|ఎపిసోడ్|ಎಪಿಸೋಡ್|എപ്പിസോഡ്)", re.I)
VIEWS_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([KMBkmb]|lakh|cr|crore)?\+?\s*(views|plays|watching|watched)?\s*$", re.I)
EP_LABEL_RE = re.compile(r"^\s*(ep|episode)\s*\.?\s*\d+(\s*/\s*\d+)?\s*$", re.I)
DATE_RE = re.compile(
    r"\b(\d{1,2}\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})\b", re.I
)
BADGE_WORDS = {
    "new", "hot", "trending", "exclusive", "free", "ai", "dubbed", "premium", "vip", "originals", "original",
    "top", "#1", "new episodes", "new episode", "coming soon", "completed", "ongoing", "locked", "unlock",
}
LANGUAGE_NAMES = [
    "Hindi", "Bhojpuri", "Gujarati", "Marathi", "Punjabi", "Haryanvi", "Rajasthani", "Tamil", "Telugu",
    "Kannada", "Malayalam", "Bengali", "Bangla", "Odia", "Assamese", "English", "Spanish", "Portuguese",
    "Korean", "Chinese", "Japanese", "Indonesian", "Thai",
]
LANG_NATIVE = {
    "हिंदी": "Hindi", "हिन्दी": "Hindi", "मराठी": "Marathi", "भोजपुरी": "Bhojpuri", "ગુજરાતી": "Gujarati",
    "தமிழ்": "Tamil", "తెలుగు": "Telugu", "ಕನ್ನಡ": "Kannada", "മലയാളം": "Malayalam", "বাংলা": "Bengali",
    "ਪੰਜਾਬੀ": "Punjabi", "ଓଡ଼ିଆ": "Odia", "Español": "Spanish",
}


@dataclass
class Node:
    text: str
    desc: str
    rid: str
    cls: str
    clickable: bool
    scrollable: bool
    bounds: tuple
    children: list = field(default_factory=list)
    parent: "Node | None" = None

    @property
    def label(self) -> str:
        return (self.text or self.desc or "").strip()

    @property
    def width(self):
        return self.bounds[2] - self.bounds[0]

    @property
    def height(self):
        return self.bounds[3] - self.bounds[1]

    @property
    def center(self):
        return ((self.bounds[0] + self.bounds[2]) // 2, (self.bounds[1] + self.bounds[3]) // 2)

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def labels(self) -> list[str]:
        out = []
        for n in self.walk():
            for s in (n.text, n.desc):
                s = (s or "").strip()
                if s and s not in out:
                    out.append(s)
        return out


def parse(xml: str) -> Node:
    root_el = ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)

    def build(el, parent):
        m = _BOUNDS.match(el.get("bounds", "") or "")
        b = tuple(map(int, m.groups())) if m else (0, 0, 0, 0)
        node = Node(
            text=el.get("text", "") or "",
            desc=el.get("content-desc", "") or "",
            rid=el.get("resource-id", "") or "",
            cls=el.get("class", "") or "",
            clickable=el.get("clickable") == "true",
            scrollable=el.get("scrollable") == "true",
            bounds=b,
            parent=parent,
        )
        for child in el:
            if child.tag == "node":
                node.children.append(build(child, node))
        return node

    root = Node("", "", "", "hierarchy", False, False, (0, 0, 0, 0))
    for child in root_el:
        if child.tag == "node":
            root.children.append(build(child, root))
    if root.children:
        root.bounds = max((c.bounds for c in root.children), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    return root


def screen_signature(root: Node) -> str:
    return "|".join(n.label for n in root.walk() if n.label)[:4000]


def is_badge(s: str) -> bool:
    t = s.strip().lower()
    return (
        t in BADGE_WORDS
        or bool(VIEWS_RE.match(s))
        or bool(EP_LABEL_RE.match(s))
        or bool(EPISODES_RE.fullmatch(s.strip()))
        or bool(re.fullmatch(r"[\d\s.,:%/+#★⭐-]+", s))
        or len(re.sub(r"[\W_]", "", s)) < 2
    )


def _title_from(labels: list[str], stopwords: list[str]) -> str | None:
    for s in labels:
        if is_badge(s) or s.lower().strip() in stopwords:
            continue
        if len(s) > 120:  # descriptions, not titles
            continue
        return re.sub(r"\s+", " ", s).strip()
    return None


def _scroll_ancestor(node: Node) -> Node | None:
    p = node.parent
    while p is not None:
        if p.scrollable:
            return p
        p = p.parent
    return None


def section_heading(root: Node, card: Node, stopwords: list[str]) -> str:
    """Nearest heading text just above the rail/grid the card sits in (e.g. 'Romance', 'Trending in Hindi')."""
    anchor = _scroll_ancestor(card)
    if anchor is None or anchor.height > root.height * 0.6:
        anchor = card
    top = anchor.bounds[1]
    inside_anchor = {id(x) for x in anchor.walk()}
    best, best_bottom = "", -1
    for n in root.walk():
        lab = n.label
        if not lab or len(lab) > 60 or is_badge(lab) or lab.lower() in stopwords:
            continue
        if id(n) in inside_anchor:
            continue
        b = n.bounds
        # horizontally overlapping, sitting just above the rail
        overlaps = b[0] < anchor.bounds[2] and b[2] > anchor.bounds[0]
        if overlaps and b[3] <= top + 5 and b[1] >= top - 260 and b[3] > best_bottom:
            best, best_bottom = lab, b[3]
    return best


def extract_cards(root: Node, stopwords: list[str]) -> list[dict]:
    screen_area = max(1, root.width * root.height)
    candidates = []
    for n in root.walk():
        if not n.clickable or n.width <= 0 or n.height <= 0:
            continue
        if n.width * n.height > 0.6 * screen_area:
            continue
        labels = n.labels()
        title = _title_from(labels, stopwords)
        if not title:
            continue
        candidates.append((n, labels, title))

    cand_nodes = {id(c[0]) for c in candidates}
    cards = []
    for n, labels, title in candidates:
        # skip containers that hold other cards
        if any(id(d) in cand_nodes for d in n.walk() if d is not n):
            continue
        badges = [s for s in labels if s != title and is_badge(s)]
        episodes = None
        for s in labels:
            m = EPISODES_RE.search(s)
            if m:
                episodes = int(m.group(1).replace(",", ""))
                break
        cards.append({
            "title": title,
            "labels": labels,
            "badges": badges,
            "episodes": episodes,
            "section": section_heading(root, n, stopwords),
            "tap": n.center,
            "bounds": n.bounds,
        })
    return cards


def horizontal_rails(root: Node) -> list[Node]:
    rails = [n for n in root.walk() if n.scrollable and n.width > 1.6 * max(1, n.height) and n.height > 80]
    return sorted(rails, key=lambda n: n.bounds[1])


def find_by_text(root: Node, text: str) -> Node | None:
    t = text.strip().lower()
    for n in root.walk():
        if n.label.lower() == t:
            target = n
            while target is not None and not target.clickable:
                target = target.parent
            return target or n
    return None


def extract_detail(root: Node, stopwords: list[str]) -> dict:
    """Pull episode count, language, tags, description and dates from a show's detail / player screen."""
    labels = [l for l in root.labels() if l]
    episodes = None
    for s in labels:
        m = EPISODES_RE.search(s)
        if m:
            n = int(m.group(1).replace(",", ""))
            episodes = max(episodes or 0, n)
    # "EP 1 / 60" style labels
    for s in labels:
        m = re.search(r"\b(?:ep|episode)\s*\d+\s*/\s*(\d+)", s, re.I)
        if m:
            episodes = max(episodes or 0, int(m.group(1)))
    # numbered episode grid buttons (1, 2, 3 ... N)
    nums = [int(s) for s in labels if re.fullmatch(r"\d{1,3}", s.strip())]
    if len(nums) >= 5 and episodes is None:
        episodes = max(nums)

    language = ""
    for s in labels:
        for name in LANGUAGE_NAMES:
            if re.search(rf"\b{name}\b", s, re.I) and len(s) <= 40:
                language = "Bengali" if name == "Bangla" else name
                break
        if not language:
            for native, name in LANG_NATIVE.items():
                if native in s and len(s) <= 40:
                    language = name
                    break
        if language:
            break

    description = max((s for s in labels if len(s) >= 60), key=len, default="")
    tags = []
    for s in labels:
        st = s.strip()
        if 2 <= len(st) <= 28 and not EPISODES_RE.search(st) and not VIEWS_RE.match(st) \
                and st.lower() not in stopwords and not re.fullmatch(r"[\d\s.,:/+#-]+", st):
            tags.append(st)
    dates = [m.group(0) for s in labels for m in DATE_RE.finditer(s)]
    return {
        "episodes": episodes,
        "language": language,
        "description": description,
        "tags": tags[:40],
        "dates": dates[:5],
        "all_text": " | ".join(labels)[:3000],
    }
