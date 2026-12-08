#!/usr/bin/env python3
"""Fail publication when NIGHT SIGNAL is stale or structurally incomplete."""

from __future__ import annotations

import re
import sys
import json
import difflib
import html as html_lib
from html.parser import HTMLParser
from urllib.parse import unquote
from datetime import datetime
from pathlib import Path

from coverage_audit import load_contract, max_adopted_source_age_days
import night_signal_state as state_contract
import night_signal_primary_table_audit as primary_tables


ROOT = Path(__file__).resolve().parents[1]
SITE_ROOT = ROOT / "site"
STATE_ROOT = ROOT / "state"
COVERAGE_CONTRACT = load_contract()
MIN_CHANGED_CARDS_VS_PREVIOUS = int(COVERAGE_CONTRACT.get("minimum_changed_cards_vs_previous_issue", 1))
MAX_UNCHANGED_CARD_RATIO_VS_PREVIOUS = 0.70
MAX_ISSUE_SIMILARITY_VS_PREVIOUS = 0.94
MAX_DETAIL_SIMILARITY_VS_PREVIOUS = 0.95
EXPECTED_HERO_TITLE = "NIGHT SIGNAL"
EXPECTED_HERO_CONCEPT_TERMS = ["眠りにつく前に", "世界の輪郭", "次の朝"]
LATEST_THREE_DAY_LABELS = {0: "今日", 1: "昨日", 2: "一昨日"}
ARCHIVED_PREVIOUS_ISSUES = 3
REQUIRED_CATEGORIES = [category["label"] for category in COVERAGE_CONTRACT["categories"]]
REQUIRED_SECTIONS = {
    category["section_id"]: category["label"] for category in COVERAGE_CONTRACT["categories"]
}

MIN_CARDS_PER_SECTION = int(COVERAGE_CONTRACT.get("minimum_published_cards_per_category", 0))

TITLE_POLICY_LEAK_TERMS = [
    "一次で固定",
    "一次資料",
    "一次更新",
    "数字を固定",
    "完了扱い",
    "補助線",
    "採用は一次",
    "採用前",
    "保留に落と",
    "直検索",
    "カバレッジ",
    "品質ゲート",
    "最新採用",
]
PUBLISHER_SUFFIX_RE = state_contract.PUBLISHER_SUFFIX_RE
DOMAIN_RE = state_contract.DOMAIN_RE

DETAIL_POLICY_LEAK_TERMS = TITLE_POLICY_LEAK_TERMS + [
    "今夜やること",
    "今夜のチェックリスト",
    "今夜の運用ルール",
    "機械的",
    "監査メモ",
    "復旧版",
    "当日版が未生成",
]

HEADLINE_ABSTRACT_LEAK_TERMS = state_contract.HEADLINE_ABSTRACT_LEAK_TERMS
PUBLIC_ABSTRACT_FRAMING_TERMS = state_contract.PUBLIC_ABSTRACT_FRAMING_TERMS
HEADLINE_FORBIDDEN_CHARS = state_contract.HEADLINE_FORBIDDEN_CHARS
GENERIC_HEADLINE_STARTS = state_contract.GENERIC_HEADLINE_STARTS
DETAIL_FORBIDDEN_SECTION_HEADINGS = [
    "チェック観点",
    "次の確認",
    "次の予定",
    "読むポイント",
    "今回の要点",
    "一次で押さえる点",
]
DEFAULT_DETAIL_SUMMARY_HEADING = "確認できた事実"
OPTIONAL_DETAIL_SECTION_HEADINGS = ["分析・兆し", "反証・不確実性"]

READER_PROCESS_LEAK_TERMS = [
    "今日の再抽出",
    "今日の更新",
    "本日の更新",
    "本日の修正",
    "前日コピー",
    "日付だけ",
    "主軸に切り替え",
    "本線に更新",
    "差し替え",
    "品質ゲート",
    "監査メモ",
    "作業を書",
    "修正しました",
    "再公開",
    "復旧版",
    "カードを",
    "5/19版では",
    "版では",
    "導線",
    "点検",
    "拾う",
    "一次ソースで",
    "確認して",
    "公式/主要報道",
    "位置づけ",
    "チェックリスト",
    "読むポイント",
    "次の確認",
    "上書きする",
    "混ぜない",
    "落とし込",
    "固定し",
    "確認として",
    "最新採用",
]
READER_PROCESS_LEAK_PATTERNS = [
    (r"作業(?:指示|説明|メモ|語|上|として|を書)", "authoring work wording"),
]

FORBIDDEN_PUBLIC_CONFIRMATION_LAYER_TERMS = [
    "直近3日で追加表示する確認情報はありません",
    "候補題目",
]

