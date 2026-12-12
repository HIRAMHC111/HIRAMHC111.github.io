#!/usr/bin/env python3
"""
Local static preview builder for luost26/academic-homepage (no Ruby/Jekyll required).
Reads _data/*.yml, _news/*.md, and _showcase/**/*.md and renders static HTML into _site/
using relative asset paths so _site/index.html can be opened directly by double-clicking.
"""

from __future__ import annotations

import datetime
import html
import os
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE_DIR = ROOT / "_site"


def parse_simple_yaml(text: str) -> dict:
    """Try PyYAML first; fall back to a lightweight parser if PyYAML isn't installed."""
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text) or {}
    except ImportError:
        pass

    # Minimal YAML parser covering mappings, lists of mappings, and >- folded scalars
    lines = text.splitlines()
    result: dict = {}
    i = 0

    def strip_comment(val: str) -> str:
        in_single = False
        in_double = False
        for idx, ch in enumerate(val):
            if ch == "'" and not in_double:
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            elif ch == "#" and not in_single and not in_double:
                if idx == 0 or val[idx - 1].isspace():
                    return val[:idx].strip()
        return val.strip()

    def unquote(val: str):
        v = strip_comment(val)
        if v in ("true", "True"):
            return True
        if v in ("false", "False"):
            return False
        if re.fullmatch(r"-?\d+", v):
            return int(v)
        if (len(v) >= 2) and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
            return v[1:-1]
        return v

    def read_block(start_idx: int, parent_indent: int) -> tuple[str, int]:
        buf = []
        idx = start_idx
        while idx < len(lines):
            raw = lines[idx]
            if not raw.strip():
                buf.append("")
                idx += 1
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if indent <= parent_indent:
                break
            buf.append(raw.strip())
            idx += 1
        return "\n".join(buf).strip(), idx

    current_list = None
    current_dict = None
    current_map_key = None

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue

        indent = len(raw) - len(raw.lstrip(" "))

        if indent == 0:
            current_list = None
            current_dict = None
            current_map_key = None
            if ":" in stripped:
                k, rest = stripped.split(":", 1)
                k = k.strip()
                rest = rest.strip()
                if rest in (">-", ">", "|", "|-"):
                    val, i = read_block(i + 1, 0)
                    result[k] = val
                    continue
                elif rest == "":
                    # Peek next non-empty line to see if list or dict
                    j = i + 1
                    while j < len(lines) and (not lines[j].strip() or lines[j].strip().startswith("#")):
                        j += 1
                    if j < len(lines) and lines[j].lstrip(" ").startswith("- "):
                        result[k] = []
                        current_list = result[k]
                    else:
                        result[k] = {}
                        current_dict = result[k]
                        current_map_key = k
                else:
                    result[k] = unquote(rest)
        else:
            if stripped.startswith("- "):
                if current_list is None:
                    i += 1
                    continue
                item_str = stripped[2:].strip()
                if ":" in item_str:
                    k, rest = item_str.split(":", 1)
                    k = k.strip()
                    rest = rest.strip()
                    obj = {}
                    if rest in (">-", ">", "|", "|-"):
                        val, i = read_block(i + 1, indent)
                        obj[k] = val
                        current_list.append(obj)
                        continue
                    else:
                        obj[k] = unquote(rest)
                    current_list.append(obj)
                else:
                    current_list.append(unquote(item_str))
            elif ":" in stripped:
                k, rest = stripped.split(":", 1)
                k = k.strip()
                rest = rest.strip()
                if current_list is not None and current_list and isinstance(current_list[-1], dict):
                    if rest in (">-", ">", "|", "|-"):
                        val, i = read_block(i + 1, indent)
                        current_list[-1][k] = val
                        continue
                    else:
                        current_list[-1][k] = unquote(rest)
                elif current_dict is not None:
                    if rest in (">-", ">", "|", "|-"):
                        val, i = read_block(i + 1, indent)
                        current_dict[k] = val
                        continue
                    else:
                        current_dict[k] = unquote(rest)
        i += 1

    return result


