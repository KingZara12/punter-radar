"""Read public Telegram channels through the no-login web preview (t.me/s/<name>)."""
import re
from dataclasses import dataclass, field
from bs4 import BeautifulSoup
from . import http
from .timeutil import iso

USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")
LINK_RE = re.compile(r"(?:https?://)?(?:t\.me|telegram\.me)/(?:s/)?([A-Za-z][A-Za-z0-9_]{3,31})(?![A-Za-z0-9_])")
MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z][A-Za-z0-9_]{3,31})\b")
NOT_CHANNELS = {"joinchat", "share", "addstickers", "proxy", "iv", "s", "c", "setlanguage",
                "addtheme", "login", "contact", "telegram", "durov", "botfather"}


@dataclass
class Post:
    post_id: int
    posted_at: str
    text: str
    forwarded_from: str | None = None


@dataclass
class ChannelPage:
    username: str
    title: str = ""
    description: str = ""
    members: int = 0
    posts: list[Post] = field(default_factory=list)
    linked_usernames: set[str] = field(default_factory=set)
    exists: bool = True
    is_public_channel: bool = True


def _members(text: str) -> int:
    t = text.strip().lower().replace(" ", "").replace(",", "")
    m = re.match(r"([\d.]+)([km]?)", t)
    if not m:
        return 0
    n = float(m.group(1))
    return int(n * {"k": 1_000, "m": 1_000_000}.get(m.group(2), 1))


def extract_usernames(text: str) -> set[str]:
    found = set(LINK_RE.findall(text)) | set(MENTION_RE.findall(text))
    return {u.lower() for u in found
            if USERNAME_RE.match(u) and u.lower() not in NOT_CHANNELS and not u.lower().endswith("bot")}


def parse_page(username: str, html: str) -> ChannelPage:
    soup = BeautifulSoup(html, "html.parser")
    page = ChannelPage(username=username.lower())
    title = soup.select_one(".tgme_channel_info_header_title")
    if not title:
        # Not a channel preview: private, a user, a bot, or doesn't exist
        page.exists = bool(soup.select_one(".tgme_page_title"))
        page.is_public_channel = False
        return page
    page.title = title.get_text(" ", strip=True)
    desc = soup.select_one(".tgme_channel_info_description")
    page.description = desc.get_text("\n", strip=True) if desc else ""
    for counter in soup.select(".tgme_channel_info_counter"):
        kind = counter.select_one(".counter_type")
        if kind and "subscriber" in kind.get_text().lower():
            page.members = _members(counter.select_one(".counter_value").get_text())

    for msg in soup.select(".tgme_widget_message[data-post]"):
        try:
            post_id = int(msg["data-post"].split("/")[-1])
        except ValueError:
            continue
        t = msg.select_one(".tgme_widget_message_date time")
        body = msg.select_one(".tgme_widget_message_text")
        text = body.get_text("\n", strip=True) if body else ""
        fwd = msg.select_one("a.tgme_widget_message_forwarded_from_name")
        fwd_user = None
        if fwd and fwd.get("href"):
            m = LINK_RE.search(fwd["href"])
            fwd_user = m.group(1).lower() if m else None
        page.posts.append(Post(post_id, iso(t["datetime"]) if t else "", text, fwd_user))
        # links inside the post (anchor hrefs + raw text)
        hrefs = " ".join(a.get("href", "") for a in (body.select("a") if body else []))
        page.linked_usernames |= extract_usernames(text + " " + hrefs)
        if fwd_user:
            page.linked_usernames.add(fwd_user)
    page.linked_usernames |= extract_usernames(page.description)
    page.linked_usernames.discard(page.username)
    return page


def fetch(username: str, pages: int = 1) -> ChannelPage | None:
    """Fetch the latest `pages` pages (~20 posts each) of a public channel."""
    html = http.get(f"https://t.me/s/{username}")
    if html is None:
        return None
    page = parse_page(username, html)
    before = min((p.post_id for p in page.posts), default=None)
    for _ in range(pages - 1):
        if not before or before <= 1:
            break
        html = http.get(f"https://t.me/s/{username}?before={before}")
        if not html:
            break
        older = parse_page(username, html)
        if not older.posts:
            break
        page.posts.extend(older.posts)
        page.linked_usernames |= older.linked_usernames
        before = min(p.post_id for p in older.posts)
    return page