PUBLIC_SUMMARY_PROCESS_PATTERNS = [
    (r"(?:採用|掲載|公開)(?:判断|基準|可否|候補)", "selection/publication decision"),
    (r"(?:調査|探索|監視|収集)(?:方法|経路|方針|チャネル|チャンネル)", "research procedure"),
    (r"(?:見る|追う|確認する|収集する)必要がある", "research instruction"),
    (r"(?:本人|スタッフ|公式|SNS|X|Instagram|YouTube).{0,24}(?:毎回|必ず|継続して)(?:見る|確認|追う)", "monitoring instruction"),
    (r"(?:原文確認先|参照経路|参照先).{0,24}(?:併記|揃え|区別)", "source-handling commentary"),
    (r"(?:本項目|本記事).{0,24}(?:区別して掲載|掲載する)", "publication commentary"),
    (r"(?:水準|差分|構成比).{0,24}(?:確認したい|見たい|読むべき)", "reader instruction"),
]


def issue_date_from_args() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1]
    return datetime.now().strftime("%Y-%m-%d")


def fail(message: str) -> None:
    print(f"QUALITY GATE FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


def read(path: Path) -> str:
    if not path.exists():
        fail(f"missing file: {path.relative_to(ROOT)}")
    return path.read_text(encoding="utf-8")


def card_blocks(html: str) -> list[str]:
    return re.findall(r"<article class=\"(?:card|priority-card)[^\"]*\">.*?</article>", html, flags=re.S)


def normal_card_blocks(html: str) -> list[str]:
    return [card for card in card_blocks(html) if "priority-card" not in card]


def card_dates(card: str) -> list[str]:
    # Only visible metadata dates count. Links such as
    # href="2026-05-13/details/..." are publication paths, not item dates.
    return re.findall(r"<span class=\"pill[^\"]*\">(?:今日|昨日|一昨日)?\s*(20\d{2}-\d{2}-\d{2})</span>", card)


def card_title(card: str) -> str:
    match = re.search(r"<h3>(.*?)</h3>", card, flags=re.S)
    if not match:
        return "(no title)"
    text = html_lib.unescape(re.sub(r"<.*?>", "", match.group(1)))
    return re.sub(r"\s+", " ", text).strip()


def card_cluster_key(card: str) -> str:
    text = card_title(card)
    text = re.sub(r"\s+執筆(?:\s+[-–—].*)?$", " ", text)
    text = re.sub(r"\s+[-–—]\s+[^。]{1,120}$", " ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}", " ", text)
    text = re.sub(r"[^\w一-龥ぁ-んァ-ンー%％$]+", " ", text.lower())
    stopwords = {"news", "latest", "update", "updates", "発表", "速報", "ニュース", "最新", "今日", "昨日", "一昨日"}
    tokens = [token for token in text.split() if token and token not in stopwords]
    return " ".join(tokens[:14])


def seen_card_cluster(seen: dict[str, str], key: str) -> str | None:
    if not key:
        return None
    for seen_key, title in seen.items():
        if (
            key == seen_key
            or (len(key) >= 12 and seen_key.startswith(key))
            or (len(seen_key) >= 12 and key.startswith(seen_key))
        ):
            return title
    return None


def card_detail_href(card: str) -> str | None:
    match = re.search(r'href="([^"]*details/([^"#?]+\.html))', card)
    if not match:
        return None
    return match.group(2)


def card_detail_target(issue_date: str, card: str) -> tuple[str, str] | None:
    match = re.search(r'href="([^"]*details/([^"#?]+\.html))', card)
    if not match:
        return None
    href = match.group(1)
    dated = re.search(r'(?:^|\.\./)(20\d{2}-\d{2}-\d{2})/details/', href)
    return (dated.group(1) if dated else issue_date, match.group(2))


def page_titles(html: str) -> list[str]:
    titles = []
    for match in re.finditer(r"<h3>(.*?)</h3>", html, flags=re.S):
        text = html_lib.unescape(re.sub(r"<.*?>", "", match.group(1)))
        titles.append(re.sub(r"\s+", " ", text).strip())
    return titles


def heading_texts(html: str, tags: tuple[str, ...]) -> list[str]:
    tag_pattern = "|".join(tags)
    texts = []
    for match in re.finditer(rf"<({tag_pattern})[^>]*>(.*?)</\1>", html, flags=re.S):
        text = html_lib.unescape(re.sub(r"<.*?>", "", match.group(2)))
        texts.append(re.sub(r"\s+", " ", text).strip())
    return texts


def visible_text(html: str) -> str:
    html = re.sub(r"<script\b.*?</script>", "", html, flags=re.S | re.I)
    html = re.sub(r"<style\b.*?</style>", "", html, flags=re.S | re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"\s+", " ", text).strip()


def normalize_for_similarity(text: str) -> str:
    text = visible_text(text)
    text = re.sub(r"20\d{2}[-/.]\d{2}[-/.]\d{2}", "<date>", text)
    text = re.sub(r"20\d{2}年\d{1,2}月\d{1,2}日", "<date>", text)
    text = re.sub(r"night-brief-web-sample-<date>\.html", "night-brief-web-sample-<date>.html", text)
    text = re.sub(r"\b\d{4,}\b", "<num>", text)
    return text.lower()


def card_signature(card: str) -> str:
    title = card_title(card)
    paragraphs = []
    for match in re.finditer(r"<p[^>]*>(.*?)</p>", card, flags=re.S):
        paragraphs.append(visible_text(match.group(1)))
    return normalize_for_similarity(title + " " + " ".join(paragraphs))


def previous_issue_sample(issue_date: str) -> Path | None:
    candidates = []
    issue_dt = datetime.strptime(issue_date, "%Y-%m-%d").date()
    for path in ROOT.glob("night-brief-web-sample-*.html"):
        match = re.fullmatch(r"night-brief-web-sample-(\d{4}-\d{2}-\d{2})\.html", path.name)
        if not match:
            continue
        candidate_dt = datetime.strptime(match.group(1), "%Y-%m-%d").date()
        if candidate_dt < issue_dt:
            candidates.append((candidate_dt, path))
    if not candidates:
        return None
    return sorted(candidates)[-1][1]


def previous_issue_date(issue_date: str) -> str | None:
    previous_path = previous_issue_sample(issue_date)
    if not previous_path:
        return None
    match = re.fullmatch(r"night-brief-web-sample-(\d{4}-\d{2}-\d{2})\.html", previous_path.name)
    if not match:
        return None
    return match.group(1)


class ReaderChromeTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_body = False
        self.article_depth = 0
        self.ignored_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "body":
            self.in_body = True
        elif tag == "article":
            self.article_depth += 1
        elif tag in {"script", "style"}:
            self.ignored_depth += 1

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "article" and self.article_depth:
            self.article_depth -= 1
        elif tag in {"script", "style"} and self.ignored_depth:
            self.ignored_depth -= 1
        elif tag == "body":
            self.in_body = False

    def handle_data(self, data: str) -> None:
        if self.in_body and not self.article_depth and not self.ignored_depth:
            self.parts.append(data)


def reader_chrome_text(html: str) -> str:
    parser = ReaderChromeTextParser()
    parser.feed(html)
    parser.close()
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def validate_reader_process_language(context: str, html: str) -> None:
    text = reader_chrome_text(html)
    leaks = [term for term in READER_PROCESS_LEAK_TERMS if term in text]
    pattern_leaks = [label for pattern, label in READER_PROCESS_LEAK_PATTERNS if re.search(pattern, text)]
    if leaks or pattern_leaks:
        fail(f"{context} contains production/process wording: " + ", ".join((leaks + pattern_leaks)[:8]))


def validate_no_confirmation_layer(context: str, html: str) -> None:
    text = visible_text(html)
    leaks = [term for term in FORBIDDEN_PUBLIC_CONFIRMATION_LAYER_TERMS if term in text]
    # The bare label belongs to a retired page component, not to ordinary
    # Japanese prose (e.g. 未確認情報). Only exempt prose in the renderer's
    # verified card shapes. Metadata, links, accordions, and page chrome
    # remain subject to the check, as do all more specific legacy markers.
    card_pattern = r'<article class="(?:card|priority-card)(?: [^"]*)?">.*?</article>'
    prose_pattern = r"<(h3|p)(?: [^>]*)?>.*?</\1>"
    def without_card_prose(match: re.Match[str]) -> str:
        def prose(part: re.Match[str]) -> str:
            return part[0] if visible_text(part[0]) == "確認情報" else " "
        return re.sub(prose_pattern, prose, match[0], flags=re.S)

    chrome = visible_text(re.sub(card_pattern, without_card_prose, html, flags=re.S))
    if "確認情報" in chrome:
        leaks.append("確認情報 (page chrome or card label)")
    if leaks:
        fail(f"{context} still exposes deprecated confirmation information: " + ", ".join(leaks))


def validate_public_summary_language(context: str, text: str, issue_date: str) -> None:
    state_violations = state_contract.public_render_copy_violations(
        text,
        kind="summary",
    )
    if state_violations:
        fail(
            f"{context} is not reader-facing public copy: "
            + "; ".join(state_violations)
        )
    japanese_chars = len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", text))
    latin_chars = len(re.findall(r"[A-Za-z]", text))
    if latin_chars >= 24 and japanese_chars < 6:
        fail(f"{context} contains untranslated English public copy")
    if DOMAIN_RE.search(text):
        fail(f"{context} contains publisher/domain name")
    if state_contract.public_summary_has_repeated_punctuation(text):
        fail(f"{context} contains repeated punctuation")
    sentences = [part.strip() for part in re.split(r"(?<=[。！？!?])", text) if part.strip()]
    seen_sentences: set[str] = set()
    for sentence in sentences:
        key = re.sub(r"[、。．.!！?？\s「」『』（）()]", "", sentence).lower()
        if key and key in seen_sentences:
            fail(f"{context} repeats the same sentence")
        seen_sentences.add(key)
    violations = [
        label
        for pattern, label in PUBLIC_SUMMARY_PROCESS_PATTERNS
        if re.search(pattern, text)
    ]
    if violations:
        fail(f"{context} contains editorial/research procedure wording: " + ", ".join(violations))
    abstract_terms = [term for term in PUBLIC_ABSTRACT_FRAMING_TERMS if term in text]
    if abstract_terms:
        fail(f"{context} contains abstract/editorial framing wording: " + ", ".join(abstract_terms[:8]))


def validate_public_title_language(context: str, text: str) -> None:
    if PUBLISHER_SUFFIX_RE.search(text):
        fail(f"{context} contains publisher suffix")
    japanese_chars = len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", text))
    latin_chars = len(re.findall(r"[A-Za-z]", text))
    if latin_chars >= 24 and japanese_chars < 6:
        fail(f"{context} contains untranslated English public copy")
    if DOMAIN_RE.search(text):
        fail(f"{context} contains publisher/domain name")


def detail_summary_heading() -> str:
    heading = COVERAGE_CONTRACT.get("detail_summary_heading", DEFAULT_DETAIL_SUMMARY_HEADING)
    return heading.strip() if isinstance(heading, str) and heading.strip() else DEFAULT_DETAIL_SUMMARY_HEADING


def validate_stable_hero(context: str, html: str, issue_date: str) -> None:
    hero_match = re.search(r'<section class="hero">(.*?)</section>', html, flags=re.S)
    if not hero_match:
        fail(f"{context} missing hero section")
    hero = hero_match.group(1)
    h1_match = re.search(r"<h1>(.*?)</h1>", hero, flags=re.S)
    if not h1_match:
        fail(f"{context} missing hero h1")
    hero_title = visible_text(h1_match.group(1))
    if hero_title != EXPECTED_HERO_TITLE:
        fail(f"{context} hero h1 must be stable concept title '{EXPECTED_HERO_TITLE}', not daily news: {hero_title}")
    hero_text = visible_text(hero)
    missing = [term for term in EXPECTED_HERO_CONCEPT_TERMS if term not in hero_text]
    if missing:
        fail(f"{context} hero concept copy missing terms: " + ", ".join(missing))
    leaked_titles = [
        card_title(card)
        for card in card_blocks(html)
        if card_title(card) and card_title(card) in hero_text
    ]
    if leaked_titles:
        fail(
            f"{context} hero must describe the product concept, not daily cards: "
            + "; ".join(leaked_titles[:4])
        )


def validate_priority_has_no_selection_process(context: str, html: str) -> None:
    match = re.search(
        r'<section class="section" id="priority">(.*?)(?=<section class="section" id=|\Z)',
        html,
        flags=re.S,
    )
    if not match:
        fail(f"{context} missing priority section")
    priority_text = visible_text(match.group(1))
    if "選定理由" in priority_text or "priority-rationale" in match.group(1):
        fail(f"{context} priority section exposes selection rationale")


def validate_daily_delta(issue_date: str, sample_html: str) -> None:
    previous_path = previous_issue_sample(issue_date)
    if not previous_path:
        return
    previous_html = read(previous_path)
    current_cards = [card_signature(card) for card in card_blocks(sample_html)]
    previous_cards = set(card_signature(card) for card in card_blocks(previous_html))
    if not current_cards or not previous_cards:
        return
    unchanged = sum(1 for signature in current_cards if signature in previous_cards)
    changed = len(current_cards) - unchanged
    unchanged_ratio = unchanged / len(current_cards)
    required_changed = min(MIN_CHANGED_CARDS_VS_PREVIOUS, len(current_cards))
    if changed < required_changed or unchanged_ratio > MAX_UNCHANGED_CARD_RATIO_VS_PREVIOUS:
        fail(
            "issue appears copied from previous day: "
            f"changed cards {changed}/{len(current_cards)}, unchanged ratio {unchanged_ratio:.0%} "
            f"against {previous_path.name}"
        )

    current_body = normalize_for_similarity(sample_html)
    previous_body = normalize_for_similarity(previous_html)
    similarity = difflib.SequenceMatcher(None, current_body, previous_body).ratio()
    if similarity > MAX_ISSUE_SIMILARITY_VS_PREVIOUS:
        fail(f"issue body too similar to previous day ({similarity:.1%}) against {previous_path.name}")


def validate_detail_daily_delta(issue_date: str, root_html: str, dated_html: str) -> None:
    previous_date = previous_issue_date(issue_date)
    if not previous_date:
        return
    linked = set(re.findall(rf'href="{issue_date}/details/([^"#?]+\.html)', root_html))
    linked.update(re.findall(r'href="details/([^"#?]+\.html)', dated_html))
    excluded = {"policy.html"}
    copied = []
    for name in sorted(linked - excluded):
        previous_name = name.replace(issue_date, previous_date)
        if previous_name == name:
            continue
        current_path = SITE_ROOT / issue_date / "details" / name
        previous_path = SITE_ROOT / previous_date / "details" / previous_name
        if not previous_path.exists():
            previous_path = ROOT / "details" / previous_name
        if not previous_path.exists():
            continue
        current_text = normalize_for_similarity(read(current_path))
        previous_text = normalize_for_similarity(read(previous_path))
        similarity = difflib.SequenceMatcher(None, current_text, previous_text).ratio()
        if similarity > MAX_DETAIL_SIMILARITY_VS_PREVIOUS:
            copied.append(f"{name} vs {previous_name}: {similarity:.1%}")
    if copied:
        fail("detail page appears copied from previous day: " + "; ".join(copied[:8]))


def headline_has_abstract_phrase(heading: str) -> bool:
    """Reject editorial framing without mistaking a concrete financial ratio."""
    return state_contract.headline_has_abstract_phrase(heading)


def validate_reader_facing_headlines(context: str, headings: list[str]) -> None:
    failures = []
    for heading in headings:
        if headline_has_abstract_phrase(heading):
            failures.append(f"{heading} [abstract phrase]")
            continue
        if any(char in heading for char in HEADLINE_FORBIDDEN_CHARS):
            failures.append(f"{heading} [quote/arrow shorthand]")
            continue
        if any(heading.startswith(prefix) for prefix in GENERIC_HEADLINE_STARTS):
            failures.append(f"{heading} [generic start]")
    if failures:
        fail(f"{context} headings are not reader-facing: " + "; ".join(failures[:8]))


def validate_card_detail_alignment(issue_date: str, root_html: str, dated_html: str) -> None:
    cards = card_blocks(root_html) + card_blocks(dated_html)
    by_detail: dict[tuple[str, str], set[str]] = {}
    for card in cards:
        target = card_detail_target(issue_date, card)
        if not target:
            continue
        by_detail.setdefault(target, set()).add(card_title(card))

    failures = []
    for (detail_issue_date, name), titles in sorted(by_detail.items()):
        if name == "policy.html":
            continue
        path = SITE_ROOT / detail_issue_date / "details" / name
        html = read(path)
        primary = " ".join(heading_texts(html, ("title", "h1")))
        body = " ".join(heading_texts(html, ("title", "h1", "h2")))
        summary_match = re.search(r'<div class="(?:summary-lead|article-summary)">(.*?)</div>', html, flags=re.S)
        if summary_match:
            body += " " + re.sub(r"<.*?>", "", summary_match.group(1))
        for title in sorted(titles):
            primary_alignment = state_contract.title_repetition_score(title, primary)
            body_alignment = state_contract.title_repetition_score(title, body)
            if primary_alignment < 0.6 or body_alignment < 0.6:
                failures.append(
                    f"{title} -> {name} "
                    f"(title alignment: {primary_alignment:.0%}, body alignment: {body_alignment:.0%})"
                )
    if failures:
        fail("card/detail title mismatch: " + "; ".join(failures[:8]))


def linked_detail_names(issue_date: str, root_html: str, dated_html: str) -> set[str]:
    linked = set(re.findall(rf'href="{issue_date}/details/([^"#?]+\.html)', root_html))
    linked.update(re.findall(r'href="details/([^"#?]+\.html)', dated_html))
    return linked


def validate_unique_detail_links(context: str, html: str) -> None:
    by_detail: dict[str, set[str]] = {}
    for card in normal_card_blocks(html):
        name = card_detail_href(card)
        if not name:
            continue
        by_detail.setdefault(name, set()).add(card_title(card))
    duplicates = [
        f"{name}: " + " / ".join(sorted(titles))
        for name, titles in sorted(by_detail.items())
        if len(titles) > 1
    ]
    if duplicates:
        fail(f"{context} duplicate detail links; split unrelated topics into separate detail pages: " + "; ".join(duplicates[:8]))


def validate_unique_display_clusters(context: str, html: str) -> None:
    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for card in normal_card_blocks(html):
        key = card_cluster_key(card)
        title = card_title(card)
        if not key:
            continue
        duplicate_title = seen_card_cluster(seen, key)
        if duplicate_title:
            duplicates.append(f"{duplicate_title} / {title}")
        else:
            seen[key] = title
    if duplicates:
        fail(f"{context} duplicate displayed news clusters: " + "; ".join(duplicates[:8]))


def local_href_targets(html: str, base: Path) -> list[Path]:
    targets = []
    for href in re.findall(r'href="([^"]+)"', html):
        if href.startswith(("#", "http://", "https://", "mailto:", "tel:")):
            continue
        path = unquote(href.split("#", 1)[0].split("?", 1)[0])
        if not path:
            continue
        targets.append((base / path).resolve())
    return targets


def validate_local_links(issue_date: str) -> None:
    html_files = [SITE_ROOT / "index.html", SITE_ROOT / "archive.html"]
    for dated_issue in sorted(SITE_ROOT.glob("20??-??-??")):
        if not dated_issue.is_dir():
            continue
        html_files.append(dated_issue / "index.html")
        html_files.extend(sorted((dated_issue / "details").glob("*.html")))
    missing = []
    for html_file in html_files:
        html = read(html_file)
        for target in local_href_targets(html, html_file.parent):
            try:
                target.relative_to(ROOT)
            except ValueError:
                continue
            if not target.exists():
                missing.append(f"{html_file.relative_to(ROOT)} -> {target.relative_to(ROOT)}")
    if missing:
        fail("broken local links: " + "; ".join(missing[:12]))


def validate_archive(issue_date: str, root_html: str, dated_html: str) -> None:
    archive_path = SITE_ROOT / "archive.html"
    archive_html = read(archive_path)
    dated_issues = sorted(
        path.name
        for path in SITE_ROOT.glob("20??-??-??")
        if path.is_dir() and (path / "index.html").exists()
    )
    if issue_date not in dated_issues:
        fail(f"archive is missing the current issue: {issue_date}")
    from night_signal_late_install import is_retained_late_issue
    ordinary = [d for d in dated_issues if not is_retained_late_issue(ROOT, SITE_ROOT / d)]
    if len(ordinary) > ARCHIVED_PREVIOUS_ISSUES + 1:
        fail(f"archive retained too many ordinary issues: {len(ordinary)}")
    if 'href="archive.html"' not in root_html:
        fail("root page is missing the archive link")
    if 'href="../archive.html"' not in dated_html:
        fail("dated issue is missing the archive link")
    missing_links = [
        issue
        for issue in dated_issues
        if f'href="{issue}/index.html"' not in archive_html
    ]
    if missing_links:
        fail("archive index is missing retained issues: " + ", ".join(missing_links))


def validate_detail_scope(issue_date: str, root_html: str, dated_html: str) -> None:
    linked = linked_detail_names(issue_date, root_html, dated_html)
    linked.add("policy.html")
    actual = {path.name for path in (SITE_ROOT / issue_date / "details").glob("*.html")}
    extra = actual - linked
    missing = linked - actual
    if missing:
        fail("published issue missing linked detail pages: " + ", ".join(sorted(missing)))
    if extra:
        fail("published issue contains unlinked stale detail pages: " + ", ".join(sorted(extra)[:12]))


def validate_detail_quality(issue_date: str, root_html: str, dated_html: str) -> None:
    linked = linked_detail_names(issue_date, root_html, dated_html)
    excluded = {"policy.html"}
    wrong_issue_details = [
        name for name in sorted(linked - excluded) if not name.endswith(f"-{issue_date}.html")
    ]
    if wrong_issue_details:
        fail(
            "current issue detail filenames must include issue date: "
            + ", ".join(wrong_issue_details[:8])
        )
    leaked = []
    checklist_headings = []
    article_structure_failures = []
    weak_summaries = []
    missing_source = []
    missing_back = []
    for name in sorted(linked - excluded):
        path = SITE_ROOT / issue_date / "details" / name
        html = read(path)
        headings = " ".join(re.findall(r"<(?:title|h1|h2)[^>]*>(.*?)</(?:title|h1|h2)>", html, flags=re.S))
        heading_text = re.sub(r"<[^>]+>", "", headings)
        if any(term in heading_text for term in DETAIL_POLICY_LEAK_TERMS):
            leaked.append(name)
        h2_texts = heading_texts(html, ("h2",))
        if any(any(term in heading for term in DETAIL_FORBIDDEN_SECTION_HEADINGS) for heading in h2_texts):
            checklist_headings.append(name)
        expected_first = detail_summary_heading()
        optional_headings = [
            heading for heading in OPTIONAL_DETAIL_SECTION_HEADINGS if heading in h2_texts
        ]
        expected_headings = [expected_first, *optional_headings]
        if h2_texts != expected_headings:
            article_structure_failures.append(f"{name}: h2={h2_texts or '-'}")
        summary_match = re.search(r'<div class="article-summary">(.*?)</div>', html, flags=re.S)
        if not summary_match:
            weak_summaries.append(f"{name}: missing summary")
        else:
            summary_text = visible_text(summary_match.group(1))
            validate_public_summary_language(f"detail page {name} summary", summary_text, issue_date)
        source_match = re.search(r'<div class="source">(.*?)</div>', html, flags=re.S)
        validate_reader_facing_headlines(
            f"detail page {name}",
            heading_texts(html, ("title", "h1")),
        )
        validate_reader_process_language(f"detail page {name}", html)
        if 'class="source"' not in html or "原文確認" not in html:
            missing_source.append(name)
        if 'class="back"' not in html or "../index.html" not in html:
            missing_back.append(name)
    if leaked:
        fail("detail headings contain policy/checklist wording: " + ", ".join(leaked[:8]))
    if checklist_headings:
        fail("detail pages use checklist/next-step section headings: " + ", ".join(checklist_headings[:8]))
    if article_structure_failures:
        expected_structure = "information-complete detail"
        fail(f"detail pages must use {expected_structure} structure: " + "; ".join(article_structure_failures[:8]))
    if weak_summaries:
        fail("detail summaries are incomplete: " + "; ".join(weak_summaries[:8]))
    if missing_source:
        fail("detail pages missing source block: " + ", ".join(missing_source[:8]))
    if missing_back:
        fail("detail pages missing back link: " + ", ".join(missing_back[:8]))


def validate_category_sections(root_html: str) -> None:
    body = root_html
    missing = []
    too_thin = []
    for section_id, label in REQUIRED_SECTIONS.items():
        match = re.search(
            rf'<section class="section" id="{section_id}">(.*?)(?=<section class="section" id=|\Z)',
            body,
            flags=re.S,
        )
        if not match:
            missing.append(label)
            continue
        count = len(re.findall(r'<article class="card[^"]*">', match.group(1)))
        if count < MIN_CARDS_PER_SECTION:
            too_thin.append(f"{label}: {count}")
    if missing:
        fail("missing category sections: " + ", ".join(missing))
    if too_thin:
        fail("category sections below minimum cards: " + ", ".join(too_thin))


def validate_required_primary_tables(issue_date: str, root_html: str, dated_html: str) -> None:
    registry = ROOT / "config" / "night-signal-primary-tables"
    try:
        required = json.loads((registry / "required.json").read_bytes())
        if not isinstance(required, dict):
            raise ValueError("invalid primary table registry")
        entries = required.get(issue_date, [])
        if not isinstance(entries, list) or len(set(entries)) != len(entries):
            raise ValueError("invalid primary table check list")
        if not entries:
            return
        issue = json.loads((STATE_ROOT / issue_date / "issue.json").read_bytes())
        for entry in entries:
            if not re.fullmatch(r"[0-9a-z-]+", entry):
                raise ValueError("invalid primary table check identifier")
            spec = json.loads((registry / f"{entry}.json").read_bytes())
            capture = (registry / f"{entry}.txt").read_bytes()
            _, errors = primary_tables.audit(issue, spec, capture)
            if errors:
                raise ValueError("; ".join(errors))
            expected = primary_tables.bound_card(issue, spec)
            slug = expected["detail"]["slug"]
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+\.html", slug):
                raise ValueError("invalid primary table detail slug")
            # Check the actual reader copy too. A correct state must not bless
            # HTML built from a prior issue or a divergent render.
            detail = read(SITE_ROOT / issue_date / "details" / slug)
            for label, surface in (("root", root_html), ("dated", dated_html)):
                copies = [c for c in card_blocks(surface)
                          if card_detail_target(issue_date, c) == (issue_date, slug)]
                if not copies:
                    raise ValueError(f"bound article missing in {label} reader page")
                rendered = {"issue_date": issue_date, "cards": [{
                    "title": expected["title"], "category": expected["category"],
                    "summary": " ".join(visible_text(c) for c in copies),
                    "detail": {"summary": visible_text(detail)},
                }]}
                _, errors = primary_tables.audit(rendered, spec, capture)
                if errors:
                    raise ValueError(f"{label}: " + "; ".join(errors))
    except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
        fail(f"required primary table audit: {exc}")


def validate(issue_date: str) -> None:
    issue_dt = datetime.strptime(issue_date, "%Y-%m-%d").date()
    sample = ROOT / f"night-brief-web-sample-{issue_date}.html"
    dated_index = SITE_ROOT / issue_date / "index.html"
    root_index = SITE_ROOT / "index.html"

    sample_html = read(sample)
    root_html = read(root_index)
    dated_html = read(dated_index)
    validate_required_primary_tables(issue_date, root_html, dated_html)
    validate_daily_delta(issue_date, sample_html)

    expected_title = f"NIGHT SIGNAL | {issue_date}"
    if expected_title not in sample_html or expected_title not in root_html or expected_title not in dated_html:
        fail(f"issue title/date mismatch; expected {expected_title}")

    display_date = issue_date.replace("-", ".")
    if display_date not in root_html:
        fail(f"root page does not display {display_date}")

    validate_stable_hero("sample page", sample_html, issue_date)
    validate_stable_hero("root page", root_html, issue_date)
    validate_stable_hero("dated issue page", dated_html, issue_date)
    validate_priority_has_no_selection_process("root page", root_html)
    validate_priority_has_no_selection_process("dated issue page", dated_html)
    validate_reader_process_language("root page", root_html)
    validate_reader_process_language("dated issue page", dated_html)
    validate_no_confirmation_layer("root page", root_html)
    validate_no_confirmation_layer("dated issue page", dated_html)
    for context, html in [("root page", root_html), ("dated issue page", dated_html)]:
        for card in card_blocks(html):
            validate_public_title_language(f"{context} card title", card_title(card))
            for paragraph in re.findall(r"<p[^>]*>(.*?)</p>", card, flags=re.S):
                validate_public_summary_language(f"{context} card summary", visible_text(paragraph), issue_date)

    cards = card_blocks(root_html)
    leaked_titles = [
        title
        for title in page_titles(root_html)
        if any(term in title for term in TITLE_POLICY_LEAK_TERMS)
    ]
    if leaked_titles:
        fail("card titles contain policy/checklist wording: " + "; ".join(leaked_titles[:8]))

    validate_reader_facing_headlines(
        "root page",
        heading_texts(root_html, ("h1", "h3")),
    )

    stale: list[str] = []
    label_failures: list[str] = []
    fresh_count = 0
    undated: list[str] = []
    max_card_age_days = max_adopted_source_age_days(COVERAGE_CONTRACT)
    for card in cards:
        dates = card_dates(card)
        if not dates:
            # Priority cards may omit explicit dates; ignore those.
            if "priority-card" not in card:
                undated.append(card_title(card))
            continue
        newest = max(datetime.strptime(d, "%Y-%m-%d").date() for d in dates)
        age = (issue_dt - newest).days
        if age < 0:
            # Future scheduled events are allowed only when clearly marked as a plan.
            if "予定" not in card and "次回" not in card and "発表" not in card:
                stale.append(f"future date without schedule context: {card_title(card)} ({newest})")
            continue
        if age > max_card_age_days:
            stale.append(f"{card_title(card)} ({newest}, {age} days old)")
        if 0 <= age <= 2 and LATEST_THREE_DAY_LABELS[age] not in visible_text(card):
            label_failures.append(f"{card_title(card)} needs {LATEST_THREE_DAY_LABELS[age]} label")
        if age <= 1:
            fresh_count += 1

    if undated:
        fail("undated cards found: " + "; ".join(undated[:5]))
    if stale:
        fail("stale cards found: " + "; ".join(stale[:8]))
    if label_failures:
        fail("cards missing 今日/昨日/一昨日 freshness labels: " + "; ".join(label_failures[:8]))
    validate_category_sections(root_html)
    validate_unique_detail_links("root page", root_html)
    validate_unique_detail_links("dated issue page", dated_html)
    validate_unique_display_clusters("root page", root_html)
    validate_unique_display_clusters("dated issue page", dated_html)
    validate_detail_quality(issue_date, root_html, dated_html)
    validate_card_detail_alignment(issue_date, root_html, dated_html)
    validate_detail_daily_delta(issue_date, root_html, dated_html)

    required_links = [f"{issue_date}/details/policy.html"]
    for link in required_links:
        if link not in root_html:
            fail(f"missing required root link: {link}")

    validate_detail_scope(issue_date, root_html, dated_html)
    validate_archive(issue_date, root_html, dated_html)
    validate_local_links(issue_date)

    print(f"QUALITY GATE PASSED: {issue_date}, cards={len(cards)}, fresh={fresh_count}")


def self_test() -> None:
    if headline_has_abstract_phrase(
        "テンシャル、第3四半期累計経常利益は26.8億円で進捗率70.9％"
    ):
        fail("a concrete earnings progress rate was treated as editorial framing")
    if not headline_has_abstract_phrase("公開状況の進捗を確認する"):
        fail("an abstract progress heading escaped the reader-facing gate")
    validate_public_summary_language(
        "self-test card summary",
        "Ferrariはタイヤ返却違反でFIAの調査対象になった。",
        "2099-01-02",
    )
    for klass in ("card signal", "priority-card top"):
        legitimate = "OpenAI、P=BQP証明の未確認情報を研究者が否定"
        # Keep both render surfaces and ordinary prose under test.
        validate_no_confirmation_layer("self-test", f'<article class="{klass}"><h3>{legitimate}</h3><p>確認情報を更新した。</p></article>')
        for fragment in (
            '<h2>確認情報</h2>',
            f'<article class="{klass}"><h3>確認情報</h3></article>',
            f'<article class="{klass}"><details><summary>確認情報</summary></details></article>',
            f'<article class="{klass}"><p>直近3日で追加表示する確認情報はありません。</p></article>',
            f'<article class="{klass}"><p>候補題目が残っています。</p></article>',
        ):
            try:
                validate_no_confirmation_layer("self-test", fragment)
            except SystemExit:
                pass
            else:
                fail("a deprecated confirmation layer escaped the reader-facing gate")
    print("QUALITY GATE SELF-TEST PASSED")


if __name__ == "__main__":
    if "--self-test" in sys.argv[1:]:
        self_test()
    else:
        validate(issue_date_from_args())