def parse_front_matter(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    return parse_simple_yaml(m.group(1)), m.group(2)


def rel_asset(path_str: str) -> str:
    if not path_str:
        return ""
    if path_str.startswith(("http://", "https://", "//")):
        return path_str
    return "./" + path_str.lstrip("/")


def parse_date(val) -> datetime.datetime:
    if isinstance(val, datetime.datetime):
        return val.replace(tzinfo=None)
    if isinstance(val, datetime.date):
        return datetime.datetime(val.year, val.month, val.day)
    s = str(val or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:\s+(\d{2}):(\d{2}):(\d{2}))?", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4) or 0)
        mm = int(m.group(5) or 0)
        ss = int(m.group(6) or 0)
        return datetime.datetime(y, mo, d, hh, mm, ss)
    return datetime.datetime(2000, 1, 1)


def render_shell(
    title: str,
    navbar_title: str,
    profile: dict,
    display: dict,
    nav_pages: list,
    main_html: str,
    container_class: str = "container-lg",
) -> str:
    navbar_name = html.escape(str(profile.get("navbar_name", profile.get("primary_name", ""))))
    nav_items = []
    for item in nav_pages:
        name = str(item.get("name", ""))
        url = str(item.get("url", "/"))
        if url in ("/", "/index.html"):
            href = "./index.html"
        elif url == "/showcase":
            href = "./showcase.html"
        else:
            href = "." + url + ".html"
        active = "active" if name == navbar_title else ""
        nav_items.append(
            f'<li class="nav-item {active}"><a class="nav-link" href="{href}">{html.escape(name)}</a></li>'
        )
    nav_html = "\n                ".join(nav_items)
    footer_text = display.get("footer_text", "")
    updated = datetime.datetime.now().strftime("%b %Y")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<!-- Template: https://github.com/luost26/academic-homepage (Local Preview Build) -->
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1, shrink-to-fit=no">
    <title>{html.escape(title)} - {navbar_name}</title>

    <!-- Stylesheets -->
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/twitter-bootstrap/4.6.0/css/bootstrap.min.css" crossorigin="anonymous" />
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css" crossorigin="anonymous">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/academicons/1.9.1/css/academicons.min.css" crossorigin="anonymous" />
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Lato:ital,wght@0,300;0,400;0,700;0,900;1,300;1,400;1,700;1,900&family=Noto+Sans+SC:wght@400;500;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="./assets/css/global.css">
    <style>
      body {{ font-family: "Lato", "Noto Sans SC", "Microsoft YaHei", sans-serif; }}
    </style>
</head>
<body class="bg-light d-flex flex-column min-vh-100">
    <nav class="navbar navbar-expand-sm navbar-light fixed-top mb-5 shadow-sm">
        <div class="{container_class}">
            <a class="navbar-brand" href="./index.html"><strong>{navbar_name}</strong></a>
            <button class="navbar-toggler" style="font-size: 1em; padding: 0.5em;" type="button" data-toggle="collapse" data-target="#navbarResponsive" aria-controls="navbarResponsive" aria-expanded="false" aria-label="Toggle navigation">
                <i class="fas fa-bars"></i> Menu
            </button>
            <div class="collapse navbar-collapse" id="navbarResponsive">
                <ul class="navbar-nav ml-auto">
                {nav_html}
                </ul>
            </div>
        </div>
    </nav>

    <main class="flex-grow-1 flex-shrink-0 {container_class}">
        {main_html}
    </main>

    <footer class="footer flex-shrink-0 border-top py-2 mt-5 bg-white small">
        <div class="{container_class}">
            <div class="row my-3">
                <div class="col-6">
                    <div class="text-muted"><i>Last updated: {updated}</i></div>
                </div>
                <div class="col-6">
                    <div class="text-right text-muted">{footer_text}</div>
                </div>
            </div>
        </div>
    </footer>

    <script src="https://cdnjs.cloudflare.com/ajax/libs/jquery/3.5.1/jquery.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/popper.js/1.14.7/umd/popper.min.js" crossorigin="anonymous"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/twitter-bootstrap/4.6.0/js/bootstrap.min.js" crossorigin="anonymous"></script>
    <script src="https://unpkg.com/masonry-layout@4/dist/masonry.pkgd.min.js"></script>
    <script src="https://unpkg.com/imagesloaded@5/imagesloaded.pkgd.min.js"></script>
    <script src="./assets/js/common.js"></script>
</body>
</html>
"""


def build_home_html(profile: dict, display: dict, news_items: list[dict]) -> str:
    portrait = rel_asset(str(profile.get("portrait_url", "")))
    caption = html.escape(str(profile.get("portrait_caption", "")))
    primary_name = html.escape(str(profile.get("primary_name", "")))
    secondary_name = html.escape(str(profile.get("secondary_name", "")))
    sec_html = (
        f'<div class="small text-muted font-weight-normal mt-1" style="font-size: 0.72em;">{secondary_name}</div>'
        if secondary_name
        else ""
    )
    positions_html = "<br/>".join(
        html.escape(str(p.get("name", ""))) for p in (profile.get("positions") or [])
    )
    email = str(profile.get("email", ""))
    email_display = html.escape(email.replace("@", "(at)"))

    socials = []
    if profile.get("gscholar"):
        gs = str(profile["gscholar"])
        gs_url = gs if "scholar.google" in gs else f"https://scholar.google.com/citations?user={gs}"
        socials.append(f'<a class="px-1 no-break" target="_blank" href="{html.escape(gs_url)}"><i class="fab fa-google-scholar"></i></a>')
    if profile.get("github"):
        gh = html.escape(str(profile["github"]))
        socials.append(f'<a class="px-1 no-break" target="_blank" href="https://github.com/{gh}"><i class="fab fa-github"></i></a>')
    if profile.get("twitter"):
        tw = html.escape(str(profile["twitter"]))
        socials.append(f'<a class="px-1 no-break" target="_blank" href="https://twitter.com/{tw}"><i class="fab fa-twitter"></i></a>')
    if profile.get("linkedin"):
        li = html.escape(str(profile["linkedin"]))
        socials.append(f'<a class="px-1 no-break" target="_blank" href="https://www.linkedin.com/in/{li}"><i class="fab fa-linkedin"></i></a>')
    if profile.get("orcid"):
        oc = html.escape(str(profile["orcid"]))
        socials.append(f'<a class="px-1 no-break" target="_blank" href="https://orcid.org/{oc}"><i class="fab fa-orcid"></i></a>')

    portrait_block = ""
    if portrait:
        portrait_block = f"""
        <div class="figure d-none d-md-block">
            <img src="{portrait}" class="figure-img img-fluid rounded" data-toggle="tooltip" data-placement="top" title="{caption}" alt="{primary_name}">
        </div>
        <div class="mb-3 d-md-none text-center">
            <img src="{portrait}" class="rounded" style="max-width: 55%;" alt="{primary_name}">
        </div>"""

    mini_card = f"""
    <div class="row sticky-top" style="top: 80px">
        <div class="col">
            <div class="card border-0 shadow-sm bg-white">
                <div class="card-body px-4 pt-4 pb-3">
                    <div class="row"><div class="col">{portrait_block}</div></div>
                    <div class="row"><div class="col text-center h4 mb-1">{primary_name}{sec_html}</div></div>
                    <div class="row small"><div class="col text-center text-secondary mt-1">{positions_html}</div></div>
                    <div class="row small mt-2"><div class="col text-center"><a class="email-text" href="mailto:{html.escape(email)}">{email_display}</a></div></div>
                    <div class="row pt-2"><div class="col text-center h4">{"".join(socials)}</div></div>
                </div>
            </div>
        </div>
    </div>"""

    bio_card = f"""
    <div class="mt-3 d-md-none"></div>
    <div class="row">
        <div class="col">
            <div class="card border-0 shadow-sm bg-white">
                <div class="card-body p-4">
                    <div class="row px-3 pt-2"><div class="col h3">About Me</div></div>
                    <div class="row p-3">
                        <div class="col">
                            <div class="text-profile-bio mt-0">{profile.get("short_bio", "")}</div>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    </div>"""

    # Education & Awards Card
    edu_items = []
    for item in profile.get("education") or []:
        logo = rel_asset(str(item.get("logo", "")))
        logo_img = f'<img src="{logo}" alt="{html.escape(str(item.get("name","")))}" style="width: 22px;" class="mr-2 mt-1">' if logo else ""
        dept = f'<div class="small text-muted">{html.escape(str(item.get("dept","")))}</div>' if item.get("dept") else ""
        edu_items.append(f"""
        <li class="media mb-2">
            {logo_img}
            <div class="media-body">
                <div>{html.escape(str(item.get("name", "")))}</div>
                {dept}
                <div class="small d-flex">
                    <div>{item.get("position", "")}</div>
                    <div class="mt-auto ml-auto no-break"><em>{html.escape(str(item.get("date", "")))}</em></div>
                </div>
            </div>
        </li>""")

    award_items = []
    for item in profile.get("awards") or []:
        award_items.append(f"""
        <li class="mb-1">
            <div class="d-flex">
                <div>{html.escape(str(item.get("name", "")))}</div>
                <div class="ml-auto mt-auto pl-2 no-break"><em>{html.escape(str(item.get("date", "")))}</em></div>
            </div>
        </li>""")

    exp_card = ""
    hp = display.get("homepage") or {}
    if hp.get("show_experience", True):
        exp_card = f"""
        <div class="row mt-3">
            <div class="col">
                <div class="card border-0 shadow-sm bg-white">
                    <div class="card-body p-4">
                        <div class="row">
                            <div class="col-lg-6 mb-3 mb-lg-0">
                                <div class="mx-2 my-1">
                                    <h6>Education</h6>
                                    <ul class="list-unstyled mb-1">{"".join(edu_items)}</ul>
                                </div>
                            </div>
                            <div class="col-lg-6">
                                <div class="mx-2 my-1">
                                    <h6>Honors &amp; Awards</h6>
                                    <ul class="list small pl-3 mb-1">{"".join(award_items)}</ul>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </div>"""

    # News Card
    news_card = ""
    if hp.get("show_news", True) and news_items:
        limit = int(hp.get("num_news", 6))
        sliced = sorted(news_items, key=lambda x: x["dt"], reverse=True)[:limit]
        grouped: dict[str, list[dict]] = {}
        for n in sliced:
            y = str(n["dt"].year)
            grouped.setdefault(y, []).append(n)

        year_blocks = []
        for idx, (y, items) in enumerate(grouped.items()):
            border = "border-top border-gray" if idx > 0 else ""
            rows = []
            for it in items:
                dt_str = it["dt"].strftime("%b %d")
                rows.append(
                    f'<div class="my-1 d-flex"><div>{it["title"]}</div><div class="ml-auto mt-auto pl-2 text-muted no-break"><i>{dt_str}</i></div></div>'
                )
            year_blocks.append(
                f'<div class="media py-1 {border}"><div class="mr-3 text-muted my-1">{y}</div><div class="media-body">{"".join(rows)}</div></div>'
            )

        news_card = f"""
        <div class="my-3 bg-white shadow-sm rounded-xl">
            <h6 class="p-3 mb-0 border-bottom border-gray"><i class="fas fa-rss"></i> News</h6>
            <div class="px-3 pb-2 small">{"".join(year_blocks)}</div>
        </div>"""

    return f"""
    <div class="row">
        <div class="col-lg-3 col-md-4">{mini_card}</div>
        <div class="col-lg-9 col-md-8">
            {bio_card}
            {exp_card}
            {news_card}
        </div>
    </div>"""


def build_showcase_html(showcase_items: list[dict]) -> str:
    visible = [it for it in showcase_items if it.get("show", True)]
    visible.sort(key=lambda x: x["dt"], reverse=True)
    grouped: dict[str, list[dict]] = {}
    for it in visible:
        g = str(it.get("group") or "Showcase")
        grouped.setdefault(g, []).append(it)

    sections = []
    for gname, items in grouped.items():
        cards = []
        for it in items:
            w = min(int(it.get("width", 4)), 12)
            body = re.sub(
                r"\{\{\s*['\"]([^'\"]+)['\"]\s*\|\s*relative_url\s*\}\}",
                lambda m: rel_asset(m.group(1)),
                it["content"],
            )
            cls = it.get("class") or "card border-0 shadow-sm bg-white"
            cards.append(
                f'<div class="p-2 col-md-{w} col-sm-6 col-12"><div class="{cls} h-100">{body}</div></div>'
            )
        sections.append(
            f'<h2 class="h3 mb-3 mt-2">{html.escape(gname)}</h2><div class="row mb-4">{"".join(cards)}</div>'
        )
    return "\n".join(sections)


def main() -> None:
    profile = parse_simple_yaml((ROOT / "_data" / "profile.yml").read_text(encoding="utf-8"))
    display = parse_simple_yaml((ROOT / "_data" / "display.yml").read_text(encoding="utf-8"))
    nav = parse_simple_yaml((ROOT / "_data" / "navigation.yml").read_text(encoding="utf-8"))
    nav_pages = nav.get("pages") or []

    news_items = []
    news_dir = ROOT / "_news"
    if news_dir.exists():
        for p in news_dir.glob("*.md"):
            fm, _ = parse_front_matter(p)
            if fm.get("title"):
                news_items.append({"title": fm["title"], "dt": parse_date(fm.get("date"))})

    showcase_items = []
    sc_dir = ROOT / "_showcase"
    if sc_dir.exists():
        for p in sc_dir.rglob("*.md"):
            fm, body = parse_front_matter(p)
            fm["content"] = body
            fm["dt"] = parse_date(fm.get("date"))
            showcase_items.append(fm)

    if SITE_DIR.exists():
        shutil.rmtree(SITE_DIR)
    SITE_DIR.mkdir(parents=True)
    shutil.copytree(ROOT / "assets", SITE_DIR / "assets")

    home_main = build_home_html(profile, display, news_items)
    home_page = render_shell("Homepage", "Home", profile, display, nav_pages, home_main, "container-lg")
    (SITE_DIR / "index.html").write_text(home_page, encoding="utf-8")

    sc_main = build_showcase_html(showcase_items)
    sc_page = render_shell("Showcase", "Showcase", profile, display, nav_pages, sc_main, "container-xl")
    (SITE_DIR / "showcase.html").write_text(sc_page, encoding="utf-8")

    print(f"Built local preview successfully -> {SITE_DIR / 'index.html'}")


if __name__ == "__main__":
    main()
