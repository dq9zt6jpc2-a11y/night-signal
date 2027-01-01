#!/usr/bin/env python3
"""Shared source and editorial primitives for the NIGHT SIGNAL pipeline."""

from __future__ import annotations

import concurrent.futures
import email.utils
import functools
import gzip
import hashlib
import html
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from time import monotonic
from typing import Any
from zoneinfo import ZoneInfo

import night_signal_claim_boundaries as claim_boundaries
import night_signal_business_scope as business_scope
import night_signal_diagnostics as diagnostics
import night_signal_evidence as evidence_contract
import night_signal_state as state_contract


ROOT = Path(__file__).resolve().parents[1]
STATE_ROOT = ROOT / "state"
SOURCE_CONFIG = ROOT / "config" / "night_signal_sources.json"
PUBLISHER_PORTFOLIO = ROOT / "config" / "night_signal_publisher_portfolio.json"
COVERAGE_CONFIG = ROOT / "config" / "night_signal_coverage.json"
JST = ZoneInfo("Asia/Tokyo")
USER_AGENT = (
    "Mozilla/5.0 (compatible; NightSignalBot/1.0; "
    "+https://dq9zt6jpc2-a11y.github.io/night-signal/)"
)
ALLOWED_TOPIC_VALUES = {
    "decision_or_policy",
    "market_or_financial_impact",
    "technical_or_product_shift",
    "operational_status_change",
    "event_result_or_outcome",
    "material_schedule_change",
    "risk_or_safety_signal",
    "cultural_or_audience_signal",
}
ENGLISH_NUMBER_WORD_VALUES = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "eleventh": 11,
    "twelfth": 12,
    "thirteenth": 13,
    "fourteenth": 14,
    "fifteenth": 15,
    "sixteenth": 16,
    "seventeenth": 17,
    "eighteenth": 18,
    "nineteenth": 19,
    "twentieth": 20,
}
ENGLISH_MONTH_VALUES = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
MATERIAL_SIGNAL_RE = re.compile(
    r"("
    r"\d+(?:\.\d+)?\s*(?:%|％|億|兆|万|ドル|円|bps|bp)|"
    r"bond|bonds|社債|債券|debt|loan|bridge loan|借り換え|資金調達|"
    r"rating|ratings|格付|投資適格|investment grade|Baa|BBB|"
    r"market share|シェア|share falls|50%|50％|"
    r"benchmark|ベンチマーク|model|モデル|cyber|サイバー|security|脆弱性|"
    r"target price|price target|目標株価|buy rating|sell rating|"
    r"IPO|上場|Nasdaq|時価総額|valuation|"
    r"merger|合併|統合|tie-up|acquisition|買収|M&A|"
    r"hire|hiring|joins|leaves|departing|移籍|獲得|退社|人材|"
    r"契約|受注|提携|合意|協議|共同開発|標準化|partnership|contract|"
    r"発売|リリース|提供開始|開始|公開|開催|参入|撤退|建設|計画|plans?|"
    r"生産|量産|出資|損失|再任|loss|reappoint|"
    r"アップグレード|資金流入|景気|物価|賃金|雇用|輸出|輸入|GDP|金利|"
    r"launch result|打ち上げ結果|docking|ドッキング|"
    r"policy|regulation|規制|安全|recall|リコール"
    r")",
    re.I,
)
SPORTS_RESULT_RE = re.compile(
    r"試合(?:速報|結果)|対戦結果|\d+回戦|スコア速報",
    re.I,
)
SPORTS_SCHEDULE_RE = re.compile(
    r"\b(?:schedule|timetable)\b|スケジュール|開催日程|試合日程",
    re.I,
)
SPORTS_SCHEDULE_CHANGE_RE = re.compile(
    r"変更|延期|中止|前倒し|追加|会場移転|"
    r"reschedul|postpon|cancel|moved|revised|added",
    re.I,
)
SPORTS_SCHEDULE_TIME_RE = re.compile(r"(?<!\d)\d{1,2}:\d{2}(?!\d)")
PUBLICATION_EVENT_RE = re.compile(
    r"(発表|公表|決定|合意|契約|提携|買収|統合|開始|提供開始|発売|公開|更新|"
    r"就任|退任|移籍|獲得|退団|採用|建設|着工|延期|中止|承認|規制|"
    r"会談|協議|出資|資金調達|上場|申請|"
    r"上昇|下落|急落|増加|減少|改善|悪化|達成|突破|判明|結果|決算|"
    r"CPI|GDP|失業率|雇用統計|利益|売上|"
    r"\b(?:announc|agree|sign|launch|release|update|acqui|merge|appoint|"
    r"resign|join|leave|delay|cancel|approve|invest|raise|filed|"
    r"rose|fell|increase|decrease)[A-Za-z]*\b)",
    re.I,
)
REALIZED_MATERIAL_CHANGE_RE = re.compile(
    r"(発表|公表|決定|合意|契約|提携|買収|統合|開始|提供開始|発売|公開|更新|強化|拡大|"
    r"就任|退任|移籍|獲得|退団|採用|着工|延期|中止|承認|規制|出資|資金調達|"
    r"上場|申請|成立|提訴|訴訟|結果|決算|着地|達成|突破|上方修正|下方修正|"
    r"過去最高|過去最低|最高値|最低値|急増|急減|急騰|急落|"
    r"予想(?:を|より)(?:上回|下回)|"
    r"\b(?:announc|decid|agree|sign|acquir|merge|launch|release|update|expand|strengthen|"
    r"appoint|resign|hire|delay|cancel|approve|invest|raise|filed|sues?|lawsuit|"
    r"record high|record low|"
    r"beat expectations|missed expectations)[A-Za-z]*\b)",
    re.I,
)
ROUTINE_INVESTMENT_COMMENTARY_RE = re.compile(
    r"(株価評価|株価予想|株価見通し|テクニカル(?:分析|動向)|"
    r"買い時|売り時|投資妙味|投資家にとって(?:好機|魅力)|"
    r"目標株価|投資判断|チャート分析|(?<![A-Za-z])(?:MACD|RSI)(?![A-Za-z])|"
    r"\b(?:technical analysis|price target|buy rating|sell rating|"
    r"buying opportunity|stock outlook|stock rating|valuation shifts?|price attractiveness|"
    r"time to sell|stock investors?|investment will be worth)\b)",
    re.I,
)
ROUTINE_PREVIEW_RE = re.compile(
    r"(決算発表(?:を)?控え|発表を控え|開催を控え|今後の注目点|何に注目|に注目|"
    r"プレビュー|見どころ|近く発表予定|まもなく発表|"
    r"\b(?:ahead of earnings|earnings preview|event preview|what to expect|"
    r"set to report earnings)\b)",
    re.I,
)
ROUTINE_MINOR_EVENT_RE = re.compile(
    r"(ワークショップ|勉強会|セミナー|交流会|説明会を開催|"
    r"\b(?:workshop|seminar|meetup)\b)",
    re.I,
)
ROUTINE_PERIODIC_UPDATE_RE = re.compile(
    r"(月例|週次|定例|感染者.{0,12}(?:数|増加|減少|状況)|約款|"
    r"株先物|市場は.*(?:上昇|下落)|本日の値動き|"
    r"\b(?:monthly update|weekly update|market preview|stock futures)\b)",
    re.I,
)
ROUTINE_STRATEGY_OVERVIEW_RE = re.compile(
    r"(市場戦略|成長戦略|事業戦略|製品ラインアップ|価格動向|性能と価格|"
    r"企業概要|製品概要|基本情報|"
    r"\b(?:market strategy|growth strategy|product lineup|price trends|"
    r"company overview|product overview|model overview|members? profile)\b)",
    re.I,
)
ENTERTAINMENT_ARTIFACT_RE = re.compile(
    r"芸能事務所|芸能プロダクション|アイドルグループ|グループ活動|"
    r"(?:メンバー|所属歌手|アーティスト).{0,36}(?:再契約|専属契約)|"
    r"\b(?:entertainment agency|record label|boy band|girl group|K[- ]pop|Starship Entertainment)\b|"
    r"(アルバム|楽曲|シングル|歌手|シンガー|リイシュー|映画|ドラマ|"
    r"\b(?:album|song|singer|reissue|music video)\b)",
    re.I,
)
SPACE_CONTEXT_RE = re.compile(
    r"(SpaceX|宇宙|ロケット|衛星|打ち上げ|軌道|Starlink|Dragon|"
    r"Starship.{0,20}(?:flight|launch|test|rocket)|"
    r"\b(?:spacecraft|rocket|satellite|launch|orbit)\b)",
    re.I,
)
MATERIAL_RESULT_TITLE_RE = re.compile(
    r"((?:\d[\d,.]*|[０-９][０-９，．]*)\s*(?:%|％|億|兆|万|ドル|円|人|件)?.{0,24}"
    r"(?:増|減|上昇|下落|伸び|低下|成長|縮小|改善|悪化|黒字|赤字|突破|上回|下回|修正)|"
    r"(?:過去|史上|上場来|調査開始以来).{0,16}(?:最高|最低|最大|最小)|"
    r"(?:最高値|最安値|急騰|急落|暴落|急反発|大幅続伸|予想外))",
    re.I,
)
UNCONFIRMED_FUTURE_RE = re.compile(
    r"(見通し|予想|観測|可能性|検討|計画|予定|見込み|候補|噂|憶測|導入案|"
    r"まもなく|近く発表|発売へ$|"
    r"(?:か|のか)[？?]|[？?]$|"
    r"\b(?:rumou?r|reportedly|in talks|plans?|planning|prepping|could|may|might|"
    r"expected to|set to|to launch|eyes? an? IPO|what to expect)\b)",
    re.I,
)
CONFIRMED_FUTURE_OVERRIDE_RE = re.compile(
    r"(正式発表|決定|承認|申請|契約|合意|受注|提供開始|発売開始|"
    r"\b(?:officially announced|approved|filed|signed|launched|released)\b)",
    re.I,
)
ROUTINE_MARKET_TICK_RE = re.compile(
    r"(寄り付き|前引け|後場|大引け|概況|清算値|オプション|先物|"
    r"(?:\d{1,2}|[０-９]{1,2})時(?:点|の)|ドル[・/]?円.{0,24}推移|小動き|"
    r"\b(?:pre-market|market today|market preview|futures?|intraday|"
    r"opening bell|midday trading)\b)",
    re.I,
)
ROUTINE_MARKET_EXCEPTION_RE = re.compile(
    r"(過去最高|過去最低|史上最高|史上最低|最高値|最安値|急騰|急落|暴落|"
    r"急反発|大幅続伸|(?:1000|１[０0]{3})円超|\b(?:record high|record low|crash)\b)",
    re.I,
)
ROUTINE_PERSONAL_LIFESTYLE_RE = re.compile(
    r"(早期退職|FIRE|お小遣い|家計事情|貯蓄.*(?:平均|リアル)|"
    r"キャッシュバック|購入レビュー|買うべき|徹底解説|ランキング|ベスト\d+|"
    r"いくら必要|可能[？?]|普通なのでしょうか|やるべきこと|"
    r"\b(?:how to|should you buy|best .* to buy|personal finance)\b)",
    re.I,
)
ACTUAL_EARNINGS_EVENT_RE = re.compile(
    r"(決算(?:発表|速報|[:：])|四半期.{0,20}(?:決算|業績|実績)|"
    r"(?:通期|本決算|最終決算|[1-4１-４]Q|[1-9１-９][－ー-][0-9０-９]+月期).{0,24}"
    r"(?:決算|業績|実績|売上|利益|経常|最終|着地)|"
    r"\b(?:quarterly|annual|full-year|final|Q[1-4]|FY\d{2,4}).{0,20}"
    r"(?:earnings|results?)\b|\bearnings results?\b)",
    re.I,
)
MATERIAL_EARNINGS_EXCEPTION_RE = re.compile(
    r"(上方修正|下方修正|上場来初|初配当|増配|減配|復配|黒字転換|赤字転落|"
    r"過去最高|過去最低|最高益|最大赤字|予想(?:を|より)(?:上回|下回)|"
    r"\b(?:raises? guidance|cuts? guidance|beats? expectations|misses? expectations|"
    r"record profit|record loss|first dividend|dividend increase|dividend cut)\b)",
    re.I,
)
PHOTO_OR_MEDIA_VARIANT_RE = re.compile(
    r"^(?:\[?写真\]?|【写真(?:・画像)?】|写真・画像|動画)|(?:\s|^)\d+枚目(?:の写真・画像)?$",
    re.I,
)
ROUTINE_RECAP_OR_COMMENTARY_RE = re.compile(
    r"(ニュース\d+選|最新ハイライト|まとめ|ケーススタディ|ロードマップ|"
    r"シーズンメモリーズ|移籍市場.{0,8}契約状況|"
    r"と語る|と主張|疑問を呈|徹底分析|投資家は.*べき|協業で狙う|"
    r"\b(?:roundup|highlights?|implications|case study|what investors should|"
    r"should investors|raises doubts|signals a new|accuses|explained|says?|"
    r"history smiles|market doubt)\b)",
    re.I,
)
ROUTINE_COMMERCIAL_OR_ADJACENT_RE = re.compile(
    r"(限定発売|限定コラボ|キャンペーン|割引|円引き|サービスエリアマップ更新|チャリティ|寄付|"
    r"ボディキット|カスタム(?:車|パーツ)|興行収入|"
    r"\b(?:dealer|dealership|local charities|body kit|aftermarket|"
    r"sponsorships?|special edition label)\b)",
    re.I,
)
ROUTINE_SPACEX_LAUNCH_RE = re.compile(
    r"(launch schedule|mission details|SpaceX launches? (?:a )?Falcon 9.{0,80}Starlink|"
    r"Starlink mission.{0,40}(?:schedule|launch window))",
    re.I,
)
SPACEX_LAUNCH_EXCEPTION_RE = re.compile(
    r"(Starship|Dragon|有人|crew|初|milestone|\d+(?:st|nd|rd|th)|600th|record|"
    r"failure|anomaly|test flight|飛行試験)",
    re.I,
)
F1_COMPETITION_IDENTITY_RE = re.compile(
    r"\b(?:Ferrari|Mercedes|McLaren|Red Bull|Aston Martin|Hamilton|"
    r"Verstappen|Leclerc|Russell|Antonelli|Norris|Piastri|"
    r"FP[123]|qualifying|pit (?:lane|stop|release))\b",
    re.I,
)
ENTITY_SCOPE_NOISE_RE = {
    "OpenAI": re.compile(r"\bNational Codex Committee\b", re.I),
    "SoftBank": re.compile(r"\b(?:reliance|grasim).{0,24}\barm\b", re.I),
    "Honda": re.compile(
        r"\b(?:dealer|dealership|charit|body kit|aftermarket|deserves you)\b|"
        r"(?:販売店|ディーラー|チャリティ|ボディキット|本田圭佑)|"
        r"\bKeisuke Honda\b",
        re.I,
    ),
    "F1": re.compile(
        r"(Formula [23]|(?<![A-Za-z0-9])F[23](?![A-Za-z0-9])|"
        r"(?<![A-Za-z0-9])TCR(?![A-Za-z0-9])|Sクラス|限定発売|ニコチン|nicotine|"
        r"brand new website|"
        r"\bFIA 20\d{2}\b.{0,120}\b(?:Embraer|Anduril|missile|airframer|C-390)\b)",
        re.I,
    ),
    "SpaceX": re.compile(
        r"(^Ex-SpaceX|flight surgeon|we.re all SpaceX investors|"
        r"fantastic news for SpaceX stock|should investors be worried|"
        r"\bfalcon breeders?\b|\bfalcon.{0,40}\bauction\b)",
        re.I,
    ),
}
HISTORICAL_REVIEW_RE = re.compile(
    r"((?:\d+年前|20\d{2}年.{0,8})(?:会合|政策|議事録|振り返)|"
    r"マイナス金利.{0,24}(?:元日銀|当時|議事録))",
    re.I,
)
SUSPICIOUS_MEDIA_TITLE_RE = re.compile(
    r"(?:Slide\s*)?\([A-Za-z0-9_-]{8,}\)$|\bThe Young And The Restless\b|"
    r"\bOsasuna Vs\b",
    re.I,
)
MACRO_CATEGORY_SCOPE_RE = {
    "日本経済": re.compile(
        r"(日本(?!テレビ)(?:政府|経済|企業|市場|株)?|日銀|BOJ|財務省|経産省|厚生労働省|厚労省|"
        r"総務省|内閣府|東京|東証|日経平均|JGB|円相場|ドル[・/]?円|国民生活基礎調査|"
        r"\bJapan(?:ese)?\b)",
        re.I,
    ),
    "アジア経済": re.compile(
        r"(アジア|中国|台湾|香港|韓国|インド|ベトナム|タイ|マレーシア|"
        r"シンガポール|インドネシア|フィリピン|ASEAN|RBI|PBOC|"
        r"\b(?:Asia|Asian|China|Chinese|Taiwan|Korea|Korean|India|Indian|"
        r"Vietnam|Vietnamese|Thailand|Thai|Malaysia|Singapore|Indonesia|"
        r"Philippines)\b)",
        re.I,
    ),
    "北米経済": re.compile(
        r"(米国|アメリカ|カナダ|メキシコ|FRB|連邦準備|ウォール街|"
        r"\b(?:U\.S\.|United States|American|America|Canada|Canadian|Mexico|"
        r"Mexican|Federal Reserve|Fed|Wall Street|S&P|Nasdaq|Dow Jones)\b)",
        re.I,
    ),
}
MACRO_BODY_SCOPE_RE = {
    "日本経済": re.compile(
        r"(日銀|財務省|経産省|厚生労働省|厚労省|総務省|内閣府|東証|"
        r"国民生活基礎調査|\bBOJ\b)",
        re.I,
    ),
}
MACRO_TOPIC_SCOPE_RE = {
    "日本経済": re.compile(
        r"(物価|CPI|賃金|所得|雇用|失業|消費|GDP|景気|日銀|金利|国債|JGB|"
        r"為替|円相場|ドル[・/]?円|日経平均|TOPIX|株式市場|政府方針|予算|税|"
        r"半導体.{0,30}(?:投資|助成|生産|拠点)|設備投資)",
        re.I,
    ),
    "アジア経済": re.compile(
        r"(CPI|GDP|PMI|物価|賃金|雇用|失業|消費|小売|成長率|中央銀行|金利|"
        r"輸出|輸入|貿易|関税|FDI|投資|製造業|生産|景気|為替|株式市場|"
        r"\b(?:inflation|employment|jobs|retail sales|growth|central bank|"
        r"interest rates?|exports?|imports?|trade|tariffs?|investment|manufacturing)\b)",
        re.I,
    ),
    "北米経済": re.compile(
        r"(CPI|PCE|GDP|物価|賃金|雇用|失業|消費|小売|FRB|連邦準備|金利|"
        r"米国債|Treasur|S&P|Nasdaq|Dow Jones|NYダウ|米国株式市場|"
        r"関税|貿易|産業政策|原油|エネルギー|停戦|"
        r"\b(?:inflation|employment|jobs|retail sales|Federal Reserve|Fed|"
        r"interest rates?|yields?|tariffs?|trade|industrial policy|oil|energy|ceasefire)\b)",
        re.I,
    ),
}
INVESTMENT_GUIDE_RE = state_contract.INVESTMENT_GUIDE_RE
NON_NEWS_GUIDE_RE = state_contract.NON_NEWS_GUIDE_RE
RECAP_EXPLAINER_RE = re.compile(
    r"(最新動向|見通し|まとめ|解説|基本情報|沿革|ガイド|"
    r"what\s+to\s+know|explainer|overview|history|outlook)",
    re.I,
)
DISCOVERY_CHANGE_TERMS = [
    "partnership",
    "提携",
    "agreement",
    "合意",
    "joint",
    "共同",
    "acquisition",
    "買収",
    "investment",
    "投資",
    "security",
    "安全保障",
    "supply chain",
    "供給網",
    "regulation",
    "規制",
    "contract",
    "契約",
    "official",
    "公式",
    "market share",
    "シェア",
    "benchmark",
    "funding",
    "資金調達",
    "debt",
    "rating",
    "hiring",
    "採用",
    "construction",
    "建設",
    "appointment",
    "就任",
    "resignation",
    "退任",
]
INDEXED_CHANNEL_DOMAINS = {
    "youtube": ["youtube.com"],
    "sns_x": ["x.com", "twitter.com"],
    "instagram": ["instagram.com"],
    "facebook": ["facebook.com"],
    "tiktok": ["tiktok.com"],
}
NETWORK_SEMAPHORE = threading.BoundedSemaphore(
    max(1, int(os.getenv("NIGHT_SIGNAL_NETWORK_CONCURRENCY", "16")))
)


def fail(message: str) -> None:
    print(f"NIGHT SIGNAL CORE FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"missing file: {path}")
    except json.JSONDecodeError as exc:
        fail(f"invalid JSON: {path}: {exc}")
    if not isinstance(value, dict):
        fail(f"expected object: {path}")
    return value


@functools.lru_cache(maxsize=1)
def configured_category_contracts() -> dict[str, dict[str, Any]]:
    coverage = load_object(COVERAGE_CONFIG)
    return {
        str(category["label"]): category
        for category in coverage.get("categories", [])
        if isinstance(category, dict) and isinstance(category.get("label"), str)
    }


PUBLISHER_ACCESS_TIER_RANK = {
    "open": 0,
    "open_or_mixed": 1,
    "mixed": 2,
    "search_or_mixed": 3,
    "restricted_or_mixed": 4,
    "restricted": 5,
}


def publisher_access_rank(publisher: dict[str, Any]) -> int:
    return PUBLISHER_ACCESS_TIER_RANK.get(
        str(publisher.get("access_tier", "")), 9
    )


@functools.lru_cache(maxsize=1)
def configured_discovery_publishers() -> dict[str, list[dict[str, Any]]]:
    """Load vetted publishers without turning every home page into a daily seed."""
    value = load_object(PUBLISHER_PORTFOLIO)
    publishers = value.get("publishers")
    if not isinstance(publishers, list):
        fail("publisher portfolio publishers must be a list")
    configured = configured_category_contracts()
    by_category: dict[str, list[dict[str, Any]]] = {
        label: [] for label in configured
    }
    seen_labels: set[str] = set()
    seen_urls: set[str] = set()
    allowed_access_tiers = {
        "open",
        "open_or_mixed",
        "mixed",
        "search_or_mixed",
        "restricted_or_mixed",
        "restricted",
    }
    for publisher in publishers:
        if not isinstance(publisher, dict):
            fail("publisher portfolio contains an invalid entry")
        label = str(publisher.get("label", "")).strip()
        url = str(publisher.get("url", "")).strip()
        source_class = str(publisher.get("source_class", "")).strip()
        access_tier = str(publisher.get("access_tier", "")).strip()
        roles = publisher.get("roles")
        categories = publisher.get("categories")
        topic_ids_by_category = publisher.get("topic_ids_by_category", {})
        try:
            priority = int(publisher.get("search_priority", 99))
        except (TypeError, ValueError):
            fail(f"publisher portfolio has invalid priority: {label or url}")
        if (
            not label
            or not normalized_source_host(url)
            or source_class not in EDITOR_TRUSTED_SOURCE_CLASSES
            or access_tier not in allowed_access_tiers
            or not isinstance(roles, list)
            or not roles
            or any(not isinstance(role, str) or not role.strip() for role in roles)
            or not isinstance(categories, list)
            or not categories
            or not isinstance(topic_ids_by_category, dict)
            or priority < 1
        ):
            fail(f"publisher portfolio has invalid entry: {label or url}")
        if label in seen_labels or url in seen_urls:
            fail(f"publisher portfolio has duplicate entry: {label or url}")
        seen_labels.add(label)
        seen_urls.add(url)
        unknown = {str(category) for category in categories} - set(configured)
        if unknown:
            fail(
                f"publisher portfolio has unknown categories for {label}: "
                + ", ".join(sorted(unknown))
            )
        for mapped_category, topic_ids in topic_ids_by_category.items():
            if mapped_category not in categories:
                fail(
                    f"publisher topic map references an unassigned category: "
                    f"{label}/{mapped_category}"
                )
            configured_topic_ids = {
                str(topic.get("id"))
                for topic in configured[str(mapped_category)].get(
                    "watch_topics", []
                )
                if isinstance(topic, dict) and topic.get("id")
            }
            if (
                not isinstance(topic_ids, list)
                or not topic_ids
                or any(
                    not isinstance(topic_id, str)
                    or topic_id not in configured_topic_ids
                    for topic_id in topic_ids
                )
            ):
                fail(
                    f"publisher topic map has invalid watch topics: "
                    f"{label}/{mapped_category}"
                )
        normalized = {
            **publisher,
            "label": label,
            "url": url,
            "source_class": source_class,
            "source_role": "independent_media_or_data",
            "search_priority": priority,
        }
        for category in categories:
            by_category[str(category)].append(normalized)
    for publishers_for_category in by_category.values():
        publishers_for_category.sort(
            key=lambda publisher: (
                int(publisher["search_priority"]),
                publisher_access_rank(publisher),
                str(publisher["label"]),
            )
        )
    for category_label, category in configured.items():
        required_roles = {
            str(role)
            for role in category.get("required_discovery_roles", [])
            if str(role).strip()
        }
        configured_roles = {
            str(role)
            for publisher in by_category[category_label]
            for role in publisher.get("roles", [])
            if str(role).strip()
        }
        missing_roles = required_roles - configured_roles
        if missing_roles:
            fail(
                f"publisher portfolio is missing required discovery roles for "
                f"{category_label}: {', '.join(sorted(missing_roles))}"
            )
    return by_category


@functools.lru_cache(maxsize=1)
def configured_depth_publishers() -> dict[str, list[dict[str, Any]]]:
    """Merge the research portfolio with trusted Web seeds for depth search.

    Seed registration already represents an explicit source decision. Reusing
    those domains here prevents a specialist such as Billboard Japan,
    SpaceNews, or Trading Economics from being checked as a home page but then
    omitted from the article-level recovery search.
    """
    portfolio = configured_discovery_publishers()
    source_categories = load_object(SOURCE_CONFIG).get("categories", {})
    merged: dict[str, list[dict[str, Any]]] = {}
    for category_label in configured_category_contracts():
        by_host: dict[str, dict[str, Any]] = {
            normalized_source_host(publisher.get("url")): dict(publisher)
            for publisher in portfolio.get(category_label, [])
            if normalized_source_host(publisher.get("url"))
        }
        seeds = (
            source_categories.get(category_label, [])
            if isinstance(source_categories, dict)
            else []
        )
        for source in seeds if isinstance(seeds, list) else []:
            if (
                not isinstance(source, dict)
                or source.get("channel") != "web"
                or source.get("source_role") != "independent_media_or_data"
                or source.get("source_class") not in EDITOR_TRUSTED_SOURCE_CLASSES
            ):
                continue
            host = normalized_source_host(source.get("url"))
            if not host or host in by_host:
                continue
            depth_topic_ids = source.get("depth_topic_ids", [])
            allowed_topic_ids = {
                str(topic.get("id"))
                for topic in configured_category_contracts()[category_label].get(
                    "watch_topics", []
                )
                if isinstance(topic, dict) and topic.get("id")
            }
            if (
                not isinstance(depth_topic_ids, list)
                or any(
                    not isinstance(topic_id, str)
                    or topic_id not in allowed_topic_ids
                    for topic_id in depth_topic_ids
                )
            ):
                fail(
                    f"registered depth publisher has invalid topics: "
                    f"{category_label}/{source.get('label', source.get('url', ''))}"
                )
            by_host[host] = {
                **source,
                "access_tier": "open_or_mixed",
                "search_priority": 1,
                "roles": ["registered_seed_depth"],
                "categories": [category_label],
                "topic_ids_by_category": (
                    {category_label: list(depth_topic_ids)}
                    if depth_topic_ids
                    else {}
                ),
            }
        merged[category_label] = sorted(
            by_host.values(),
            key=lambda publisher: (
                int(publisher.get("search_priority", 99)),
                str(publisher.get("source_class")) != "specialist_media",
                publisher_access_rank(publisher),
                str(publisher.get("label", "")),
            ),
        )
    return merged


def discovery_publishers_for_topic(
    category_label: str,
    topic_id: str,
) -> list[dict[str, Any]]:
    """Prefer specialists explicitly matched to the weak topic, with fallback."""
    publishers = configured_depth_publishers().get(category_label, [])
    matched = [
        publisher
        for publisher in publishers
        if topic_id
        in publisher.get("topic_ids_by_category", {}).get(category_label, [])
    ]
    if matched:
        return sorted(
            matched,
            key=lambda publisher: (
                str(publisher.get("source_class")) != "specialist_media",
                len(
                    publisher.get("topic_ids_by_category", {}).get(
                        category_label, []
                    )
                ),
                int(publisher.get("search_priority", 99)),
                publisher_access_rank(publisher),
                str(publisher.get("label", "")),
            ),
        )
    return sorted(
        publishers,
        key=lambda publisher: (
            int(publisher["search_priority"]),
            str(publisher.get("source_class")) != "specialist_media",
            publisher_access_rank(publisher),
            str(publisher["label"]),
        ),
    )


@functools.lru_cache(maxsize=1)
def configured_official_depth_sources() -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Index official seed domains that should join topic-specific depth search."""
    configured = configured_category_contracts()
    categories = load_object(SOURCE_CONFIG).get("categories", {})
    indexed: dict[str, dict[str, list[dict[str, Any]]]] = {
        label: {} for label in configured
    }
    if not isinstance(categories, dict):
        fail("source config categories must be an object")
    for category_label, sources in categories.items():
        if category_label not in configured or not isinstance(sources, list):
            continue
        allowed_topics = {
            str(topic.get("id"))
            for topic in configured[category_label].get("watch_topics", [])
            if isinstance(topic, dict) and topic.get("id")
        }
        for source in sources:
            if not isinstance(source, dict):
                continue
            topic_ids = source.get("depth_topic_ids", [])
            if not topic_ids:
                continue
            if source.get("source_role") != "primary_or_official":
                continue
            if (
                source.get("channel") != "web"
                or not isinstance(topic_ids, list)
                or any(
                    not isinstance(topic_id, str)
                    or topic_id not in allowed_topics
                    for topic_id in topic_ids
                )
                or not normalized_source_host(source.get("url"))
            ):
                fail(
                    f"official depth source has invalid topics: "
                    f"{category_label}/{source.get('label', source.get('url', ''))}"
                )
            for topic_id in topic_ids:
                indexed[category_label].setdefault(str(topic_id), []).append(source)
    return indexed


SOURCE_AUTHORITY_RANK = {
    "official": 5,
    "official_dataset": 5,
    "major_media": 4,
    "specialist_media": 3,
    "sns_x": 2,
    "youtube_video": 2,
    "social": 1,
    "discovered_media": 0,
}
EDITOR_TRUSTED_SOURCE_CLASSES = {
    "official",
    "official_dataset",
    "major_media",
    "specialist_media",
}


def normalized_source_host(value: Any) -> str:
    parsed = urllib.parse.urlparse(str(value or ""))
    host = (parsed.hostname or "").casefold().removeprefix("www.")
    return host.rstrip(".")


def source_host_matches(candidate: str, allowed: str) -> bool:
    return bool(
        candidate
        and allowed
        and (
            candidate == allowed
            or candidate.endswith(f".{allowed}")
            or allowed.endswith(f".{candidate}")
        )
    )


def record_matches_allowed_hosts(
    record: dict[str, Any],
    allowed_hosts: list[str],
) -> bool:
    """Enforce targeted search domains after the search provider responds."""
    normalized_allowed = [
        normalized_source_host(f"https://{host}")
        for host in allowed_hosts
        if normalized_source_host(f"https://{host}")
    ]
    if not normalized_allowed:
        return True
    candidates = {
        normalized_source_host(record.get("url")),
        normalized_source_host(record.get("publisher_url")),
    } - {""}
    return any(
        source_host_matches(candidate, allowed)
        for candidate in candidates
        for allowed in normalized_allowed
    )


@functools.lru_cache(maxsize=1)
def configured_source_profiles() -> dict[str, tuple[str, str]]:
    """Index configured publishers so RSS discoveries inherit source authority."""
    categories = load_object(SOURCE_CONFIG).get("categories")
    if not isinstance(categories, dict):
        fail("source config categories must be an object")
    profiles: dict[str, tuple[str, str]] = {}
    # An index registers a discovery route, not authority over all historical
    # items from that host. Directly fetched articles carry their own class.
    from night_signal_media import ROUTES
    source_groups = [[s for s in group if not isinstance(s, dict) or s.get("url") not in ROUTES]
                     for group in categories.values()] + [
        [
            publisher
            for publishers in configured_discovery_publishers().values()
            for publisher in publishers
        ]
    ]
    for sources in source_groups:
        if not isinstance(sources, list):
            continue
        for source in sources:
            if not isinstance(source, dict):
                continue
            host = normalized_source_host(source.get("url"))
            source_class = str(source.get("source_class", ""))
            source_role = str(source.get("source_role", ""))
            if not host or not source_class:
                continue
            existing = profiles.get(host)
            if (
                existing is None
                or SOURCE_AUTHORITY_RANK.get(source_class, 0)
                > SOURCE_AUTHORITY_RANK.get(existing[0], 0)
            ):
                profiles[host] = (source_class, source_role)
    return profiles


@functools.lru_cache(maxsize=2048)
def configured_source_profile_for_hosts(
    candidates: tuple[str, ...],
) -> tuple[str, str] | None:
    for candidate in candidates:
        matches = [
            profile
            for host, profile in configured_source_profiles().items()
            if candidate == host
            or candidate.endswith(f".{host}")
            or host.endswith(f".{candidate}")
        ]
        if matches:
            return max(
                matches,
                key=lambda profile: SOURCE_AUTHORITY_RANK.get(profile[0], 0),
            )
    return None


def configured_source_profile(record: dict[str, Any]) -> tuple[str, str] | None:
    candidates = tuple(
        sorted(
            {
                host
                for host in (
                    normalized_source_host(record.get("url")),
                    normalized_source_host(record.get("publisher_url")),
                )
                if host
            }
        )
    )
    return configured_source_profile_for_hosts(candidates)


def effective_source_class(record: dict[str, Any]) -> str:
    source_class = str(record.get("source_class", ""))
    if source_class and source_class != "discovered_media":
        return source_class
    configured = configured_source_profile(record)
    return configured[0] if configured is not None else source_class


def effective_source_role(record: dict[str, Any]) -> str:
    configured = configured_source_profile(record)
    if configured is not None:
        return configured[1]
    return str(record.get("source_role", ""))


def record_has_trusted_editor_source(record: dict[str, Any]) -> bool:
    return effective_source_class(record) in EDITOR_TRUSTED_SOURCE_CLASSES


@functools.lru_cache(maxsize=1)
def configured_category_identity_terms() -> dict[str, tuple[str, ...]]:
    configured: dict[str, tuple[str, ...]] = {}
    for label, category in configured_category_contracts().items():
        try:
            terms = evidence_contract.category_identity_terms(category)
        except evidence_contract.EvidenceContractError as exc:
            fail(str(exc))
        configured[label] = terms
    return configured


def category_identity_terms(category_label: str) -> tuple[str, ...]:
    return configured_category_identity_terms().get(category_label, ())


class VisibleTextParser(HTMLParser):
    HIDDEN_TAGS = {
        "script",
        "style",
        "noscript",
        "svg",
        "nav",
        "footer",
        "aside",
        "dialog",
        "form",
        "button",
        "select",
        "option",
    }

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden_depth = 0

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag in self.HIDDEN_TAGS:
            self.hidden_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN_TAGS and self.hidden_depth:
            self.hidden_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden_depth:
            text = " ".join(data.split())
            if text:
                self.parts.append(text)


class ArticleContainerParser(HTMLParser):
    HIDDEN_TAGS = VisibleTextParser.HIDDEN_TAGS
    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    CONTAINER_RE = re.compile(
        r"(?:article|entry|post|story|news)[_-]?(?:body|content)|"
        r"(?:body|content)[_-]?(?:article|entry|post|story|news)",
        re.I,
    )

    def __init__(self, *, full=False) -> None:
        super().__init__()
        self.full = full
        self.depth = 0
        self.hidden_depth = 0
        self.current: list[str] = []
        self.candidates: list[str] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if self.depth:
            if tag not in self.VOID_TAGS:
                self.depth += 1
            if tag in self.HIDDEN_TAGS:
                self.hidden_depth += 1
            return
        values = dict(attrs)
        identity = " ".join(
            str(values.get(name) or "") for name in ("id", "class")
        )
        if tag == "article" or self.CONTAINER_RE.search(identity):
            self.depth = 1
            self.hidden_depth = 0
            self.current = []

    def handle_endtag(self, tag: str) -> None:
        if not self.depth:
            return
        if tag in self.HIDDEN_TAGS and self.hidden_depth:
            self.hidden_depth -= 1
        self.depth -= 1
        if self.depth == 0:
            source = " ".join(self.current)
            text = compact_text(source, max(8000,len(source)) if self.full else 8000)
            if text:
                self.candidates.append(text)
            self.current = []

    def handle_startendtag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag not in self.VOID_TAGS:
            self.handle_starttag(tag, attrs)
            self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if self.depth and not self.hidden_depth:
            text = " ".join(data.split())
            if text:
                self.current.append(text)

    def text(self) -> str:
        return max(self.candidates, key=len, default="")


def compact_text(value: str, limit: int = 1600) -> str:
    return " ".join(html.unescape(value).split())[:limit]


def html_fragment_text(value: str, limit: int = 1600) -> str:
    parser = VisibleTextParser()
    try:
        parser.feed(html.unescape(value))
        parser.close()
    except (ValueError, TypeError):
        return compact_text(value, limit)
    return compact_text(" ".join(parser.parts), limit)


def structured_article_text(value: str, *, full=False) -> tuple[str, str] | None:
    articles: list[dict[str, Any]] = []

    def visit(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                visit(child)
            return
        if not isinstance(node, dict):
            return
        raw_type = node.get("@type")
        types = raw_type if isinstance(raw_type, list) else [raw_type]
        if any(
            str(kind).lower() in {"article", "newsarticle", "reportagenewsarticle"}
            for kind in types
        ):
            articles.append(node)
        for child in node.values():
            if isinstance(child, (dict, list)):
                visit(child)

    for match in re.finditer(
        r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
        value,
        flags=re.I | re.S,
    ):
        try:
            visit(json.loads(html.unescape(match.group(1))))
        except (json.JSONDecodeError, TypeError):
            continue
    if not articles:
        return None
    article = max(
        articles,
        key=lambda item: len(
            str(item.get("articleBody") or item.get("description") or "")
        ),
    )
    title = compact_text(str(article.get("headline") or article.get("name") or ""), 220)
    body_source = " ".join(str(part) for part in (article.get("description"),article.get("articleBody")) if part)
    body = compact_text(body_source, max(8000,len(body_source)) if full else 8000)
    return (title, body) if title and len(body) >= 60 else None


def normalized_topic_key(*values: Any) -> str:
    text = " ".join(str(value or "") for value in values)
    text = re.sub(r"\s+執筆(?:\s+[-–—].*)?$", " ", text)
    text = re.sub(r"\s+[-–—]\s+[^。]{1,120}$", " ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"\b20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}\b", " ", text)
    text = re.sub(r"\b(?:today|yesterday|latest|breaking)\b", " ", text, flags=re.I)
    text = re.sub(r"[^\w一-龥ぁ-んァ-ンー%％$]+", " ", text.lower())
    stopwords = {
        "news",
        "latest",
        "update",
        "updates",
        "発表",
        "速報",
        "ニュース",
        "最新",
        "確認",
        "について",
    }
    tokens = [token for token in text.split() if token and token not in stopwords]
    return " ".join(tokens[:14])


def record_cluster_key(record: dict[str, Any]) -> str:
    return normalized_topic_key(record.get("title"))


def cluster_seen(seen: set[str], key: str) -> bool:
    if not key:
        return False
    return any(
        key == value
        or (len(key) >= 12 and value.startswith(key))
        or (len(value) >= 12 and key.startswith(value))
        for value in seen
    )


def same_material_event(left: Any, right: Any) -> bool:
    def normalize_number_words(value: Any) -> str:
        return re.sub(
            r"\b(?:" + "|".join(ENGLISH_NUMBER_WORD_VALUES) + r")\b",
            lambda match: str(
                ENGLISH_NUMBER_WORD_VALUES[match.group(0).lower()]
            ),
            str(value),
            flags=re.I,
        )

    normalized_left = unicodedata.normalize("NFKC", normalize_number_words(left))
    normalized_right = unicodedata.normalize("NFKC", normalize_number_words(right))
    explainer_pattern = re.compile(
        r"(?:とは|使い方|料金|違い|徹底解説|\bwhat is\b|\bhow to\b|"
        r"\bexplained\b|\bguide\b)",
        re.I,
    )
    left_explainer = explainer_pattern.search(normalized_left)
    right_explainer = explainer_pattern.search(normalized_right)
    if left_explainer and right_explainer:
        left_subject = normalized_left[: left_explainer.start()]
        right_subject = normalized_right[: right_explainer.start()]
        if (
            left_subject.strip()
            and right_subject.strip()
            and not state_contract.materially_same_fact(
                left_subject,
                right_subject,
            )
            and state_contract.text_overlap(left_subject, right_subject) == 0
        ):
            return False
    left_signature = state_contract.copy_signature(normalized_left)
    right_signature = state_contract.copy_signature(normalized_right)
    if not left_signature or not right_signature:
        return False
    shorter, longer = sorted(
        (left_signature, right_signature),
        key=len,
    )
    if shorter != longer and len(shorter) < 12 and len(longer) >= len(shorter) * 2:
        return False
    left_ngrams = {
        left_signature[index : index + 3]
        for index in range(max(0, len(left_signature) - 2))
    }
    right_ngrams = {
        right_signature[index : index + 3]
        for index in range(max(0, len(right_signature) - 2))
    }
    similarity = (
        len(left_ngrams & right_ngrams) / min(len(left_ngrams), len(right_ngrams))
        if left_ngrams and right_ngrams
        else 0.0
    )
    shared_ngrams = left_ngrams & right_ngrams
    shared_numbers = {
        value
        for value in numeric_claims(normalized_left) & numeric_claims(normalized_right)
        if not 1900 <= value <= 2100
    }
    left_ascii_terms = {
        term.casefold()
        for term in re.findall(r"[A-Za-z][A-Za-z0-9.-]{2,}", normalized_left)
    }
    right_ascii_terms = {
        term.casefold()
        for term in re.findall(r"[A-Za-z][A-Za-z0-9.-]{2,}", normalized_right)
    }
    shared_ascii_terms = left_ascii_terms & right_ascii_terms
    shared_version_terms = {
        term
        for term in shared_ascii_terms
        if re.search(r"\d", term) and ("." in term or "-" in term)
    }
    ascii_event_stopwords = {
        "announce",
        "announced",
        "announcement",
        "launch",
        "launched",
        "release",
        "released",
        "releases",
        "update",
        "updated",
        "model",
        "models",
        "series",
        "official",
        "formally",
        "new",
        "the",
        "and",
        "for",
        "from",
        "with",
    }
    left_unique_subjects = {
        term
        for term in left_ascii_terms - shared_ascii_terms
        if term not in ascii_event_stopwords and not re.search(r"\d", term)
    }
    right_unique_subjects = {
        term
        for term in right_ascii_terms - shared_ascii_terms
        if term not in ascii_event_stopwords and not re.search(r"\d", term)
    }
    if (
        shared_version_terms
        and min(len(left_unique_subjects), len(right_unique_subjects)) >= 1
        and max(len(left_unique_subjects), len(right_unique_subjects)) >= 3
    ):
        return False
    return (
        state_contract.materially_same_fact(normalized_left, normalized_right)
        or (
            state_contract.text_overlap(normalized_left, normalized_right) >= 2
            and similarity >= 0.4
        )
        or (bool(shared_numbers) and len(shared_ngrams) >= 4)
        or (
            len(shared_ascii_terms) >= 3
            and bool(PUBLICATION_EVENT_RE.search(normalized_left))
            and bool(PUBLICATION_EVENT_RE.search(normalized_right))
        )
        or (
            similarity >= 0.62
            and len(shared_ngrams) >= 8
            and bool(PUBLICATION_EVENT_RE.search(normalized_left))
            and bool(PUBLICATION_EVENT_RE.search(normalized_right))
        )
    )


def cluster_priority(
    record: dict[str, Any],
    category: dict[str, Any],
) -> tuple[int, int, str]:
    title = str(record.get("title", ""))
    excerpt = str(record.get("excerpt", ""))
    text = f"{title} {excerpt}"
    score = SOURCE_AUTHORITY_RANK.get(effective_source_class(record), 0) * 4
    score += 5 * record_has_material_body(record_public_title(record), record)
    score += 2 * (effective_source_role(record) == "primary_or_official")
    if any(
        str(term).lower() in text.lower()
        for topic in category.get("watch_topics", [])
        if isinstance(topic, dict)
        for term in topic.get("terms", [])[:8]
    ):
        score += 3
    if record.get("published_date"):
        score += 1
    if str(record.get("publisher_url", "")).startswith(("http://", "https://")):
        score += 1
    return score, min(len(excerpt), 8000), compact_text(title or excerpt, 160)


def exact_fact_subset(record, existing, issue_date):
    """Discard a repeated source only if every retained body fact and title is identical."""
    if record_public_title(record) != record_public_title(existing):
        return False
    facts = {f["text"] for f in editor_source_fact_inventory("e", record, issue_date)}
    other = {f["text"] for f in editor_source_fact_inventory("e", existing, issue_date)}
    return bool(facts) and facts <= other


def select_clustered_evidence(
    category: dict[str, Any],
    records: list[dict[str, Any]],
    issue_date: str = "",
) -> list[dict[str, Any]]:
    observed = [record for record in records if record.get("observed")]
    clustered: dict[str, list[dict[str, Any]]] = {}
    for record in observed:
        key = record_cluster_key(record)
        if not key:
            key = str(record.get("url", ""))
        clustered.setdefault(key, []).append(record)
    selected: list[dict[str, Any]] = []
    for group in clustered.values():
        ranked = sorted(
            group,
            key=lambda record: cluster_priority(record, category),
            reverse=True,
        )
        hosts: set[str] = set()
        source_classes: set[str] = set()
        for record in ranked:
            host = normalized_source_host(
                record.get("publisher_url") or record.get("url")
            )
            source_class = effective_source_class(record)
            if any(
                (exact_fact_subset(record, existing, issue_date) if lossless_fact_policy(issue_date) else state_contract.materially_same_fact(
                    editor_source_text(record, 2400),
                    editor_source_text(existing, 2400),
                ))
                for existing in selected
                if (record_cluster_key(existing) or str(existing.get("url", "")))
                == (record_cluster_key(record) or str(record.get("url", "")))
            ):
                continue
            if (
                hosts
                and source_class in source_classes
                and not record_has_material_body(record_public_title(record), record)
            ):
                continue
            selected.append(record)
            if host:
                hosts.add(host)
            source_classes.add(source_class)
    records_by_score = sorted(
        selected,
        key=lambda record: cluster_priority(record, category),
        reverse=True,
    )
    return records_by_score


def record_from_expanded_scope(record: dict[str, Any]) -> bool:
    """Identify Evidence introduced by an explicit scope expansion."""
    return bool(record.get("official_scope")) or any(
        str(query_id).startswith("horizon:local-language:")
        for query_id in record.get("discovery_query_ids", [])
    )


PUBLIC_COPY_REPLACEMENTS = [
    (
        r"(?:調査|探索|監視|収集)"
        r"(?:方法|経路|方針|対象|チャネル|チャンネル)",
        "関連情報",
    ),
    (
        r"(?:採用|掲載|公開)(?:判断|基準|可否|候補)",
        "重要性",
    ),
    (
        r"(?:見る|追う|確認する|収集する)必要がある",
        "今後の変化が重要となる",
    ),
]
GENERIC_IMPORTANCE_RE = re.compile(
    r"重要更新として一覧に残す|変化を広めに把握|関連テーマは|出典日付は"
)
PUBLIC_TERM_REPLACEMENTS = {
    "位置づけ": "意味",
    "競争軸": "競争の焦点",
    "更新局面": "変化",
    "IR文脈": "企業情報",
    "確認して": "確認され",
    "拾う": "捉える",
    "導線": "手段",
    "点検": "確認",
    "一次資料": "公式資料",
    "一次更新": "公式発表",
    "補助線": "背景",
}


def reader_facing_text(value: Any, limit: int = 1600) -> str:
    text = compact_text(str(value), limit)
    text = re.sub(r"<[^>]+>", " ", text)
    text = state_contract.PUBLISHER_SUFFIX_RE.sub("", text)
    text = state_contract.DOMAIN_RE.sub("", text)
    text = re.sub(r"[「『]\s*[」』]", "", text)
    text = text.strip(" -–—|｜")
    for pattern, replacement in PUBLIC_COPY_REPLACEMENTS:
        text = re.sub(pattern, replacement, text)
    for term in state_contract.PUBLIC_COPY_FORBIDDEN_TERMS:
        if term in text:
            text = text.replace(term, PUBLIC_TERM_REPLACEMENTS.get(term, ""))
    return compact_text(text, limit)


TRAILING_MEDIA_CREDIT_RE = re.compile(
    r"\s*[（(](?:フィスコ|音楽ナタリー|BASKET COUNT|共同通信|時事通信|Reuters|ロイター)[）)]$",
    re.I,
)


def record_public_title(record: dict[str, Any]) -> str:
    raw = compact_text(str(record.get("title", "")), 500)
    label = compact_text(str(record.get("label", "")), 120)
    if label:
        raw = re.sub(
            rf"\s[-–—]\s*{re.escape(label)}(?:\s[-–—].*)?$",
            "",
            raw,
            flags=re.I,
        )
    raw = re.sub(r"\s+執筆$", "", raw)
    raw = re.sub(r"\s[-–—]\s*エキスパート$", "", raw)
    raw = re.sub(r"(?:\s*[|｜]\s*)?ニュースリリース$", "", raw)
    raw = TRAILING_MEDIA_CREDIT_RE.sub("", raw)
    return reader_facing_text(raw, 180)


def useful_fact(fact: str, category_label: str) -> bool:
    text = reader_facing_text(fact, 500)
    if GENERIC_IMPORTANCE_RE.search(text) or state_contract.material_fact_violations(text):
        return False
    if category_label and f"{category_label}の重要更新として確認" in text:
        return False
    return True


def reader_public_copy_ok(text: str, *, kind: str) -> bool:
    return not state_contract.public_render_copy_violations(text, kind=kind)


F1_DIRECT_RE = re.compile(
    r"(?<![A-Za-z0-9])F1(?![A-Za-z0-9])|\bFormula\s*(?:1|One)\b|フォーミュラ1|"
    r"ADUO|パワーユニット|グリッド降格|ポールポジション", re.I
)
F1_NON_COMPETITION_RE = re.compile(
    r"MotoGP|モトGP|ロードレース|道路安全|Road Safety Index|"
    r"(?<![A-Za-z0-9])F[23](?![A-Za-z0-9])|\bFormula [23]\b|"
    r"IndyCar|インディカー|NASCAR|WRC|ラリー選手権|WEC|耐久選手権|Formula E|フォーミュラE",
    re.I,
)
F1_SEAT_CHANGE_RE = re.compile(
    r"F1.{0,45}(?:昇格|参戦|起用|デビュー|契約|シート)|"
    r"(?:昇格|参戦|起用|デビュー).{0,30}F1|"
    r"\b(?:F1|Formula 1)\b.{0,60}\b(?:seat|promotion|debut|signs|contract)\b",
    re.I,
)
F1_PU_TECH_RE = re.compile(
    r"\b(?:power unit|PU|ERS|MGU-K|gearbox|energy recovery|combustion|engine|drivetrain)\b|"
    r"パワーユニット|エンジン|回生|ギアボックス|駆動系|電力配分", re.I
)
F1_HONDA_ASTON_RE = re.compile(r"Honda|ホンダ|Aston Martin|アストンマーティン|HRC", re.I)
F1_REG_TECH_RE = re.compile(
    r"規則|規制|ルール|技術指令|予算上限|空力試験|空力開発|開発制限|ADUO|"
    r"\b(?:regulations?|technical directive|cost cap|aerodynamic testing|development restrictions?)\b",
    re.I,
)
F1_MINOR_ENFORCEMENT_RE = re.compile(
    r"ピットレーン.{0,35}(?:速度|違反|罰金)|"
    r"\bpit[- ]lane\b.{0,70}\b(?:speed|speeding|fine|infringement)\b|"
    r"\b(?:fined|fine)\b.{0,60}\bpit[- ]lane\b",
    re.I,
)
F1_MATERIAL_SANCTION_RE = re.compile(
    r"グリッド降格|失格|出場停止|選手権ポイント|ポイント剥奪|予算上限|空力試験|"
    r"\b(?:grid penalty|grid drop|disqualif\w*|championship points|cost cap|aerodynamic testing)\b",
    re.I,
)


def f1_subject_relevant(title: str, summary: str = "") -> bool:
    """Require an actual F1 subject, rather than an incidental FIA or driver mention."""
    if F1_NON_COMPETITION_RE.search(title) and not F1_SEAT_CHANGE_RE.search(title):
        return False
    if ENTITY_SCOPE_NOISE_RE["F1"].search(title) and not F1_SEAT_CHANGE_RE.search(title):
        return False
    if F1_DIRECT_RE.search(title):
        return True
    if F1_COMPETITION_IDENTITY_RE.search(title) and (
        re.search(r"\b(?:GP|grand prix|qualifying|race|pit|FP[123]|grid|chassis|aero\w*|championship|power unit|cost cap|driver|penalis\w*|penaliz\w*|technical directive)\b", title, re.I)
        or F1_DIRECT_RE.search(summary[:600])
    ):
        return True
    if F1_REG_TECH_RE.search(title) and re.search(r"\bFIA\b", title, re.I) and F1_DIRECT_RE.search(summary[:600]):
        return True
    # Japanese team names are ambiguous outside F1; require competition context.
    if re.search(r"アストンマーティン|メルセデス|フェラーリ|マクラーレン|レッドブル|ウィリアムズ|アロンソ|ラッセル|ノリス|フェルスタッペン", title):
        if re.search(r"GP|予選|決勝|グリッド|フリー走行|PU|パワーユニット|空力|選手権|予算上限|レース", title, re.I):
            return True
        if F1_DIRECT_RE.search(summary[:600]):
            return True
    return bool(
        F1_HONDA_ASTON_RE.search(title)
        and F1_PU_TECH_RE.search(title)
        and F1_DIRECT_RE.search(summary[:600])
    )


def f1_minor_item(title: str, summary: str = "") -> bool:
    return bool(
        F1_MINOR_ENFORCEMENT_RE.search(title)
        and not F1_MATERIAL_SANCTION_RE.search(f"{title} {summary[:1000]}")
    )


NORTH_AMERICA_CAPEX_TITLE_RE = re.compile(
    r"\b(?:invest(?:s|ing|ments?)?|capex)\b|設備投資|建設投資|投資計画|大量投資|大型投資",
    re.I,
)
NORTH_AMERICA_CAPEX_REGION_RE = re.compile(
    r"\b(?:United States|North America|USA|Canada|Mexico|Arizona|County, Georgia|"
    r"Indiana|Iowa|Ohio|Oregon|Texas|Virginia|Wyoming|Québec|Quebec|Ontario)\b|\bU\.S\.(?!\w)|"
    r"米国|アメリカ|カナダ|メキシコ",
    re.I,
)
NORTH_AMERICA_CAPEX_BODY_RE = re.compile(
    r"\b(?:data cent(?:er|re)s?|semiconductor fab(?:rication)?|chip factor(?:y|ies))\b|"
    r"データセンター|半導体工場",
    re.I,
)
NORTH_AMERICA_CAPEX_SCALE_RE = re.compile(
    r"\$\s*\d[\d,.]*\s*(?:billion|bn)\b|\d[\d,.]*\s*(?:億|兆)(?:円|ドル)",
    re.I,
)


def north_america_infrastructure_investment(title: str, body: str) -> bool:
    # Capex is an existing watch topic; keep major physical projects, not
    # company/product mentions in an unrelated headline or navigation.
    lead = body[:1000]
    return bool(
        NORTH_AMERICA_CAPEX_TITLE_RE.search(title)
        and NORTH_AMERICA_CAPEX_REGION_RE.search(title)
        and NORTH_AMERICA_CAPEX_BODY_RE.search(f"{title} {lead}")
        and NORTH_AMERICA_CAPEX_SCALE_RE.search(f"{title} {lead}")
    )


def category_identity_ok(category_label: str, title: str, summary: str) -> bool:
    category = configured_category_contracts().get(category_label, {})
    if category_label == "F1":
        return f1_subject_relevant(title, summary)
    if category_label == "OpenAI" and ENTITY_SCOPE_NOISE_RE["OpenAI"].search(title):
        return False
    if not category.get("allow_sports_results", False) and SPORTS_RESULT_RE.search(title):
        return False
    if category_label == "北米経済" and north_america_infrastructure_investment(title, summary):
        return True
    terms = category_identity_terms(category_label)
    if not terms:
        return True
    if category_label == "アジア経済" and ai_control_material_title(title) and AI_CONTROL_REGION_RE.search(f"{title} {summary}"):
        return True
    text = f"{title} {summary}".lower()
    if category_label == "F1" and F1_COMPETITION_IDENTITY_RE.search(text):
        return True
    return any(term.lower() in text for term in terms)


def editor_candidate_boundary(
    category_label: str,
    title: str,
    excerpt: str,
    *,
    source_label: str = "",
) -> bool:
    """Apply the shared material-event boundary before model review."""
    text = f"{title} {excerpt}"
    return bool(
        title
        and excerpt
        and not state_contract.navigation_shell_text(text)
        and not state_contract.NO_UPDATE_ASSERTION_RE.search(text)
        and material_event_candidate(title, excerpt)
        and category_identity_ok(category_label, title if category_label == "F1" else f"{source_label} {title}", excerpt)
    )


AI_CONTROL_TOPIC = "ai_compute_semiconductor_controls"
AI_CONTROL_TITLE_RE = re.compile(
    r"ASML|MATCH Act|MATCH\s*法|EUV|DUV|HBM|GPU|semiconductor|AI chips?|advanced computing|super intelligence|AI半導体|計算資源|"
    r"先端半導体|半導体製造装置|露光装置|半导体|光刻机", re.I
)
AI_CONTROL_CHANGE_RE = re.compile(
    r"export controls?|remote access|servicing|restric|licen[cs]|sanction|"
    r"MATCH\s*法|oppos|resist|\bban(?:s|ned|ning)?\b|prohibit|impos|\brules?\b|法案|規制|許可|保守|制裁|出口管制|限制",
    re.I,
)
AI_CONTROL_REGION_RE = re.compile(
    r"中国|台湾|懸念国|対日|日本|\b(?:China|Chinese|Taiwan|PRC|Macau|Singapore|Malaysia|countries of concern|Country Group D:5)\b",
    re.I,
)


def ai_control_material_title(title: str) -> bool:
    return bool(AI_CONTROL_TITLE_RE.search(title) and AI_CONTROL_CHANGE_RE.search(title))


def material_event_candidate(title: str, excerpt: str) -> bool:
    """Reject generic descriptions while preserving concrete changes and analysis."""
    title_text = reader_facing_text(title, 500)
    body_text = reader_facing_text(excerpt, 2400)
    if state_contract.GENERIC_ENTITY_OVERVIEW_RE.search(title_text):
        return False
    combined = f"{title_text} {body_text}"
    if INVESTMENT_GUIDE_RE.search(combined) or NON_NEWS_GUIDE_RE.search(combined):
        return False
    return bool(
        PUBLICATION_EVENT_RE.search(combined)
        or ai_control_material_title(title_text)
        or MATERIAL_SIGNAL_RE.search(combined)
        or SPORTS_RESULT_RE.search(combined)
        or (
            state_contract.ANALYSIS_HEADLINE_RE.search(title_text)
            and state_contract.ANALYSIS_REASONING_RE.search(body_text)
        )
    )


ARTICLE_CONTENT_END_RE = re.compile(
    r"AI・生成AIのおすすめコンテンツ|おすすめコンテンツ|"
    r"Googleで見つけやすく|(?:^|\s)関連記事(?:一覧|はこちら)?|"
    r"関連コンテンツ|もっと読むにはこちら|"
    r"Daily Debrief Newsletter|Sign up for (?:our|the) newsletter|"
    r"(?:^|\s)共有する(?:\s|$)|(?:^|\s)Related Stories(?:\s|$)",
    re.I,
)
ARTICLE_REQUIRED_FACT_TAIL_RE = re.compile(
    r"(?:^|\s)(?:Recent(?:ly)? Published|Latest (?:News|Articles|Stories)|"
    r"TOP STORIES|Related Articles|Recommended (?:Articles|Stories)|"
    r"You May (?:Also )?Like|Read Next|More (?:News|Stories|From))(?=\s|[:：]|$)|"
    r"Download (?:the )?[^。.!?]{0,80}?(?:App|Articles)(?=[\s:：。.!?]|$)|"
    r"Complete profile|Before downloading the whitepaper|"
    r"(?:Follow|Connect with) [^。.!?]{0,80}? on LinkedIn|"
    r"商品ページ|TV放送[＆&]タイムスケジュール|"
    r"[（(]了[）)]\s*(?:時事通信\s*)?(?:最近見た銘柄|ヘッドライン|マーケット指標)|"
    r"コメントを読む|本記事はニュース提供社|"
    r"すべてのコンテンツの著作権|"
    r"(?:株式会社|有限公司)\s*概要|"
    r"(?:氏|さん)[（(][^）)]{0,60}[）)]\s*19\d{2}年|"
    r"まずは一度、?ぜひ|"
    r"What to do before the window closes|"
    r"Reference\s*[:：]|NIKKEI Prime|NIKKEI BizGate|NIKKEI FT the World|フォローする\s*有料会員",
    re.I,
)
ARTICLE_OPTIONAL_REQUIRED_FACT_RE = re.compile(
    r"^実験的な機能のため、?記事本文と併せてご確認ください|"
    r"^(?:本記事|この記事)では.{0,180}(?:(?:紹介|解説|確認)(?:します|する)|"
    r"紐解(?:きます|く))|"
    r"^[A-Z][A-Za-z.'’-]+ last (?:Monday|Tuesday|Wednesday|Thursday|Friday|"
    r"Saturday|Sunday|week|month)[。.!?]?$|"
    r"^Must Read\b|"
    r"^Additional options regarding these technologies|"
    r"^(?:They|These technologies) (?:are capable of tracking|may be used|do not store|help us to know)|"
    r"^(?:本AIまとめ|内容の正確性や品質|機能の詳細に関して)|"
    r"^(?:広告\s*)?出典\b|^広告\b|"
    r"^最新のAI関連技術、?テクノロジー|"
    r"^(?:Join|Sign up for) [0-9,]+\+? readers|"
    r"^(?:詳しくはこちら|登録すると続きをお読みいただけます|NIKKEI 詳しく見る)|"
    r"^(?:本記事|ご覧頂いている記事)は.{0,120}(?:対象外|会員限定)|"
    r"^(?:おすすめ|関連記事|写真アクセスランキング|一覧ページへ|"
    r"View full biography|Related F1|All rights reserved|Website by|"
    r"ツイート\s+[^。]{0,120}執筆者の最近のレポート)|"
    r"(?:ニュースレター|NIKKEI NEWS|日経の記事利用サービス|"
    r"ホーム画面に追加|更新通知を受け取る)",
    re.I,
)
ARTICLE_CHROME_SENTENCE_RE = re.compile(
    r"印刷機能|会員登録|無料登録|ログイン|マイページ|"
    r"トップページ|タグをフォロー|著者を応援|"
    r"コメントを投稿|通報|ブロック解除|"
    r"(?:^|\s)(?:Home|Menu|Share|Subscribe|Sign up|Log in)(?:\s|$)|"
    r"cookies?|privacy policy|already a subscriber|read more",
    re.I,
)
ARTICLE_LEADING_CHROME_RE = re.compile(
    r"^.*?(?:タグをもっとみる|Tags?\s*[:：])\s*",
    re.I,
)
FIGURE_LINK_PREFIX_RE = re.compile(
    r"^【(?:図版付き記事はこちら|関連記事)】[^。！？!?]{0,280}?[）)]\s*"
)
ARTICLE_GENERIC_PURPOSE_RE = re.compile(
    r"企業ミッションとして掲げ|"
    r"(?:環境|体制|AIシステムの構築)を推進する[。．.!！?？]*$|"
    r"(?:可能性がある|期待される|見通しだ|注目される)[。．.!！?？]*$"
)
ARTICLE_EMBEDDED_ENTITY_HISTORY_RE = re.compile(
    r"20\d{2}年\d{1,2}月に(?:設立|創業)した.{0,160}"
    r"20\d{2}年\d{1,2}月\d{1,2}日.{0,120}(?:発表|公開)"
)


_DATED_NEW_LIST = re.compile(
    r"(?:^|\s)(?:[一-龥ぁ-んァ-ヶ]{1,14}の)?(?:新着一覧|新着記事一覧|最新ニュース一覧)"
    r"(?=\s+\d{1,2}/\d{1,2}\s*[(（][月火水木金土日][)）]\s+\d{1,2}:\d{2})"
)
_DATED_LIST_ENTRY = re.compile(r"\d{1,2}/\d{1,2}\s*[(（][月火水木金土日][)）]\s+\d{1,2}:\d{2}")


def dated_news_list_tail(article_text: str, start: int = 0) -> int | None:
    """Require a list heading and repeated timestamped rows before trimming."""
    for heading in _DATED_NEW_LIST.finditer(article_text, min(len(article_text), start + 35)):
        segment = article_text[heading.end():heading.end() + 500]
        if len(_DATED_LIST_ENTRY.findall(segment)) >= 2:
            return heading.start()
    return None


def article_source_window(record: dict[str, Any], *, full=False) -> str:
    """Keep the article body while dropping deterministic page chrome."""
    source = str(record.get("excerpt") or record.get("evidence") or "")
    raw = reader_facing_text(source, max(12000,len(source)) if full else 12000)
    if not raw:
        return ""
    title = record_public_title(record)
    start = 0
    leading_markers = list(
        re.finditer(r"タグをもっとみる|Tags?\s*[:：]", raw[:3000], re.I)
    )
    if leading_markers:
        start = leading_markers[-1].end()
    elif title:
        title_positions = [
            match.start()
            for match in re.finditer(re.escape(title), raw[:3000], re.I)
        ]
        if title_positions:
            start = title_positions[-1]
    author_expander = raw.find("もっと見る", start, min(len(raw), start + 1200))
    author_close = raw.find("閉じる", author_expander, min(len(raw), start + 3000))
    if author_expander >= 0 and author_close > author_expander:
        start = author_close + len("閉じる")
    related_links = raw.find("【関連リンク】", start)
    end = related_links if related_links >= 0 else len(raw)
    tail = ARTICLE_REQUIRED_FACT_TAIL_RE.search(raw, min(end, start + 120), end)
    if tail:
        end = tail.start()
    for match in ARTICLE_CONTENT_END_RE.finditer(raw, max(0, start + 120), end):
        end = match.start()
        break
    return raw[start:end].strip(" -–—|｜")


def clean_article_sentence(value: str) -> str:
    sentence = ARTICLE_LEADING_CHROME_RE.sub("", value).strip()
    sentence = FIGURE_LINK_PREFIX_RE.sub("", sentence).strip()
    sentence = re.sub(r"^[（(]Photo\s*:[^）)]*[）)]\s*", "", sentence, flags=re.I)
    return sentence.strip(" -–—|｜")


SHORT_OFFICIAL_TARIFF_FROM = "2026-12-11"
_OFFICIAL_FIXED_TARIFF_RE = re.compile(
    r"(?:通常料金|標準料金|通常価格|標準価格)(?:は|：|:)\s*(?:として)?"
    r"(?:月額|年額)\s*(?:[₹$€£¥￥]\s*[0-9][0-9,]*(?:\.[0-9]+)?|"
    r"[0-9][0-9,]*(?:\.[0-9]+)?\s*(?:円|インドルピー|ルピー|米ドル|ユーロ|ポンド))"
    r"\s*(?:です|となります)?[。.]?",
)


def short_official_tariff(record, sentence, issue_date):
    """A short official fixed fee is a fact; a paywall sales pitch is not."""
    if (issue_date < SHORT_OFFICIAL_TARIFF_FROM or record.get("article_body_policy") != "clean-body-v2"
            or not _OFFICIAL_FIXED_TARIFF_RE.fullmatch(unicodedata.normalize("NFKC", sentence))):
        return False
    # The fetched page itself must be on a configured official host.
    # Never grant authority from a publisher label or a linked publisher URL.
    url = str(record.get("url") or "")
    if not url.startswith("https://"):
        return False
    host = normalized_source_host(url)
    profile = configured_source_profile_for_hosts((host,)) if host else None
    return profile is not None and profile[1] in {"official_primary", "primary_or_official"}


def bad_article_source_fact(record, sentence, issue_date):
    violations = state_contract.source_material_fact_violations(sentence)
    # Do not waive any other restriction (markup, promotion, uncertainty).
    return bool(violations) and not (
        violations == ["too short to be a material fact"]
        and short_official_tariff(record, sentence, issue_date))


def editor_article_facts(record: dict[str, Any], *, full=False, issue_date="") -> list[str]:
    """Return the complete, article-specific confirmed-fact inventory."""
    title = record_public_title(record)
    window = article_source_window(record, full=full)
    facts: list[str] = []
    for raw_sentence in sentence_parts(window, limit=max(12000,len(window)) if full else 12000,protect_month_dates=full):
        sentence = clean_article_sentence(raw_sentence)
        visible_count = len(re.findall(r"\S", sentence))
        letter_count = len(
            re.findall(r"[A-Za-z\u3040-\u30ff\u3400-\u9fff]", sentence)
        )
        if (
            not sentence
            or not visible_count
            or letter_count / visible_count < 0.45
            or ARTICLE_CONTENT_END_RE.search(sentence)
            or ARTICLE_CHROME_SENTENCE_RE.search(sentence)
            or state_contract.DOCUMENT_EXTRACTION_NOISE_RE.search(sentence)
            or state_contract.navigation_shell_text(sentence)
            or bad_article_source_fact(record, sentence, issue_date)
            or state_contract.GENERIC_ENTITY_OVERVIEW_RE.search(sentence)
            or INVESTMENT_GUIDE_RE.search(sentence)
            or NON_NEWS_GUIDE_RE.search(sentence)
            or ARTICLE_GENERIC_PURPOSE_RE.search(sentence)
            or state_contract.materially_same_fact(title, sentence)
        ):
            continue
        if not state_contract.fact_adds_information(title, sentence):
            continue
        if (
            ARTICLE_EMBEDDED_ENTITY_HISTORY_RE.search(sentence)
            and any(
                state_contract.text_overlap(existing, sentence) >= 6
                for existing in facts
            )
        ):
            continue
        duplicate_index = next(
            (
                index
                for index, existing in enumerate(facts)
                if (existing == sentence if full else state_contract.materially_same_fact(existing, sentence))
            ),
            None,
        )
        if duplicate_index is not None:
            if state_contract.fact_specificity(sentence) > state_contract.fact_specificity(
                facts[duplicate_index]
            ):
                facts[duplicate_index] = sentence
            continue
        facts.append(sentence)
    if facts:
        return facts
    return []


MAX_EDITOR_SOURCE_FACTS = 16  # legacy sealed editions only
MAX_REQUIRED_SOURCE_FACTS_PER_EVENT = 3  # legacy baseline, not a new-edition cap
LOSSLESS_FACTS_FROM = "2026-12-02"


def lossless_fact_policy(issue_date: str) -> bool:
    return bool(issue_date and issue_date >= LOSSLESS_FACTS_FROM)
MATERIAL_QUALIFIER_RE = re.compile(
    r"条件|前提|ただし|限り|普通株|優先株|IPO価格|"
    r"subject to|contingent|provided that|only if|preferred stock|common stock",
    re.I,
)
EDITOR_SOURCE_FACT_NOISE_RE = re.compile(
    r"\[(?:Image|画像)\s*\d+[:：]|"
    r"Contact this reporter|personal email address|"
    r"こちらもおすすめ|おすすめ（自動検索）|【関連記事】|関連キーワード|"
    r"関連トピック|トピックをフォロー|有料会員限定|登録すると続きを|"
    r"権限不足|アプリで開く|ニュースレター|"
    r"購読ご契約済|購読申し込み|無料トライアル|"
    r"\bRecord Korea\b.*20\d{2}/\d{1,2}/\d{1,2}|"
    r"Download the .+ App|Performing security verification|"
    r"privacy policy|terms of use",
    re.I,
)


def editor_source_fact_is_noise(fact: str) -> bool:
    """Reject publisher chrome before it can become mandatory summary content."""
    return bool(EDITOR_SOURCE_FACT_NOISE_RE.search(fact))


def editor_required_source_fact_text(fact: str) -> str:
    """Remove chrome fragments without discarding adjacent article sentences."""
    segments = re.split(
        r"(?<=[。！？!?])\s*|(?<=\.)\s+(?=[A-Z\u3040-\u30ff\u3400-\u9fff])",
        fact,
    )
    material = [
        segment.strip()
        for segment in segments
        if segment.strip() and not editor_source_fact_is_noise(segment)
    ]
    return " ".join(material)


EDITOR_SUBSCRIPTION_SHELL_FROM = "2026-12-09"
# Require an explicit reader-access message. Subscription prices, pricing
# changes and the words "paywall" or "subscribe" alone are not this signal.
SUBSCRIPTION_ACCESS_TAIL_RE = re.compile(
    r"(?:[「『][^」』。]{1,40}[」』]などの)?他社提供記事は"
    r"(?:ご覧|お読み)いただけません(?=\s*(?:月額|年額|会員|詳しく見る|読み放題|$))"
    r"|(?:^|(?<=[。！？\n]))\s*この記事の続きは"
    r"[^。！？\n]{0,40}(?:会員登録|購読)すると(?:お読み|ご覧)いただけます"
    r"|(?:^|(?<=[.!?\n]))\s*(?:subscribe|sign in) to (?:continue reading|read the full article)"
    r"(?=$|[.!?\s])",
    re.I,
)


def strip_subscription_access_tail(value: str) -> str:
    """Remove a publisher's access prompt and its promotions, not material facts."""
    marker = SUBSCRIPTION_ACCESS_TAIL_RE.search(value)
    return value[:marker.start()].rstrip() if marker else value


def subscription_access_record(record: dict[str, Any]) -> dict[str, Any]:
    original = str(record.get("excerpt") or "")
    clean = strip_subscription_access_tail(original)
    if clean == original:
        return record
    return {**record, "excerpt": clean,
            "evidence": strip_subscription_access_tail(str(record.get("evidence") or ""))}


EDITOR_PUBLISHER_CHROME_V4_FROM = "2026-12-03"


def publisher_chrome_v4_record(record: dict[str, Any]) -> dict[str, Any]:
    """Strip only terminal chrome reproduced in actual December 2 documents.

    The policy is date-scoped at inventory creation; frozen fact IDs never move.
    Source-specific anchors preserve body text before the publisher footer.
    """
    host = urllib.parse.urlparse(str(record.get("url", ""))).hostname or ""
    patterns = {
        "openai.com": r"\b(?:20\d{2}\s+)?Author OpenAI Keep reading View all\b",
        "www.securities.io": r"(?:Elena Kovacs\s*[·・]\s*(?:Global Equities.{0,50}AI Research Agent|グローバル株式.{0,50}AIリサーチエージェント)\s+Elena Kovacs|You may like MWM)",
        "news.infoseek.co.jp": r"楽天ポイントが使える[！!]\s*(?:貯まる[！!]\s*)?人気ブランドを取り扱うファッション通販サイトです|Facebook Twitter この記事にリアクションしよう[！!]|トピックス RSS 総合 芸能 社会 スポーツ 経済 国際 IT ライフ|ランキング\s+総合 芸能 社会 スポーツ 経済 国際 IT ライフ",
    }
    pattern = patterns.get(host)
    if not pattern:
        return record
    revised = dict(record)
    for name in ("excerpt", "evidence"):
        value = str(record.get(name) or "")
        hit = re.search(pattern, value, re.I)
        if hit and hit.start() >= 120:
            revised[name] = value[:hit.start()].rstrip()
    return revised


def nonclaim_reason(text):
    """Exclude explicit access barriers and machine residue, not news about them."""
    text = " ".join(text.split())
    if re.search(r"(?:…|\.{3})\s*(?:続きを読む|記事の続きを|Read (?:more|on)\b|Copyright\s*©|©\s*20\d\d)", text, re.I):
        return "truncated_source"
    if re.fullmatch(r"(?:有料)?会員(?:（[^）]{1,35}）)?の方は.{0,50}(?:閲覧|お読み|ご覧)いただけます[。！]?", text):
        return "access_prompt"
    if re.fullmatch(r"[\w.-]*(?:DataLayer|Analytics|Tracking|Pixel)\s+Helper is (?:present|active|installed)\W*(?:Clear|Reset)?\W*", text, re.I):
        return "diagnostic"
    if re.match(r"^\[Image\s*\d*\]\(https?://", text, re.I) and re.search(
            r"(?:event_id|integration|tracking_id|pixel_id|advertiser_id)=", text, re.I):
        return "tracking_pixel"
    return ""


def source_claims(facts, issue_date):
    """Retain original evidence IDs. Never complete a cut sentence by inference."""
    if issue_date < "2026-12-31":
        return facts
    result = []
    for fact in facts:
        text = fact["text"]
        if nonclaim_reason(text):
            continue
        clean = re.sub(r"^.{0,24}メルマガのお申し込みはこちら\s+", "", text)
        clean = re.sub(r"^ADVERTISEMENT\s+", "", clean)
        if clean != text:
            if not clean.strip() or nonclaim_reason(clean) or state_contract.source_material_fact_violations(clean):
                continue
            fact = {**fact, "text": clean}
        result.append(fact)
    return result


def editor_source_fact_inventory(
    evidence_id: str,
    record: dict[str, Any],
    issue_date: str = "",
) -> list[dict[str, str]]:
    # Fact ids are part of the immutable review contract.  Keep the complete
    # inventory stable across validator upgrades and remove publisher chrome
    # only when selecting mandatory summary facts below.
    if issue_date >= EDITOR_PUBLISHER_CHROME_V4_FROM:
        record = publisher_chrome_v4_record(record)
    if issue_date >= EDITOR_SUBSCRIPTION_SHELL_FROM:
        record = subscription_access_record(record)
    facts = editor_article_facts(record, full=lossless_fact_policy(issue_date), issue_date=issue_date)
    if lossless_fact_policy(issue_date):
        # Remove explicit chrome only, never discard a fact for its position or rank.
        facts = [fact for fact in facts if not editor_source_fact_is_noise(fact)
                 and not contaminated_reader_fact_v3(fact)
                 and not re.search(r"^(?:Copyright\s*©?|All rights reserved\b|CUSIP Database provided by\b|SEC filings and other documents provided by\b|Select (?:market|reference) data provided by\b|Watch more\s+Single car crash\b|After a day of big AI news, here's what's real, what's rumor)",fact,re.I)]
    elif len(facts) > MAX_EDITOR_SOURCE_FACTS:
        title = record_public_title(record)

        def fact_rank(indexed: tuple[int, str]) -> tuple[int, int, int, int]:
            index, fact = indexed
            return (
                6 * bool(PUBLICATION_EVENT_RE.search(fact))
                + 5 * bool(MATERIAL_SIGNAL_RE.search(fact))
                + 4 * bool(SPORTS_RESULT_RE.search(fact))
                + 3 * min(3, state_contract.text_overlap(title, fact))
                + 2 * bool(
                    re.search(
                        r"理由|要因|背景|ため|結果|影響|条件|対象|範囲|"
                        r"because|reason|result|impact|condition|scope",
                        fact,
                        re.I,
                    )
                )
                + min(3, len(numeric_claims(fact)))
                + max(0, 6 - index),
                len(numeric_claims(fact)),
                state_contract.text_overlap(title, fact),
                -index,
            )

        selected_indexes = {
            index
            for index, _ in sorted(
                enumerate(facts),
                key=fact_rank,
                reverse=True,
            )[:MAX_EDITOR_SOURCE_FACTS]
        }
        facts = [
            fact for index, fact in enumerate(facts) if index in selected_indexes
        ]
    return source_claims([
        {"id": f"{evidence_id}:f{index:02d}", "text": fact}
        for index, fact in enumerate(facts, start=1)
    ], issue_date)


QUALIFIED_SUMMARY_FROM = "2026-12-30"


def counterevidence(text):
    """Identify explicit negative findings, not merely cautious adjectives."""
    patterns = {
        "causality_unproven": r"因果関係(?:は|が|を)?(?:未確認|不明|未確定|証明されていない|示せない|確認できない|立証されていない)|因果関係を示すものではない|(?:does not|did not|cannot) (?:prove|establish|demonstrate) (?:a )?causal(?:ity| relationship| link)|correlation (?:is not|does not imply) causation",
        "replication_failed": r"再現(?:できなかった|に失敗|されなかった)|(?:failed|unable) to (?:replicate|reproduce) (?:the |these )?(?:findings?|results?|effect|study)",
        "not_significant": r"(?:統計的に)?有意(?:な)?差(?:は|が|を)?(?:ない|なし|なかった|認められず|認められなかった)|統計的に有意ではな|not statistically significant|no statistically significant difference",
    }
    return {name for name, pattern in patterns.items() if re.search(pattern, text, re.I)}


def measurement_transitions(text):
    """Bind two ordered endpoints in one clause rather than a bag of numbers."""
    text = unicodedata.normalize("NFKC", text)
    unit = r"(?:%ポイント|%|パーセントポイント|パーセント|[kMGT]W(?![a-zA-Z時])|キロワット|メガワット|ギガワット|テラワット)"
    value = r"\d+(?:,\d{3})*(?:\.\d+)?\s*" + unit
    pairs = set()
    for m in re.finditer(r"(?:\bfrom\s+("+value+r")\s+to\s+("+value+r")|("+value+r")\s*(?:から|→)\s*("+value+r"))", text, re.I):
        left, right = (measured_values(v) for v in m.groups() if v is not None)
        if len(left) == len(right) == 1:
            a, b = next(iter(left)), next(iter(right))
            if a[0] == b[0] and a != b:
                pairs.add((a,b))
    return pairs


def signed_rates(text):
    """Extract only directly attached movement verbs. Skip ambiguous ranges."""
    text = unicodedata.normalize("NFKC", text)
    rates = set()
    for m in re.finditer(r"(?<![\d.])(\d+(?:\.\d+)?)\s*%(?!ポイント)", text):
        prefix, suffix = text[:m.start()], text[m.end():]
        if re.match(r"\s*(?:超|ほど|程度)?(?:下落|低下|減少|減|縮小)", suffix):
            sign = -1
        elif re.match(r"\s*(?:超|ほど|程度)?(?:上昇|増加|増|拡大)", suffix):
            sign = 1
        elif re.search(r"\b(?:fell|down|dropped|declined|decreased)\s+(?:by\s+)?$", prefix, re.I):
            sign = -1
        elif re.search(r"\b(?:rose|up|grew|increased|gained)\s+(?:by\s+)?$", prefix, re.I):
            sign = 1
        else:
            continue
        rates.add((float(m[1]), sign))
    return rates


def relation_defects(copy, cited, *, headline=False):
    defects = set()
    rates = set().union(*(signed_rates(t) for t in cited))
    if any((v,-sign) in rates and (v,sign) not in rates for v,sign in signed_rates(copy)):
        defects.add("reversed_rate")
    src = set().union(*(measurement_transitions(t) for t in cited))
    dst = measurement_transitions(copy)
    if any((b,a) in src and (a,b) not in src for a,b in dst):
        defects.add("reversed_baseline")
    if not headline and src and not src <= dst:
        defects.add("missing_ordered_change")
    negative = set().union(*(counterevidence(t) for t in cited))
    if not headline:
        defects.update("missing_" + code for code in negative - counterevidence(copy))
    asserted = re.search(r"が主因(?:だ|である|となった|と判明)|が原因(?:だ|である|となった|と判明)|因果関係(?:が確認された|を証明した)", copy)
    if asserted and ("causality_unproven" in negative or not any(re.search(
            r"主因|原因|起因|引き起こ|因果関係が確認|due to|caused by|because of|driven by|resulted in|led to|main driver",
            t, re.I) for t in cited)):
        defects.add("unsupported_causation")
    return defects


def binding_conditions(text):
    """High precision constraints, independent of title overlap or numeric rank."""
    tags = counterevidence(text)
    if re.search(r"適用除外|適用対象外|適用されない|適用しない|対象から除外|規制対象外|規制の対象外|"
                 r"\b(?:is|are|remain|remains|will be) exempt from\b|\bdoes not apply to\b", text, re.I):
        tags.add("exception")
    if re.search(r"許可(?:制|が必要|を要する|を必要と|を求める|を義務)|許可の取得が必要|ライセンス(?:制|が必要)|"
                 r"\brequires? (?:an? )?(?:export )?licen[cs]e\b|\blicen[cs]e is required\b", text, re.I):
        if not re.search(r"許可制ではな|許可を必要としな|does not require", text, re.I):
            tags.add("license")
    if re.search(r"承認を条件|承認が条件|承認を前提|承認を得た場合に限|"
                 r"\b(?:subject to|conditional (?:on|upon)) (?:\w+ ){0,3}approval\b", text, re.I):
        tags.add("approval_condition")
    return tags


def unsupported_named_codes(text, sources):
    """Protect distinctive capitalized identifiers absent from both citations and source titles."""
    codes = set(re.findall(r"(?<![a-zA-Z0-9])[A-Z]{4,12}(?![a-zA-Z0-9])", text))
    evidence = " ".join(sources).upper()
    return {code for code in codes if code not in evidence}


def qualification_defects(copy, cited, *, headline=False):
    """Never promote a proposed action or replace a conditional rule with an absolute."""
    source = " ".join(cited)
    tags = binding_conditions(source) - counterevidence(source)
    defects = relation_defects(copy, cited, headline=headline)
    if tags and re.search(r"(?:全面|一律|例外なく)禁止(?!ではな|でな|せず|しな|を否定|とは異な)", copy):
        if not re.search(r"全面禁止する|一律禁止する|\boutright ban\b", source, re.I):
            defects.add("absolute_ban_unsupported")
    if "license" in tags and re.search(r"許可(?:は|が)?不要|許可なしで可能", copy):
        defects.add("license_reversed")
    if "approval_condition" in tags and re.search(r"承認済み|承認された|承認を取得した", copy):
        defects.add("approval_not_established")
    if (re.search(r"上院(?:で|が|を)?可決|上院を通過|passed (?:the |by the )?senate", source, re.I)
            and re.search(r"法案(?:が|は)?成立(?!前|後|せず|見込|予定|なら|へ|しな|する可能性|する見通し)|法律が施行された", copy)
            and not re.search(r"法律となった|法案が成立した|signed into law|became law", source, re.I)):
        defects.add("legislative_stage_advanced")
    if not headline:
        if cited and all(re.search(
                r"報じ|関係者によると|事情に詳しい|reportedly|according to people|と伝え", t, re.I
        ) for t in cited) and not re.search(
                r"報じ|報道|伝え|によると|によれば|としている|とされ|関係者|との情報|とのこと", copy):
            defects.add("attribution_missing")
        defects.update("missing_" + tag for tag in tags - binding_conditions(copy))
    return sorted(defects)


READER_DEPTH_FROM = "2026-12-30"


def fragment_only(text):
    """Detect an access stub or a bare list of tags, not short factual copy."""
    text = text.strip()
    marker = re.search(r"残り\s*[\d,]+\s*文字\s*[/／]\s*全文|記事をもっと読むには", text)
    if marker:
        lead = text[:marker.start()].strip().rstrip("… .・")
        return not re.search(r"[。！？]|[.!?]\s|した$|する$|したと発表$", lead)
    words = text.rstrip("。").split()
    return (len(words) >= 5 and len(text) < 160 and text.endswith("。")
            and sum(bool(re.fullmatch(r"[A-Z0-9][A-Za-z0-9.-]*", w)) for w in words) >= 4
            and not re.search(r"[ぁ-ん、，：:！？]|[a-z]{2,}\s+[a-z]", text)
            and not re.search(r"\d+\s*(?:%|％|対|円|ドル)|勝利|敗退|開始|発表|発売", text))


def headline_measurement_gap(title, facts):
    """A single vague sentence must not stand in for a quantified change."""
    return len(facts) == 1 and bool(measured_values(title) - measured_values(facts[0]))


def consequence(text):
    """Explicit operational consequence or constraint, not an inferred explanation."""
    return bool(binding_conditions(text) or re.search(
        r"可能にな|できるように|できなくな|不要になる|利用でき|受けられ|に限られ|"
        r"を余儀なく|につなが|を招く|に影響|を削減|を短縮|を支える|を制限|"
        r"を可能に|を見送|が必要にな|が課題|妨げる|との懸念|をもたら|"
        r"\b(?:enables?|allows?|prevents?|restricts?|could lead to|will affect|would require|"
        r"no longer need|can now|will be able to|raises the cost of|reduces the cost of)\b",
        text, re.I))


def reader_context_id(title, inventory):
    """Find one specific, directly relevant consequence before rank truncation."""
    candidates = []
    for index, fact in enumerate(inventory):
        text = fact["text"]
        if (not consequence(text) or fragment_only(text) or len(text) > 360
                or re.search(r"関連記事|記事を読む|こちらをクリック|ログインしてください|会員登録|subscribe now|cookies|terms of use", text, re.I)):
            continue
        overlap = state_contract.text_overlap(title, text)
        if overlap >= 2 and not state_contract.materially_same_fact(title, text):
            candidates.append((overlap, bool(numeric_claims(text)), -index, fact["id"]))
    return max(candidates)[-1] if candidates else None


def reader_roles(text):
    """Identify concrete explanatory roles independently of citation count."""
    roles = set()
    for key, pattern in (
        ("risk", r"悪影響|混乱を招|リスク|懸念(?!国|地域)|警告|打撃|損なう|(?:warned|warns|fear[s]?|risk[s]?)\b.{0,110}(?:harm|impact|consequences|disrupt|damage|loss)|\b(?:would|could|will) (?:hurt|undermine|upend|disrupt|damage)\b"),
        ("implementation", r"段階的に|複数の(?:フェーズ|段階)|順次(?:展開|開始|移行)|\b(?:in|over|across) (?:several|multiple|two|three|\d+) (?:phases|stages)\b|\bphased (?:rollout|deployment)\b"),
        ("remit", r"役割を担|職務内容|主な業務|担当業務|責任を負|responsibilities include|responsible for (?:developing|managing|defining)"),
        ("stakes", r"懸賞金|賞金総額|報奨金|違約金|罰金|prize money|cash prize|financial penalty|termination fee"),
    ):
        if re.search(pattern, text, re.I):
            roles.add(key)
    return roles


def comparison_values(text):
    values = set()
    for unit in ("年", "%"):
        for number in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*" + unit, text.replace("％", "%")):
            if unit != "年" or len(number) == 4:
                values.add((unit, number))
    return values


def missing_reader_roles(title, inventory, points):
    """Bind missing context to the same cited row and local source passage."""
    local = {}
    for text, ids, refs, _ in points:
        for ref in refs:
            eid, _, number = ref.partition(":f")
            if eid in ids and number.isdigit():
                local.setdefault(eid, set()).add(int(number))
    represented = set()
    by_id = {f["id"]: f["text"] for f in inventory}
    for text, ids, refs, _ in points:
        for ref in refs:
            eid = ref.partition(":")[0]
            if eid in ids and ref in by_id:
                represented.update((eid, role) for role in reader_roles(text) & reader_roles(by_id[ref]))
    candidates = {}
    for fact in inventory:
        eid, ref, source = fact["evidence_id"], fact["id"], fact["text"]
        index = ref.partition(":f")[2]
        if not index.isdigit() or eid not in local or fragment_only(source):
            continue
        if re.search(r"関連記事|外部サイト|記事を読む|【写真】|subscribe now", source, re.I):
            continue
        distance = min(abs(int(index)-n) for n in local[eid])
        if len(source) > 360:
            continue
        if distance > 1 and not (re.search(r"延期|前倒し", source) and
                any(token in source for token in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", title))):
            continue
        if (state_contract.text_overlap(title, source) or any(
                eid in ids and state_contract.text_overlap(text, source) >= 1
                for text, ids, refs, _ in points)) and re.search(
                r"延期|前倒し|下回|上回|低下|上昇|減少|増加", source):
            values = comparison_values(source)
            for unit, cue in (("年", r"延期|前倒し"), ("%", r"下回|上回|低下|上昇|減少|増加")):
                pair = {v for v in values if v[0] == unit}
                if len(pair) != 2 or not re.search(cue, source):
                    continue
                if unit == "%" and not re.search(r"前年|前月|前期|昨年|\d+年|\d+月|下回|上回|から.{0,12}[%％]に", source):
                    continue
                instruments = set(re.findall(r"\b[A-Z]{3}/[A-Z]{3}\b", source))
                if instruments and not any(symbol in title or any(symbol in p[0] for p in points)
                                           for symbol in instruments):
                    continue
                if not any(eid in ids and pair <= comparison_values(text)
                           for text, ids, refs, _ in points):
                    candidates.setdefault((eid, unit, tuple(sorted(pair))), []).append((distance, ref))
        if distance > 1:
            continue
        for role in reader_roles(source):
            if (eid, role) in represented or any(eid in ids and role in reader_roles(text) and (
                    ref in refs or state_contract.text_overlap(text, source) >= 2)
                   for text, ids, refs, _ in points):
                continue
            if distance and not (state_contract.text_overlap(title,source) >= 2 or
                    re.search(r"\b(?:he|she|it|they|the company|the measure)\b|同社|同氏",source,re.I)
                    or any(token in source for token in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}",title))):
                continue
            if (role == "risk" and re.search("リスク|懸念", source)
                    and not state_contract.text_overlap(title, source)
                    and not any(eid in ids and state_contract.text_overlap(text, source) >= 2
                                for text, ids, refs, _ in points)):
                continue
            candidates.setdefault((eid,role), []).append((distance,ref))
    return {min(values)[1] for values in candidates.values()}


def reader_context_supported(text, source, cited):
    """A matching prefix or ID alone does not establish the consequence."""
    if source.strip() in text:
        return True
    for pattern in (
        r"証拠(?:は|が)(?:見つかっていない|見つかっておらず|ない|確認されていない)|証拠なし|no evidence",
        r"対象外|除外|適用されない|例外|免除|exempt",
        r"利用できない|利用不可|利用できず|利用が制限|利用に制限|利用できる範囲が限られ|unavailable",
    ):
        if re.search(pattern, source, re.I) and not re.search(pattern, text, re.I):
            return False
    if text.strip().rstrip("。.") in source:
        return consequence(text) and len(text.strip()) >= len(source.strip()) * .8
    terms = state_contract.content_terms
    shared = terms(text) & terms(source)
    if not shared and re.search(r"[ぁ-んァ-ヶ一-龯]", source):
        return False
    return (state_contract.materially_same_fact(text, source)
            or (cited and consequence(text) and (len(shared) >= 2 or
                not re.search(r"[ぁ-んァ-ヶ一-龯]", source)))
            or (len(shared) >= 3 and bool(re.search(r"警戒|ため|迫って|影響|できる|課題|必要", text))))


def reader_missing_context(title, inventory, points):
    """Check printed copy against its own source rows, not just the required list."""
    used = {eid for _, ids, _, _ in points for eid in ids}
    context = reader_context_id(title, [f for f in inventory if f["evidence_id"] in used])
    if not context:
        return None
    fact = next(f for f in inventory if f["id"] == context)
    for text, ids, refs, _ in points:
        if fact["evidence_id"] not in ids:
            continue
        if reader_context_supported(text, fact["text"], context in refs):
            return None
    return context


def decision_context(text):
    """Explicit dependencies, disclosure gaps and prospective effects only."""
    text = unicodedata.normalize("NFKC", text)
    tags = set()
    def has(pattern):
        return re.search(pattern, text, re.I)
    if not re.search(r"approval|承認|disclos|not (?:say|specify|state)|時期|日程|予定|費用|コスト|契約|財源|調達|総工費|事業費|cost|日.{0,7}未", text, re.I):
        return tags
    if has(r"\b(?:still needs?|requires?|awaiting|pending) (?:[\w'’.-]+ ){0,4}approval\b|"
           r"承認(?:が|は|を)(?:なお|依然|まだ)?(?:必要(?!ではな|な[いく])|要する|待つ)|承認待ち|未承認"):
        if not has(r"does not require|no longer requires?|既に承認|承認が不要"):
            tags.add("approval_pending")
    if has(r"\b(?:does|did) not (?:say|specify|disclose|state) when\b.{0,60}\b(?:launch|start|open|begin|ship)\w*|"
           r"(?:打ち上げ|打上げ|開始|稼働|発売|導入|開業|出荷|運用).{0,8}(?:時期|日程|日|予定).{0,7}"
           r"(?:未公表|未発表|未開示|明らかにしていない|示されていない|記載がない|公表されていない|公表していない|明示されていない)"):
        tags.add("timing_unknown")
    for tag, en, ja in (
        ("cost_unknown", r"(?:projected |estimated |total )?costs?", r"費用|総工費|事業費|コスト"),
        ("value_unknown", r"contract(?:['’]s)? value", r"契約(?:金額|額|総額)"),
        ("financing_unknown", r"how .{0,24}finance|financing (?:plan|details)", r"資金調達方法|資金の調達方法|調達手段|財源"),
    ):
        if has(r"\b(?:did|does|has) not disclos(?:e|ed)\b[^.;]{0,90}\b(?:" + en + r")\b") or has(
                r"(?:" + ja + r")[^。]{0,26}(?:非公表|未公表|明らかにしていない|未開示|公表していない|不明|開示されていない)"):
            tags.add(tag)
    if has(r"\b(?:would|could|aims? to|designed to) (?:cut|reduce|lower) (?:the )?costs?\b|"
           r"(?:費用|コスト).{0,8}(?:削減|低減|下げ|抑え|減ら).{0,12}(?:狙|目指|見込|可能|期待|でき|とする|という|としている)"):
        if not has(r"would not|cannot|できない|見込めない|期待できない|削減した|低減した|削減できた|削減を達成"):
            tags.add("projected_saving")
    return tags


def missing_decision_context(required, points):
    missing = set()
    for fact in required:
        needed = decision_context(fact["text"])
        if needed and not any(
            fact["id"] in refs and fact["evidence_id"] in ids and needed <= decision_context(text)
            for text, ids, refs, _ in points
        ):
            missing.add(fact["id"])
    return missing


def count_claims(text):
    text = unicodedata.normalize("NFKC", text)
    units = (r"satellites?\b|基(?!本|準|盤)", r"vehicles?\b|robots?\b|servers?\b|台(?!湾)",
             r"aircraft\b|機(?!関|能)", r"employees?\b|jobs?\b|人(?!口|材)|名(?!称)")
    return {(kind, int(n.replace(",", ""))) for kind, unit in enumerate(units)
            for n in re.findall(r"(?<![A-Za-z0-9.])([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\s*(?:-?(?:" + unit + "))", text, re.I)}


def concrete_counts(text):
    return {n for _, n in count_claims(text)}


def editor_required_source_facts(
    evidence_entries: list[tuple[str, dict[str, Any]]],
    issue_date: str = "",
) -> dict[str, list[dict[str, str]]]:
    """Deduplicate repeated source facts without discarding distinct additions."""
    required: dict[str, list[dict[str, str]]] = {}
    context_by_id = {}
    dated_event_context: dict[str, list[str]] = {}
    if issue_date:
        for evidence_id, record in evidence_entries:
            event_id = str(record.get("_editor_event_id") or evidence_id)
            dated_event_context.setdefault(event_id, []).extend(
                sentence_parts(article_source_window(record), limit=8000)
            )
    titles_by_event: dict[str, str] = {}
    for evidence_id, record in evidence_entries:
        event_id = str(record.get("_editor_event_id") or evidence_id)
        titles_by_event.setdefault(event_id, record_public_title(record))
        event_facts = required.setdefault(event_id, [])
        # A source wholly about an explicitly dated old release supplies
        # optional context; a current correction in another source still
        # has mandatory material facts. Retain all source IDs for citation.
        recap_source = bool(issue_date and historical_headline_with_mixed_updates(
            record_public_title(record), dated_event_context.get(event_id, []), issue_date
        ))
        for fact in editor_source_fact_inventory(evidence_id, record, issue_date):
            # Keep stable fact ids in the packet inventory, but never make a
            # publisher's related-story/navigation tail mandatory summary
            # content.  Once a tail marker appears, all later extracted
            # sentences belong to the page shell rather than the article.
            if ARTICLE_REQUIRED_FACT_TAIL_RE.search(fact["text"]):
                break
            cleaned_fact = editor_required_source_fact_text(fact["text"])
            if not cleaned_fact:
                continue
            fact = {**fact, "text": cleaned_fact}
            # Dated prior actions are available in the immutable inventory as
            # context, not compulsory new-news prose. Never remove their IDs.
            if issue_date and dated_prior_action(fact["text"], issue_date):
                continue
            if recap_source and not any(
                0 <= (date.fromisoformat(issue_date) - d).days <= 3
                for d in explicit_title_event_dates(fact["text"], date.fromisoformat(issue_date))
            ) and not re.search(
                r"修正|訂正|利用枠|新たに|変更|判明|\b(?:correct\w*|update\w*|newly|reveal\w*)\b",
                fact["text"], re.I,
            ):
                continue
            # A publisher can inject an isolated promo, article-description,
            # extraction warning, or sentence fragment between real body
            # paragraphs.  Skip that one fact without truncating later body
            # facts, and keep packet fact ids immutable.
            if ARTICLE_OPTIONAL_REQUIRED_FACT_RE.search(fact["text"]):
                continue
            if re.search(
                r"こちらもおすすめ|【関連記事】|関連キーワード|"
                r"関連企業・業界|一覧ページへ|執筆者の最近のレポート",
                fact["text"],
                re.I,
            ):
                continue
            if issue_date >= "2026-12-31":
                context_by_id[fact["id"]] = decision_context(fact["text"])
            if any(
                state_contract.materially_same_fact(fact["text"], existing["text"])
                and (issue_date < "2026-12-31" or context_by_id[fact["id"]] == context_by_id[existing["id"]])
                and (issue_date < "2026-12-31" or count_claims(fact["text"]) == count_claims(existing["text"]))
                and (issue_date < QUALIFIED_SUMMARY_FROM or not (binding_conditions(fact["text"]) or measurement_transitions(fact["text"]))
                     or fact["text"] == existing["text"])
                for existing in event_facts
            ):
                continue
            event_facts.append({**fact, "evidence_id": evidence_id})
    for event_id, event_facts in required.items():
        if len(event_facts) <= MAX_REQUIRED_SOURCE_FACTS_PER_EVENT:
            continue
        title = titles_by_event.get(event_id, "")

        def required_rank(indexed: tuple[int, dict[str, str]]) -> tuple[int, int, int, int]:
            index, fact = indexed
            text = fact["text"]
            title_overlap = state_contract.text_overlap(title, text)
            return (
                8 * bool(PUBLICATION_EVENT_RE.search(text))
                + 7 * bool(MATERIAL_SIGNAL_RE.search(text))
                + 6 * bool(SPORTS_RESULT_RE.search(text))
                + 12 * bool(index < 6 and title_overlap >= 2 and MATERIAL_QUALIFIER_RE.search(text))
                + 4 * min(3, len(numeric_claims(text)))
                + 3 * bool(
                    re.search(
                        r"理由|要因|ため|結果|影響|条件|対象|範囲|方針|"
                        r"because|reason|result|impact|condition|scope",
                        text,
                        re.I,
                    )
                )
                + 2 * min(4, title_overlap)
                + max(0, 4 - index),
                len(numeric_claims(text)),
                title_overlap,
                -index,
            )

        selected_indexes = {
            index
            for index, _ in sorted(
                enumerate(event_facts),
                key=required_rank,
                reverse=True,
            )[:MAX_REQUIRED_SOURCE_FACTS_PER_EVENT]
        }
        if lossless_fact_policy(issue_date):
            if issue_date >= "2026-12-31":
                # Require an explicit source for each decision dimension even
                # when low title overlap pushes it outside the numeric ranking.
                seen = set()
                for i in sorted(selected_indexes):
                    seen.update(context_by_id[event_facts[i]["id"]])
                for i, fact in enumerate(event_facts):
                    tags = context_by_id[fact["id"]]
                    if tags - seen:
                        selected_indexes.add(i)
                        seen.update(tags)
                # Keep distinct scale and breakdown facts from the same source
                # as a headline magnitude. Never promote an unverified title alone.
                for eid, row in evidence_entries:
                    if str(row.get("_editor_event_id") or eid) != event_id:
                        continue
                    totals = count_claims(record_public_title(row))
                    if not totals:
                        continue
                    counts = [(i, count_claims(f["text"])) for i,f in enumerate(event_facts)
                              if f["evidence_id"] == eid]
                    for i, values in counts:
                        for kind, total in values & totals:
                            selected_indexes.add(i)
                            parts = [(j,n) for j,v in counts if i < j <= i+3 and len(v)==1
                                     for unit,n in v if unit == kind]
                            if len(parts)>=2 and parts[0][1]+parts[1][1]==total:
                                selected_indexes.update(j for j,_ in parts[:2])
            # The legacy leading facts are a floor, not a ceiling. Keep every
            # distinct source-backed condition or result strongly tied to the
            # event mandatory; other facts remain visible for editorial selection.
            for index, fact in enumerate(event_facts):
                text = fact["text"]
                if issue_date >= QUALIFIED_SUMMARY_FROM and (binding_conditions(text) or measurement_transitions(text)):
                    selected_indexes.add(index)
                if state_contract.text_overlap(title,text)>=2 and (
                    MATERIAL_QUALIFIER_RE.search(text) or
                    (numeric_claims(text) and (PUBLICATION_EVENT_RE.search(text) or MATERIAL_SIGNAL_RE.search(text) or SPORTS_RESULT_RE.search(text)))
                ):
                    selected_indexes.add(index)
        required[event_id] = [
            fact for index, fact in enumerate(event_facts) if index in selected_indexes
        ]
    return required


def editor_source_text(record: dict[str, Any], limit: int) -> str:
    """Select a bounded relevance view for deterministic grouping only."""
    text = reader_facing_text(
        str(record.get("excerpt") or record.get("evidence") or ""),
        8000,
    )
    text = compact_text(
        state_contract.GENERIC_ENTITY_OVERVIEW_RE.sub(" ", text).strip(
            " 。.!?！？"
        ),
        8000,
    )
    if len(text) <= limit:
        return text
    title = record_public_title(record)
    sentences = [
        sentence.strip()
        for sentence in sentence_parts(text, split_latin_sentences=False)
        if sentence.strip()
        and not state_contract.navigation_shell_text(sentence)
    ]
    if not sentences:
        return compact_text(text, limit)

    def sentence_score(indexed: tuple[int, str]) -> tuple[int, int]:
        index, sentence = indexed
        score = (
            5 * bool(PUBLICATION_EVENT_RE.search(sentence))
            + 4 * bool(MATERIAL_SIGNAL_RE.search(sentence))
            + 3 * bool(SPORTS_RESULT_RE.search(sentence))
            + 2 * bool(state_contract.ANALYSIS_REASONING_RE.search(sentence))
            + 2 * min(2, state_contract.text_overlap(title, sentence))
            + min(3, len(re.findall(r"\d+(?:\.\d+)?", sentence)))
            + int(index < 2)
        )
        return score, -index

    chosen: dict[int, str] = {}
    used = 0
    for index, sentence in sorted(
        enumerate(sentences),
        key=sentence_score,
        reverse=True,
    ):
        remaining = limit - used - int(bool(chosen))
        if remaining < 80:
            break
        if len(sentence) > remaining:
            head = max(1, remaining * 2 // 3)
            sentence = f"{sentence[:head]} {sentence[-(remaining - head):]}"
        chosen[index] = compact_text(sentence, remaining)
        used += len(chosen[index])
    return compact_text(" ".join(chosen[index] for index in sorted(chosen)), limit)


def record_has_only_headline(title: str, record: dict[str, Any]) -> bool:
    """Identify feeds whose excerpt is only the headline plus publisher credit."""
    excerpt = reader_facing_text(record.get("excerpt") or record.get("evidence") or "", 2400)
    canonical_title = canonical_article_match_text(title)
    canonical_excerpt = canonical_article_match_text(excerpt)
    residual = canonical_excerpt.replace(canonical_title, " ")
    labels = [
        str(record.get("label") or "").strip(),
        urllib.parse.urlparse(str(record.get("publisher_url") or "")).netloc
        .lower()
        .removeprefix("www."),
    ]
    for label in labels:
        canonical_label = canonical_article_match_text(label)
        if canonical_label:
            residual = residual.replace(canonical_label, " ")
    if canonical_title and not re.sub(r"[^a-z0-9\u3040-\u30ff\u3400-\u9fff]+", "", residual):
        return True
    cleaned = excerpt.rstrip("。.!！ ")
    for label in labels:
        if label and cleaned.lower().endswith(label.lower()):
            cleaned = cleaned[: -len(label)].rstrip(" -–—|｜。.!！ ")
    return normalized_topic_key(title) == normalized_topic_key(cleaned)


def record_has_material_body(title: str, record: dict[str, Any]) -> bool:
    """Return whether the fetched body adds usable substance beyond its headline."""
    if record_has_only_headline(title, record):
        return False
    excerpt = str(record.get("excerpt") or "")
    canonical_title = canonical_article_match_text(title)
    headline_core = re.sub(
        r"\s*[（(][^()（）]{2,60}[）)]$",
        "",
        canonical_title,
    ).strip()
    title_for_anchor = headline_core or canonical_title
    title_japanese = "".join(
        re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", title_for_anchor)
    )
    title_ngrams = {
        title_japanese[index : index + 4]
        for index in range(max(0, len(title_japanese) - 3))
    }
    for raw_sentence in sentence_parts(excerpt):
        sentence = raw_sentence
        markdown_marker = re.search(r"markdown content\s*:\s*", sentence, re.I)
        if markdown_marker:
            sentence = sentence[markdown_marker.end() :].strip()
        if not sentence:
            continue
        if (
            state_contract.DOCUMENT_EXTRACTION_NOISE_RE.search(sentence)
            or state_contract.SOURCE_CHROME_RE.search(sentence)
            or re.search(
                r"(?:cookie|privacy policy|terms of use|sign up|log in|"
                r"subscribe|newsletter|advertisement|accept all|consent|"
                r"already a subscriber|skip to main content|"
                r"クッキー|プライバシー|会員登録|ログイン|購読|広告)",
                sentence,
                re.I,
            )
        ):
            continue
        added_terms = (
            state_contract.content_terms(sentence)
            - state_contract.content_terms(title)
        )
        added_numbers = numeric_claims(sentence) - numeric_claims(title)
        repetition_score = state_contract.title_repetition_score(title, sentence)
        if repetition_score >= 0.82:
            canonical_sentence = canonical_article_match_text(sentence)
            adds_substance = bool(
                len(added_terms) >= 2
                or added_numbers
                or PUBLICATION_EVENT_RE.search(" ".join(added_terms))
            )
            if (
                not adds_substance
                or (
                    headline_core
                    and canonical_sentence.count(headline_core) >= 2
                )
            ):
                continue
        sentence_japanese = "".join(
            re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", sentence)
        )
        sentence_ngrams = {
            sentence_japanese[index : index + 4]
            for index in range(max(0, len(sentence_japanese) - 3))
        }
        anchored = (
            state_contract.text_overlap(
                title_for_anchor,
                canonical_article_match_text(sentence),
            )
            >= 1
            or len(title_ngrams & sentence_ngrams) >= 2
        )
        if state_contract.navigation_shell_text(sentence) or not anchored:
            continue
        visible_count = len(re.findall(r"\S", sentence))
        letter_count = len(
            re.findall(r"[A-Za-z\u3040-\u30ff\u3400-\u9fff]", sentence)
        )
        if not visible_count or letter_count / visible_count < 0.45:
            continue
        japanese_count = len(
            re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", sentence)
        )
        latin_words = re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", sentence)
        if (
            japanese_count >= 8
            and useful_fact(sentence, "")
            and (len(added_terms) >= 2 or bool(added_numbers))
        ):
            return True
        if (
            len(latin_words) >= 8
            and (len(added_terms) >= 4 or bool(added_numbers))
            and not state_contract.navigation_shell_text(sentence)
        ):
            return True
    article_text = " ".join(editor_article_facts(record))
    if source_requires_japanese_translation(article_text):
        article_terms = (
            state_contract.content_terms(article_text)
            - state_contract.content_terms(title)
        )
        article_numbers = numeric_claims(article_text) - numeric_claims(title)
        if (
            state_contract.text_overlap(title_for_anchor, article_text) >= 1
            and len(re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", article_text)) >= 8
            and (len(article_terms) >= 4 or bool(article_numbers))
        ):
            return True
    return False


def record_is_aggregate_digest(title: str, record: dict[str, Any]) -> bool:
    """Reject navigation-led pages that combine several linked events as one item."""
    excerpt = reader_facing_text(
        record.get("excerpt") or record.get("evidence") or "",
        8000,
    )
    source_markers = sum(
        excerpt.lower().count(marker)
        for marker in (
            "情報源を見る",
            "ニュース -",
            "view source",
            "read source",
            "source:",
        )
    )
    digest_title = bool(
        re.search(
            r"(?:AI.{0,12}解説|値動きの背景|今の株価の理由|"
            r"news roundup|latest news|all the news|market summary)",
            title,
            flags=re.I,
        )
    )
    return source_markers >= 3 and digest_title


def record_is_routine_sports_schedule(
    category: dict[str, Any],
    title: str,
    record: dict[str, Any],
) -> bool:
    """Reject timetable-only sports pages while retaining material schedule changes."""
    if not category.get("allow_sports_results", False):
        return False
    excerpt = str(record.get("excerpt") or record.get("evidence") or "")
    text = f"{title} {excerpt[:5000]}"
    return bool(
        SPORTS_SCHEDULE_RE.search(text)
        and len(SPORTS_SCHEDULE_TIME_RE.findall(text)) >= 3
        and not SPORTS_SCHEDULE_CHANGE_RE.search(text)
    )



# Do not change candidate IDs in packets already sealed before this policy.
HONDA_ANNOUNCEMENT_SCOPE_FROM = "2026-12-11"


def honda_body_reports_product_announcement(category, title, record):
    """Separate an attributed completed announcement from a future release date."""
    if (category.get("label") != "Honda"
            or not re.search(r"(?:ホンダ|Honda).{0,140}発売へ$", title, re.I)
            or UNCONFIRMED_FUTURE_RE.search(title.removesuffix("発売へ"))
            or re.search(r"との見方|観測|可能性|検討中|未確認|報道によると", title)
            or record.get("body_transport_limit_reached")
            or record_evidence_depth(title, record) != "body"):
        return False
    body = editor_source_text(record, 1000)
    return bool(
        re.match(r"(?:アメリカンホンダ|米国ホンダ|本田技研工業|ホンダ)は[、,]?.{1,140}?(?:モデル|車種|新型車).{0,30}?(?:発表|公表)した[。．]", body)
        and re.search(r"生産は.{0,70}工場で開始する[。．]", body)
    )


def record_is_low_importance_routine(
    category: dict[str, Any],
    title: str,
    record: dict[str, Any],
    issue_date: str,
) -> bool:
    """Reject clear recurring or low-value items before any model request."""
    excerpt = reader_facing_text(
        record.get("excerpt") or record.get("evidence") or "",
        2400,
    )
    text = f"{title} {excerpt}"
    if PHOTO_OR_MEDIA_VARIANT_RE.search(title) or SUSPICIOUS_MEDIA_TITLE_RE.search(
        title
    ):
        return True
    if (
        UNCONFIRMED_FUTURE_RE.search(title)
        and not CONFIRMED_FUTURE_OVERRIDE_RE.search(title)
        and not material_infrastructure_negotiation(category, title, record)
        and not (issue_date >= HONDA_ANNOUNCEMENT_SCOPE_FROM
                 and honda_body_reports_product_announcement(category, title, record))
    ):
        return True
    if ROUTINE_INVESTMENT_COMMENTARY_RE.search(text):
        return True
    if ROUTINE_RECAP_OR_COMMENTARY_RE.search(title):
        return True
    if ROUTINE_COMMERCIAL_OR_ADJACENT_RE.search(title):
        return True
    if HISTORICAL_REVIEW_RE.search(title):
        return True
    if ROUTINE_PREVIEW_RE.search(title):
        return True
    if (
        ROUTINE_MINOR_EVENT_RE.search(title)
        and not REALIZED_MATERIAL_CHANGE_RE.search(title)
    ):
        return True
    if ROUTINE_PERIODIC_UPDATE_RE.search(title):
        if re.search(r"約款|感染者", title) or not REALIZED_MATERIAL_CHANGE_RE.search(
            title
        ):
            return True
    if (
        ROUTINE_STRATEGY_OVERVIEW_RE.search(title)
        and not REALIZED_MATERIAL_CHANGE_RE.search(title)
    ):
        return True
    if re.search(r"\bmembers? profile\b|メンバー紹介", title, re.I):
        return True
    if ROUTINE_PERSONAL_LIFESTYLE_RE.search(title):
        music_streaming_milestone = (
            category.get("label") == "YOASOBI / 幾田りら"
            and re.search(r"累積再生数?\s*[0-9０-９][0-9０-９,，.．万億]*\s*回\s*(?:を)?突破", title)
        )
        if not music_streaming_milestone:
            return True
    if (
        ROUTINE_MARKET_TICK_RE.search(title)
        and not ROUTINE_MARKET_EXCEPTION_RE.search(title)
    ):
        return True
    category_label = str(category.get("label", ""))
    if (
        category_label == "SpaceX"
        and ROUTINE_SPACEX_LAUNCH_RE.search(title)
        and not SPACEX_LAUNCH_EXCEPTION_RE.search(title)
    ):
        return True
    if category_label == "F1" and f1_minor_item(title, excerpt):
        return True
    entity_noise = ENTITY_SCOPE_NOISE_RE.get(category_label)
    if entity_noise is not None and entity_noise.search(title) and not (category_label == "F1" and F1_SEAT_CHANGE_RE.search(title)):
        return True
    if (
        category_label == "SoftBank"
        and record.get("source_class") == "discovered_media"
        and not re.search(
            r"(SoftBank|ソフトバンク|SBG|SB\s*Energy|SB\s*エナジー|孫正義|Masayoshi Son|"
            r"\bArm (?:Holdings|CEO|chips?|shares?|stock|earnings|processors?)\b)",
            title,
            re.I,
        )
    ):
        return True
    try:
        issue_year = date.fromisoformat(issue_date).year
    except ValueError:
        issue_year = 0
    stale_years = {
        int(value)
        for value in re.findall(r"(?<!\d)(20\d{2})(?!\d)", title)
        if issue_year and int(value) < issue_year - 1
    }
    if stale_years and not REALIZED_MATERIAL_CHANGE_RE.search(title):
        return True
    if (
        str(category.get("label", "")) == "SpaceX"
        and ENTERTAINMENT_ARTIFACT_RE.search(text)
        and not SPACE_CONTEXT_RE.search(text)
    ):
        return True
    return False


def material_infrastructure_negotiation(category: dict[str, Any], title: str, record: dict[str, Any]) -> bool:
    """Preserve reported active infrastructure talks without implying an agreement."""
    if category.get("label") not in {"OpenAI", "SoftBank"}:
        return False
    body = reader_facing_text(record.get("excerpt") or "", 2400)
    return bool(
        re.search(r"OpenAI|オープンAI|SB\s*Energy|SB\s*エナジー", title, re.I)
        and re.search(r"discuss(?:es|ing|ion)?|talks|negotiat|協議|交渉", title, re.I)
        and re.search(r"data\s*cent(?:er|re)|chips?|semiconductor|データセンター|半導体|チップ", title, re.I)
        and record_evidence_depth(title, record) == "body"
        and re.search(r"OpenAI|オープンAI", body, re.I)
        and re.search(r"SB\s*Energy|SB\s*エナジー", body, re.I)
    )


def official_mexico_minimum_wage_decision(category, title, record):
    """Recognize a dated, enacted CONASAMI decision in its original Spanish."""
    if category.get("label") != "北米経済" or record.get("source_class") not in {"official", "official_dataset"}:
        return False
    parts = urllib.parse.urlsplit(str(record.get("url", "")))
    if (parts.scheme != "https" or parts.netloc not in {"gob.mx", "www.gob.mx"}
            or not parts.path.startswith("/conasami/prensa/")):
        return False
    body = reader_facing_text(record.get("excerpt") or "", 1600)
    return bool(
        record_evidence_depth(title, record) == "body"
        and re.search(r"\bsalario m[ií]nimo (?:general )?(?:aumenta|sube) \d+(?:[.,]\d+)?\s*%", title, re.I)
        and not re.search(r"\b(?:podr[ií]a|propuesta|pron[oó]stico|simulaci[oó]n|previsi[oó]n)\b|[?¿]", title, re.I)
        and re.search(r"\banunci[oó] el acuerdo alcanzado por unanimidad\b", body, re.I)
        and re.search(r"a partir del 1(?:[º°]|\.?o)? de enero de 20\d{2}", body, re.I)
        and re.search(r"\d+(?:[.,]\d+) pesos diarios", body, re.I)
    )


def official_honda_leadership_notice(category, title, record):
    """Read a dated decision under a generic newsroom headline, not a rumor."""
    if (category.get("label") != "Honda"
            or record.get("observed") is not True
            or record.get("source_role") != "primary_or_official"
            or record.get("source_class") != "official"
            or record.get("verification_method") != "direct_fetch"
            or record.get("publisher_url") != "https://global.honda/jp/rss/hotnews.xml"
            or record.get("body_transport_limit_reached")
            or record_evidence_depth(title, record) != "body"):
        return False
    try:
        url = urllib.parse.urlsplit(str(record.get("url") or ""))
    except ValueError:
        return False
    if (url.scheme != "https" or url.netloc != "global.honda"
            or not re.fullmatch(r"/jp/news/20[0-9]{2}/[A-Za-z0-9_-]+[.]html", url.path)):
        return False
    body = reader_facing_text(record.get("excerpt") or "", 1400)
    return bool(
        re.search(r"社長人事|代表執行役の異動|社長(?:の)?交代|社長就任", title)
        and re.search(r"Hondaは|本田技研工業は", body, re.I)
        and re.search(r"取締役会.{0,100}(?:決定しました|決議しました)", body)
        and re.search(r"(?:20[0-9]{2}年)?[0-9]{1,2}月[0-9]{1,2}日付", body)
        and re.search(r"代表執行役\s*社長", body)
    )


def verified_honda_appointment_reader_conflict(category, issue_date, title, points, records):
    """Reject an appointment that contradicts the official Japanese release."""
    if issue_date < "2026-12-12" or not re.search(r"新社長|次期社長|社長.{0,14}(?:就任|交代|昇格)|グローバルCEO", title):
        return False
    anchors = set()
    prior = []
    for record in records:
        prior.extend(record.get("_editor_previous_updates") or [])
        if not official_honda_leadership_notice(category, record_public_title(record), record):
            continue
        body = reader_facing_text(record.get("excerpt") or "", 1400)
        match = re.search(r"([一-龥々]{2,4})\s+([一-龥々]{2,4})[（(][ぁ-ゖ ]{4,24}[）)]が[、,\s]*"
                          r"(20\d{2})年(\d{1,2})月(\d{1,2})日付で[^。]{0,24}代表執行役\s*社長に就任", body)
        if match:
            name = (match[1] + match[2]).replace("竃", "竈")
            anchors.add((name, tuple(map(int, match.groups()[2:])), str(record.get("published_date") or "")))
    if len(anchors) != 1:
        return False
    name, effective, official_day = next(iter(anchors))
    headline = re.sub(r"\s+", "", unicodedata.normalize("NFKC", title)).replace("竃", "竈")
    if name not in headline:
        return True
    # A genuine later milestone can have a new headline. Do not publish
    # the already served appointment verbatim as a new development.
    new_stage = re.search(r"正式就任|就任した|初会見|撤回|延期|辞任|事業計画|戦略を発表|工場.{0,15}(?:開設|建設)|買収|リコール", headline)
    if official_day and not new_stage:
        target_day = f"{effective[0]}年{effective[1]}月{effective[2]}日"
        for row in prior:
            if not official_day <= str(row.get("date") or "") < issue_date:
                continue
            ptitle = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(row.get("title") or ""))).replace("竃", "竈")
            context = ptitle + unicodedata.normalize("NFKC", str(row.get("summary") or ""))
            if (name in ptitle and "社長" in ptitle and target_day in context):
                return True
    for part in [headline, *points]:
        part = unicodedata.normalize("NFKC", part)
        if re.search(r"臨時株主総会.{0,45}(?:任命|選任|決議|決定)", part):
            return True
        for match in re.finditer(r"(20\d{2})年(\d{1,2})月(\d{1,2})日\s*(?:付|に)\s*(?:で)?"
                                 r"[^。]{0,12}(?:社長[^。]{0,8})?(?:就任|着任)", part):
            if tuple(map(int, match.groups())) != effective:
                return True
    return False



def verified_feed_launch_title(category, title, record):
    """Accept a first-party launch headline only with the same action in its body."""
    if (record.get("verification_method") != "direct_fetch"
            or record.get("source_class") != "official"
            or record.get("article_body_policy") != ARTICLE_BODY_POLICY_V2
            or not actual_article_body(record)):
        return False
    if record.get("official_rss_verify_article") is True:
        primary = record.get("publisher_url", "")
        target = urllib.parse.urlsplit(record.get("url", ""))
        source = next((row for candidates in configured_official_depth_sources().get(category.get("label"), {}).values()
                       for row in candidates if row.get("url") == primary and row.get("official_rss_verify_article")), None)
        if (not source or target.scheme != "https"
                or target.netloc != urllib.parse.urlsplit(primary).netloc
                or not target.path.startswith(source["official_rss_article_prefix"])):
            return False
    else:
        from night_signal_release_routes import allowed_listing_record
        if not allowed_listing_record(category.get("label"), record):
            return False
    normalize = lambda t: " ".join(unicodedata.normalize("NFKC", t).casefold().split())
    head = normalize(title).rsplit(" | ", 1)[0]
    match = re.fullmatch(r"(introducing|announcing|launching) (.{3,125})", head)
    if not match:
        return False
    body = normalize(record["excerpt"][:850])
    verb, subject = match.groups()
    return bool(re.search(r"\bwe(?:['’]re| are) " + verb + " " + re.escape(subject)
                          + r"(?=$|[\s:,.!?])", body))


def record_title_has_material_change(
    category: dict[str, Any],
    title: str,
    record: dict[str, Any],
) -> bool:
    """Require the headline itself to identify a realized update or result."""
    excerpt = reader_facing_text(
        record.get("excerpt") or record.get("evidence") or "",
        2400,
    )
    if (
        category.get("label") == "YOASOBI / 幾田りら"
        and re.search(r"\bYOASOBI\b.{0,100}\b(?:to return|to perform|to hold)\b.{0,100}\btour\b", title, re.I)
        and re.search(r"\bwill (?:hold|perform)\b.{0,160}\bstadium\b.{0,80}\bon\s+[A-Za-z]+\s+\d{1,2},\s+20\d{2}", excerpt, re.I)
        and record_evidence_depth(title, record) == "body"
    ):
        return True
    return bool(
        material_infrastructure_negotiation(category, title, record)
        or official_mexico_minimum_wage_decision(category, title, record)
        or official_honda_leadership_notice(category, title, record)
        or verified_feed_launch_title(category, title, record)
        or REALIZED_MATERIAL_CHANGE_RE.search(title)
        or ai_control_material_title(title)
        or MATERIAL_RESULT_TITLE_RE.search(title)
        or (re.search(r"オールスター|ALL[ -]STAR", title, re.I) and "選出" in title)
        or ACTUAL_EARNINGS_EVENT_RE.search(title)
        or (
            category.get("allow_sports_results", False)
            and SPORTS_RESULT_RE.search(title)
        )
        or (
            state_contract.ANALYSIS_HEADLINE_RE.search(title)
            and state_contract.ANALYSIS_REASONING_RE.search(excerpt)
        )
    )


MACRO_PERSONAL_FEATURE_RE = re.compile(
    r"登山家|登頂|8000メートル峰|8,000メートル峰|配当生活|高配当株特集|"
    r"投資体験|資産形成術|貯金術|節約術|ニュースな本|"
    r"\b(?:personal investing journey|my dividend income|mountaineer|mountaineering|climber|book excerpt)\b",
    re.I,
)
MACRO_PERSONAL_GUIDE_RE = re.compile(
    r"つくり方|作り方|儲け方|稼ぎ方|買い方|おすすめ銘柄|オススメ銘柄|"
    r"\b(?:how to (?:invest|save|make money)|stocks to buy|best dividend stocks)\b",
    re.I,
)
MACRO_SUBJECT_EXTRA_RE = re.compile(
    r"iDeCo|NISA|確定拠出年金|年金制度|社会保険料|最低賃金|関税|輸出|輸入|貿易|"
    r"消費支出|財政|金融政策|雇用統計|政策金利|景気動向|投資収支|"
    r"\b(?:pension reform|retirement contributions?|trade balance|exchange rates?|"
    r"fiscal policy|monetary policy|unemployment|payrolls?|consumer prices?|wages?|"
    r"gross domestic product|interest rates?|minimum wage|industrial production|"
    r"stock market|foreign direct investment)\b",
    re.I,
)
MACRO_POLICY_ACTOR_RE = re.compile(
    r"日銀|日本銀行|財務省|経産省|内閣府|厚労省|中央銀行|FRB|連邦準備|"
    r"\b(?:central bank|Federal Reserve|Bank of Japan|PBOC|RBI|Treasury|Ministry of Finance)\b",
    re.I,
)


def macro_subject_relevant(category_label: str, title: str, body: str = "") -> bool:
    """Require an economic subject, not an incidental profession or page-shell term."""
    topic_re = MACRO_TOPIC_SCOPE_RE.get(category_label)
    if topic_re is None:
        return True
    if category_label == "アジア経済" and ai_control_material_title(title) and AI_CONTROL_REGION_RE.search(f"{title} {body[:1600]}"):
        return True
    if MACRO_PERSONAL_FEATURE_RE.search(title) or MACRO_PERSONAL_GUIDE_RE.search(title):
        return False
    if ACTUAL_EARNINGS_EVENT_RE.search(title) or MATERIAL_EARNINGS_EXCEPTION_RE.search(title):
        return True
    if topic_re.search(title) or MACRO_SUBJECT_EXTRA_RE.search(title):
        return True
    return bool(
        MACRO_POLICY_ACTOR_RE.search(title)
        and REALIZED_MATERIAL_CHANGE_RE.search(title)
        and (topic_re.search(body[:600]) or MACRO_SUBJECT_EXTRA_RE.search(body[:600]))
    )


def record_matches_macro_scope(
    category: dict[str, Any],
    title: str,
    record: dict[str, Any],
) -> bool:
    """Keep geographic macro items inside their configured region."""
    scope_re = MACRO_CATEGORY_SCOPE_RE.get(str(category.get("label", "")))
    if official_mexico_minimum_wage_decision(category, title, record):
        return True
    if scope_re is None:
        return True
    material_text = article_source_window(record)[:1600]
    if category.get("label") == "北米経済" and north_america_infrastructure_investment(title, material_text):
        return True
    if not macro_subject_relevant(str(category.get("label", "")), title, material_text):
        return False
    if (
        category.get("label") == "アジア経済"
        and ai_control_material_title(title)
        and AI_CONTROL_REGION_RE.search(f"{title} {material_text}")
    ):
        return True
    body_scope_re = MACRO_BODY_SCOPE_RE.get(str(category.get("label", "")))
    region_match = bool(
        scope_re.search(title)
        or (body_scope_re is not None and body_scope_re.search(material_text))
    )
    topic_re = MACRO_TOPIC_SCOPE_RE.get(str(category.get("label", "")))
    if ACTUAL_EARNINGS_EVENT_RE.search(title):
        return True
    if (
        str(category.get("label", "")) == "日本経済"
        and MATERIAL_EARNINGS_EXCEPTION_RE.search(title)
        and re.search(r"[一-龯ぁ-んァ-ヶ]", title)
    ):
        return True
    return bool(
        region_match
        and topic_re is not None
        and (topic_re.search(title) or MACRO_SUBJECT_EXTRA_RE.search(title)
             or MACRO_POLICY_ACTOR_RE.search(title))
    )


def headline_supports_distinct_summary(title: str) -> bool:
    """Return whether a headline states detail that can sit outside a shorter title."""
    text = canonical_article_match_text(title)
    numbers = re.findall(r"(?<![a-z])\d+(?:\.\d+)?(?![a-z])", text)
    material_numbers = [
        value
        for value in numbers
        if not re.fullmatch(r"(?:19|20)\d{2}", value)
    ]
    if material_numbers:
        return bool(PUBLICATION_EVENT_RE.search(text))
    if re.search(
        r"[、;；]|(?:ため|目的|向け|分野|領域|対象|条件|理由|背景|結果|"
        r"が続く|に続く|へ展開|まで拡大|を通じて)",
        text,
    ):
        return True
    connectors = re.findall(
        r"\b(?:with|to|for|after|while|across|using)\b",
        text,
    )
    return len(connectors) >= 2 and bool(
        {"with", "for", "while", "across", "using"} & set(connectors)
    )


def record_evidence_depth(title: str, record: dict[str, Any]) -> str:
    """Describe the strongest source-backed text available to the editor."""
    if record.get("article_body_policy") == "search-snippet-v1" or record.get("body_transport_limit_reached"):
        return "headline" if headline_supports_distinct_summary(title) else "none"
    if record_has_material_body(title, record):
        return "body"
    excerpt = str(record.get("excerpt") or record.get("evidence") or "")
    if (
        record.get("source_class") == "discovered_media"
        and record.get("observed")
        and headline_supports_distinct_summary(title)
        and not state_contract.navigation_shell_text(f"{title} {excerpt}")
    ):
        return "headline"
    return "none"


SPACEX_AVIATION_SCOPE_FROM = "2026-12-11"
_FALCON_AIRCRAFT_ENTITY = re.compile(
    r"\bFalcon\s+(?:Technic|Luxe|Aviation(?:\s+Services)?)\b|"
    r"ファルコン[・\s]*(?:テクニック|リュクス|アビエーション)|"
    r"\b(?:Dassault\s+Falcon|Falcon\s+(?:2000|900|6X|7X|8X|10X))\b|"
    r"ダッソー[・\s]*ファルコン",
    re.I,
)
_CIVIL_AIRCRAFT_EVENT = re.compile(
    r"\b(?:business aviation|business jets?|charter (?:jets?|operators?)|"
    r"aircraft (?:maintenance|modifications?)|Challenger\s*605|Gogo(?:\s+Galileo)?\s+HDX)\b|"
    r"チャレンジャー\s*605|ビジネスジェット|機内\s*Wi[-‐ ]?Fi|航空機整備",
    re.I,
)
_FALCON_SPACE_EVENT = re.compile(
    r"(?<![A-Za-z0-9])(?:SpaceX|Starlink|Starship|Falcon\s*(?:9|Heavy)|Dragon\s+(?:capsule|spacecraft))(?![A-Za-z0-9])|"
    r"スペース\s*[XＸ]|スターリンク|スターシップ|ファルコン[・\s]*(?:[9９]|ヘビー)|"
    r"ドラゴン宇宙船",
    re.I,
)


def spacex_aviation_name_collision(category_label: str, title: str, source_titles: list[str], issue_date: str, source_context: str = "") -> bool:
    """Reject grounded civil-aviation namesakes, not articles merely missing a watch tag."""
    if category_label != "SpaceX" or issue_date < SPACEX_AVIATION_SCOPE_FROM:
        return False
    title = unicodedata.normalize("NFKC", title)
    titles = [unicodedata.normalize("NFKC", value) for value in source_titles]
    if not _FALCON_AIRCRAFT_ENTITY.search(title):
        return False
    # Corroborate the civil subject in a single cited headline; a watch-topic label
    # or an incidental term in another source does not identify the contracting parties.
    corroborated = [value for value in titles
                    if _FALCON_AIRCRAFT_ENTITY.search(value) and _CIVIL_AIRCRAFT_EVENT.search(value)]
    specific_aviation = _CIVIL_AIRCRAFT_EVENT.search(title) or _CIVIL_AIRCRAFT_EVENT.search(source_context)
    # The original release title may name the parties and venue but omit the aircraft model.
    known_party = any(_FALCON_AIRCRAFT_ENTITY.search(value) for value in titles)
    if not (corroborated or (specific_aviation and known_party)):
        return False
    # Allow a real business link only when the same source headline or a
    # single source sentence actually couples the aircraft party to it.
    source_sentences = re.split(r"[.!?。！？\n]+", source_context)
    direct_body_link = any(
        _FALCON_AIRCRAFT_ENTITY.search(value) and _FALCON_SPACE_EVENT.search(value)
        and re.search(r"\b(?:install\w*|integrat\w*|contract\w*|selected|partner\w*)\b|搭載|設置|契約|提携", value, re.I)
        for value in source_sentences
    )
    if direct_body_link and (title in titles or _FALCON_SPACE_EVENT.search(title)):
        return False
    return not (_FALCON_SPACE_EVENT.search(title) and any(
        _FALCON_AIRCRAFT_ENTITY.search(value) and _FALCON_SPACE_EVENT.search(value)
        for value in titles
    ))


EDITOR_SCOPE_POLICY_V2_FROM = "2026-12-01"

def known_subject_mismatch_v2(category_label: str, title: str) -> bool:
    """Unambiguous subject collisions found in published/queued real issues."""
    if category_label == "SpaceX":
        return bool(re.search(
            r"(?:\bFalcon\b|ファルコン|FALCON).{0,60}(?:署名方式|暗号|量子耐性|"
            r"signature scheme|digital signature|post.quantum|cryptograph)|"
            r"(?:署名方式|暗号|量子耐性|signature scheme|cryptograph).{0,60}\bFalcon\b",
            title, re.I))
    if category_label in MACRO_CATEGORY_SCOPE_RE:
        return bool(re.search(
            r"Chicken and Garden Update|鶏の飼育日記|"
            r"\bfed up with drivers\b.{0,130}\b(?:trash|garbage|dumping)\b|"
            r"(?:日銀|日本銀行|BOJ).{0,50}(?:金融教育コンテスト|日銀グランプリ)",
            title, re.I))
    return False


EDITOR_SCOPE_POLICY_V3_FROM = "2026-12-02"

def known_subject_mismatch_v3(category_label: str, title: str, source_text: str = "") -> bool:
    """Narrow subject collisions reproduced in the Dec 1 edition."""
    if category_label == "SpaceX" and re.search(r"\bCrowdStrike\b|Falcon\s+Cloud\s+Security|クラウドストライク", title, re.I):
        return not bool(re.search(r"SpaceX|スペース\s*X|Starlink|スターリンク", title, re.I))
    if category_label == "Honda" and re.search(r"硬式野球部|野球部", title):
        return bool(re.search(r"勇退|退任|選手|コーチ|試合|大会", title))
    if category_label == "SoftBank" and re.search(r"年俸|打率|本塁打|契約更改|選手|ホークス", title):
        return bool(re.search(r"野球|ホークス|年俸|打率|本塁打|契約更改", title))
    if category_label == "Honda" and re.search(r"(?:ホンダ|Honda).{0,40}(?:勇退|野球選手|野球部)|本田[一-龯]{2,}(?:氏|さん)", title, re.I):
        return not bool(re.search(r"本田技研|Honda\s*(?:Motor|Aircraft)|ホンダ(?:技研|自動車|航空)", title, re.I))
    if category_label == "日本経済" and re.search(r"(?:ドイツ|独[・\s]|Germany|German).{0,40}(?:CPI|消費者物価|インフレ|inflation)", title, re.I):
        return not bool(re.search(r"日本経済|日銀|日本銀行|日本企業|日本株|円相場|円高|円安|\bBOJ\b", title, re.I))
    if category_label == "OpenAI" and re.search(r"ChatGPT\s*Health|ChatGPTヘルス", title, re.I) and source_text:
        return not bool(re.search(r"ChatGPT\s*Health|ChatGPTヘルス", source_text, re.I))
    return False


def roster_name_collision(label, issue_date, title, body):
    """Require person and sports context together. Keep corporate and team evidence."""
    if label != "Honda" or issue_date < "2026-12-31":
        return False
    text = title + " " + body
    if "本田" not in text or re.search(
            r"ホンダ|本田技研|本田自動車|\bHonda\b|\bHRC\b|二輪メーカー|自動車メーカー", text, re.I):
        return False
    person = re.search(r"本田(?:[＆&]|選手|投手|監督|[一-龯ぁ-んァ-ヶ]{1,5}(?:選手|投手|氏|、|が|は|を|の|へ))", text)
    return bool(person and re.search(r"駅伝|往路|区間エントリー|球団|移籍|入団|退団|現役引退|ドラフト指名|育成契約", text))


def known_subject_mismatch_v4(category_label: str, title: str, source_text: str = "") -> bool:
    """Reproduced subject collisions not covered by the previous detector."""
    if category_label == "Honda" and re.search(r"木更津総合.{0,20}強打者|Honda.{0,30}硬式野球部", title + " " + source_text[:250], re.I):
        return bool(re.search(r"勇退|野球|選手|強打者", title))
    if category_label == "日本経済" and re.search(r"^(?:韓国|South Korea|Korea).{0,45}(?:国税|税収|税収入|tax revenue)", title, re.I):
        return not bool(re.search(r"日本経済|日銀|日本銀行|日本企業|日本株|円相場|円高|円安|\bBOJ\b", title, re.I))
    if category_label == "F1" and re.search(r"^On This Day\b|^On this day\b", title, re.I):
        return not bool(re.search(r"newly disclosed|new evidence|new interview|newly revealed", title, re.I))
    return False


def contaminated_reader_fact_v3(fact: str) -> bool:
    """Reject explicit navigation or unrelated numbered story lists."""
    if re.search(r"Comments\s+Leave a Reply|Advertisement\s+Advertisement|"
                 r"Google優先ソースに追加|Googleに追加\s+Googleで好みのソース|"
                 r"他にも興味を持つかもしれないニュース|Google検索でギズモードを\s*お気に入りに追加|"
                 r"Keep reading\s*\*\s*\*\s*\*|\bRanking\s+1\s*\.", fact,re.I):
        return True
    ranked = re.findall(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s*20\d{2}\s+\d{1,2}:\d{2}\s+[\d,]+\s+\d+\s*\.", fact,re.I)
    return len(ranked)>=2


def pmi_headline_mismatch_v3(title: str, facts: list[str]) -> bool:
    """Do not present a production sub-index as headline manufacturing PMI."""
    if not re.search(r"中国.{0,12}製造業\s*PMI.{0,12}(?:拡張圏|拡大圏)", title,re.I):
        return False
    if re.search(r"生産指数|生産サブ指数|production index",title,re.I):
        return False
    for fact in facts:
        match = re.search(r"製造業(?:購買担当者景気指数[（(])?\s*PMI[）)]?(?:は|が|：|:)\s*(?:\d{1,2}月に)?\s*(\d{2}(?:\.\d+)?)",fact,re.I)
        if match and float(match.group(1))<50:
            return True
    return False


def historical_ipo_headline_v2(title: str, facts: list[str], issue_date: str) -> bool:
    """An IPO retrospective must be titled by the new disclosure, not old listing."""
    if not re.search(r"IPO.{0,30}(?:実施|上場|調達)|上場.{0,30}(?:実施|調達)|"
                     r"\b(?:completes?|raises?|holds?)\b.{0,40}\bIPO\b", title, re.I):
        return False
    if re.search(r"判明|新たに公表|新資料|内訳|分析|検証|disclos|analysis|new filing", title, re.I):
        return False
    reference = date.fromisoformat(issue_date)
    dates = set()
    for fact in facts:
        if re.search(r"IPO|上場|新規株式公開|the offering took place", fact, re.I):
            dates.update(explicit_title_event_dates(fact, reference))
    return bool(dates) and all((reference - d).days > 7 for d in dates)


def publication_evidence_record(
    category: dict[str, Any],
    issue_date: str,
    record: dict[str, Any],
) -> bool:
    """Return whether a coverage record can support a public update."""
    if (
        not record.get("observed")
        or not valid_date(record.get("published_date"), issue_date)
        or not record_document_is_current(record, issue_date)
        or record_is_delayed_untrusted_recap(record, issue_date)
    ):
        return False
    title = record_public_title(record)
    excerpt = reader_facing_text(record.get("excerpt") or record.get("evidence") or "", 2400)
    category_label = str(category.get("label", ""))
    active_business_scope = category_label == "SoftBank" and issue_date >= business_scope.ACTIVATION_DATE
    if (
        not title
        or not excerpt
        or (active_business_scope and business_scope.source_reason(title, editor_source_text(record, 2200)))
        or spacex_aviation_name_collision(category_label, title, [title], issue_date, excerpt)
        or (issue_date >= EDITOR_SCOPE_POLICY_V2_FROM and known_subject_mismatch_v2(category_label, title))
        or (not active_business_scope and issue_date >= EDITOR_SCOPE_POLICY_V3_FROM and known_subject_mismatch_v3(category_label, title))
        or roster_name_collision(category_label, issue_date, title, excerpt)
        or (issue_date >= EDITOR_PUBLISHER_CHROME_V4_FROM and known_subject_mismatch_v4(category_label, title, excerpt))
        or not editor_candidate_boundary(
            category_label,
            title,
            excerpt,
            source_label=str(record.get("label", "")),
        )
        or record_is_aggregate_digest(title, record)
        or record_is_routine_sports_schedule(category, title, record)
        or record_is_low_importance_routine(category, title, record, issue_date)
        or not record_title_has_material_change(category, title, record)
        or not record_matches_macro_scope(category, title, record)
        or record_evidence_depth(title, record) == "none"
    ):
        return False
    return True


def publication_evidence_records(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    if category.get("label") == "SoftBank" and issue_date >= business_scope.ACTIVATION_DATE:
        records = [
            record for record in records if not business_scope.source_reason(
                record_public_title(record), editor_source_text(record, 2200)
            )
        ]
    if issue_date >= TEMPORAL_SOURCE_V1_FROM:
        # Establish the actual source date before cluster selection; an old
        # syndication cannot crowd out an independently dated newer event.
        corrected_records = []
        for record in records:
            stamp = headline_dateline(str(record.get("title") or ""), str(record.get("excerpt") or ""), date.fromisoformat(issue_date))
            if stamp is not None:
                if not valid_date(stamp.isoformat(), issue_date):
                    continue
                if stamp.isoformat() != record.get("published_date"):
                    record = {**record, "discovery_published_date": record.get("discovery_published_date") or record.get("published_date"),
                              "published_date": stamp.isoformat()}
            corrected_records.append(record)
        records = corrected_records
    for record in select_clustered_evidence(category, records, issue_date):
        url = str(record.get("url", ""))
        if (
            url in seen_urls
            or not publication_evidence_record(category, issue_date, record)
        ):
            continue
        seen_urls.add(url)
        selected.append(record)
    return selected


def editor_evidence_records(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
) -> list[tuple[str, dict[str, Any]]]:
    """Assign stable request-local ids to every publishable evidence record."""
    return [
        (f"e{index:03d}", record)
        for index, record in enumerate(
            publication_evidence_records(category, issue_date, records),
            start=1,
        )
    ]


def expand_explicit_currency_scales(value: str) -> str:
    """Expand financial abbreviations only when a currency symbol is explicit."""
    scales = {"mn": "million", "bn": "billion", "tn": "trillion"}
    return re.sub(
        r"([$€£]\s*\d[\d,]*(?:\.\d+)?)\s*(mn|bn|tn)\b",
        lambda m: f"{m[1]} {scales[m[2].casefold()]}",
        value,
        flags=re.IGNORECASE,
    )


def normalized_financial_amounts(value: str) -> tuple[list[tuple[str, float]], str]:
    value = expand_explicit_currency_scales(value)
    amounts: list[tuple[str, float]] = []
    spans: list[tuple[int, int]] = []
    japanese_number = (
        r"(?:\d[\d,]*(?:\.\d+)?\s*(?:兆|億|万|千)\s*)+"
        r"(?:\d[\d,]*(?:\.\d+)?)?"
    )
    japanese = re.compile(
        rf"(?P<number>{japanese_number})\s*(?P<currency>米ドル|ドル|円|ユーロ|ポンド)"
    )
    japanese_range = re.compile(
        rf"(?P<left>{japanese_number})\s*[～〜–—-]\s*"
        rf"(?P<right>{japanese_number})\s*(?P<currency>米ドル|ドル|円|ユーロ|ポンド)"
    )
    unit_scale = {"兆": 1e12, "億": 1e8, "万": 1e4, "千": 1e3}
    currency_map = {"米ドル": "USD", "ドル": "USD", "円": "JPY", "ユーロ": "EUR", "ポンド": "GBP"}

    def japanese_amount(raw: str) -> float:
        total = sum(
            float(number.replace(",", "")) * unit_scale[unit]
            for number, unit in re.findall(
                r"(\d[\d,]*(?:\.\d+)?)\s*(兆|億|万|千)", raw
            )
        )
        trailing = re.search(r"(?:兆|億|万|千)\s*(\d[\d,]*(?:\.\d+)?)\s*$", raw)
        return total + (
            float(trailing.group(1).replace(",", "")) if trailing else 0.0
        )

    for match in japanese_range.finditer(value):
        currency = currency_map[match.group("currency")]
        amounts.extend(
            [
                (currency, japanese_amount(match.group("left"))),
                (currency, japanese_amount(match.group("right"))),
            ]
        )
        spans.append(match.span())
    for match in japanese.finditer(value):
        if any(match.start() < end and match.end() > start for start, end in spans):
            continue
        amounts.append(
            (
                currency_map[match.group("currency")],
                japanese_amount(match.group("number")),
            )
        )
        spans.append(match.span())
    plain_japanese = re.compile(
        r"(?P<number>\d[\d,]*(?:[.．]\d+)?)\s*"
        r"(?P<currency>米ドル|ドル|円|ユーロ|ポンド)"
    )
    for match in plain_japanese.finditer(value):
        if any(match.start() < end and match.end() > start for start, end in spans):
            continue
        amounts.append(
            (
                currency_map[match.group("currency")],
                float(match.group("number").replace(",", "").replace("．", ".")),
            )
        )
        spans.append(match.span())
    english = re.compile(
        r"(?:(?P<symbol>[$€£])\s*)?"
        r"(?P<number>\d[\d,]*(?:\.\d+)?)\s*"
        r"(?P<unit>trillion|billion|million)"
        r"(?:\s*(?P<word>(?:(?:U\.S\.|US)\s*)?dollars?|euros?|pounds?|yen))?",
        re.I,
    )
    english_scale = {"trillion": 1e12, "billion": 1e9, "million": 1e6}
    english_currency = {
        "$": "USD",
        "€": "EUR",
        "£": "GBP",
        "dollar": "USD",
        "dollars": "USD",
        "euro": "EUR",
        "euros": "EUR",
        "pound": "GBP",
        "pounds": "GBP",
        "yen": "JPY",
    }
    for match in english.finditer(value):
        marker = (match.group("symbol") or match.group("word") or "").lower()
        if not marker:
            continue
        amounts.append(
            (
                english_currency.get(re.sub(r"^u\.?s\.?\s*", "", marker), "UNSPECIFIED"),
                float(match.group("number").replace(",", ""))
                * english_scale[match.group("unit").lower()],
            )
        )
        spans.append(match.span())
    plain_english = re.compile(
        r"(?:(?P<symbol>[$€£])\s*(?P<symbol_number>\d[\d,]*(?:\.\d+)?)|"
        r"(?P<word_number>\d[\d,]*(?:\.\d+)?)\s*"
        r"(?P<word>dollars?|euros?|pounds?|yen))",
        re.I,
    )
    for match in plain_english.finditer(value):
        if any(match.start() < end and match.end() > start for start, end in spans):
            continue
        marker = (match.group("symbol") or match.group("word") or "").lower()
        number = match.group("symbol_number") or match.group("word_number") or "0"
        amounts.append(
            (
                english_currency[marker],
                float(number.replace(",", "")),
            )
        )
        spans.append(match.span())
    stripped = list(value)
    for start, end in spans:
        stripped[start:end] = " " * (end - start)
    return amounts, "".join(stripped)


def numeric_literals(value: str) -> set[float]:
    value = value.replace("．", ".").replace("，", ",")
    value = re.sub(
        r"(?<!\d)(\d+)分(\d{1,2})秒(\d{1,3})(?!\d)",
        lambda match: f"{match.group(1)} {match.group(2)}.{match.group(3)}",
        value,
    )
    value = re.sub(
        r"(?<![\d,])(\d{1,3}),(\d{1,2})(?![\d,])",
        lambda match: f"{match.group(1)}.{match.group(2)}",
        value,
    )
    return {
        float(number.replace(",", ""))
        for number in re.findall(r"\d[\d,]*(?:\.\d+)?", value)
    }


def normalized_scaled_numbers(value: str) -> tuple[set[float], str]:
    value = expand_explicit_currency_scales(value)
    pattern = re.compile(
        r"(?<![\d.])((?:\d[\d,]*(?:\.\d+)?\s*(?:兆|億|万|千))+)([0-9][0-9,]*)?"
    )
    scale = {"兆": 1e12, "億": 1e8, "万": 1e4, "千": 1e3}
    numbers: set[float] = set()
    stripped = list(value)
    for match in pattern.finditer(value):
        numbers.add(
            sum(
                float(number.replace(",", "")) * scale[unit]
                for number, unit in re.findall(
                    r"(\d[\d,]*(?:\.\d+)?)\s*(兆|億|万|千)",
                    match.group(1),
                )
            ) + float((match.group(2) or "0").replace(",", ""))
        )
        stripped[match.start() : match.end()] = " " * (match.end() - match.start())
    english_pattern = re.compile(
        r"(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*[-–—]?\s*"
        r"(trillion|billion|million|thousand|lakhs?|crores?)\b",
        re.I,
    )
    english_scale = {
        "trillion": 1e12,
        "billion": 1e9,
        "million": 1e6,
        "thousand": 1e3,
        "lakh": 1e5,
        "lakhs": 1e5,
        "crore": 1e7,
        "crores": 1e7,
    }
    for match in english_pattern.finditer(value):
        numbers.add(
            float(match.group(1).replace(",", ""))
            * english_scale[match.group(2).lower()]
        )
        stripped[match.start() : match.end()] = " " * (match.end() - match.start())
    return numbers, "".join(stripped)


def numeric_claims(value: str) -> set[float]:
    scaled, remainder = normalized_scaled_numbers(value)
    short_years: set[float] = set()
    short_year_spans: list[tuple[int, int]] = []
    for match in re.finditer(r"(?<!\d)(\d{2})年(?!間)", remainder):
        year = int(match.group(1))
        short_years.add(float((2000 if year <= 49 else 1900) + year))
        short_year_spans.append(match.span())
    if short_year_spans:
        stripped = list(remainder)
        for start, end in short_year_spans:
            stripped[start:end] = " " * (end - start)
        remainder = "".join(stripped)
    period_components = {
        float(component)
        for match in re.finditer(
            r"(?<!\d)((?:19|20)\d{2})[./-](0?[1-9]|1[0-2])(?=$|[./\-\s])",
            remainder,
        )
        for component in match.groups()
    }
    word_numbers = {
        float(ENGLISH_NUMBER_WORD_VALUES[match.group(0).lower()])
        for match in re.finditer(
            r"\b(?:" + "|".join(ENGLISH_NUMBER_WORD_VALUES) + r")\b",
            remainder,
            flags=re.I,
        )
    }
    month_numbers = {
        float(ENGLISH_MONTH_VALUES[match.group(0).lower()])
        for match in re.finditer(
            r"\b(?:" + "|".join(ENGLISH_MONTH_VALUES) + r")\b",
            remainder,
            flags=re.I,
        )
    }
    return (
        scaled
        | short_years
        | numeric_literals(remainder)
        | word_numbers
        | month_numbers
        | period_components
    )


def numeric_claim_supported(
    claimed: float,
    evidence_numbers: set[float],
    *,
    approximate: bool,
) -> bool:
    if claimed in evidence_numbers:
        return True
    if not approximate or claimed == 0:
        return False
    return any(
        abs(claimed - observed) <= max(1.0, abs(observed) * 0.01)
        for observed in evidence_numbers
    )


def source_requires_japanese_translation(value: str) -> bool:
    """Recognize source prose that cannot be lexically compared with Japanese copy."""
    kana = len(re.findall(r"[\u3040-\u30ff]", value))
    if kana >= 6:
        return False
    latin = len(re.findall(r"[A-Za-z]", value))
    hangul = len(re.findall(r"[\uac00-\ud7af]", value))
    han = len(re.findall(r"[\u3400-\u9fff]", value))
    return latin >= 24 or hangul >= 12 or (kana == 0 and han >= 18)


def fact_supported_by_records(
    fact: str,
    source_records: list[dict[str, Any]],
) -> bool:
    fact_amounts, fact_without_amounts = normalized_financial_amounts(fact)
    fact_numbers = numeric_claims(fact_without_amounts)
    approximate_numbers = bool(re.search(r"(?:約|およそ|ほぼ|程度|以上|超)", fact))
    for record in source_records:
        title = record_public_title(record)
        body = reader_facing_text(
            str(record.get("excerpt") or record.get("evidence") or ""),
            8500,
        )
        evidence = reader_facing_text(
            f"{record.get('title', '')} {body}",
            8500,
        )
        evidence_amounts, evidence_without_amounts = normalized_financial_amounts(
            evidence
        )
        evidence_numbers = numeric_claims(evidence_without_amounts)
        if any(
            not numeric_claim_supported(
                number,
                evidence_numbers,
                approximate=approximate_numbers,
            )
            for number in fact_numbers
        ):
            continue
        if any(
            not any(
                (fact_currency == evidence_currency or "UNSPECIFIED" in {fact_currency, evidence_currency})
                and abs(fact_amount - evidence_amount)
                <= max(1.0, abs(fact_amount) * 1e-9)
                for evidence_currency, evidence_amount in evidence_amounts
            )
            for fact_currency, fact_amount in fact_amounts
        ):
            continue
        if source_requires_japanese_translation(evidence):
            fact_anchors = {
                value.casefold()
                for value in re.findall(r"[A-Za-z][A-Za-z0-9.+-]{1,}", fact)
                if value.casefold()
                not in {"ai", "the", "and", "for", "with", "from"}
            }
            evidence_anchors = {
                value.casefold()
                for value in re.findall(
                    r"[A-Za-z][A-Za-z0-9.+-]{1,}", evidence
                )
            }
            if (
                bool(fact_numbers)
                or bool(fact_amounts)
                or (
                    record_has_material_body(title, record)
                    and bool(fact_anchors & evidence_anchors)
                )
            ):
                return True
            continue
        if (
            state_contract.materially_same_fact(fact, title)
            or state_contract.text_overlap(fact, evidence) >= 1
        ):
            return True
    return False


def facts_add_information_beyond_title(title: str, facts: list[str]) -> bool:
    return bool(facts) and any(
        state_contract.fact_adds_information(title, fact) for fact in facts
    )


def support_quote_from_record(fact: str, record: dict[str, Any]) -> str:
    """Select a deterministic source span for an editor fact."""
    raw_title = compact_text(str(record.get("title", "")), 320)
    raw_body = compact_text(
        str(record.get("excerpt") or record.get("evidence") or ""),
        8500,
    )
    candidates = list(
        dict.fromkeys(
            value
            for value in [raw_title, *sentence_parts(raw_body)]
            if 8 <= len(value) <= 320
        )
    )
    if not candidates:
        return compact_text(raw_title or raw_body, 320)
    fact_numbers = set(re.findall(r"\d+(?:\.\d+)?", fact))

    def relevance(value: str) -> tuple[int, int, int, int]:
        value_numbers = set(re.findall(r"\d+(?:\.\d+)?", value))
        return (
            len(fact_numbers & value_numbers),
            state_contract.text_overlap(fact, value),
            int(state_contract.materially_same_fact(fact, value)),
            min(len(value), 180),
        )

    return max(candidates, key=relevance)


HTTP_CHARSET_ALIASES = {
    # Microsoft/IANA aliases that are emitted by Japanese publisher servers
    # but are not registered codec names in every Python runtime.
    "cp51932": "euc_jp",
    "windows-31j": "cp932",
    "x-euc-jp": "euc_jp",
    "x-sjis": "cp932",
}


def decode_http_text(raw: bytes, content_type: str) -> str:
    """Decode a response without letting one vendor charset abort collection."""
    charset_match = re.search(
        r"charset\s*=\s*[\"']?([A-Za-z0-9._-]+)",
        content_type,
        re.I,
    )
    declared = charset_match.group(1) if charset_match else "utf-8"
    normalized = declared.casefold().replace("_", "-")
    charset = HTTP_CHARSET_ALIASES.get(normalized, declared)
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        # Unknown names are external metadata failures, not a reason to lose
        # all categories.  Prefer lossless decoding; replacement is the final
        # bounded fallback only when no common Web encoding fits.
        for fallback in ("utf-8", "cp932", "euc_jp", "iso2022_jp"):
            try:
                return raw.decode(fallback)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")


def page_text(raw: bytes, content_type: str, *, full=False) -> tuple[str, str]:
    text = decode_http_text(raw, content_type)
    if "<html" not in text[:1000].lower() and "<!doctype" not in text[:1000].lower():
        plain = compact_text(text, max(8000,len(text)) if full else 8000)
        return plain[:180], plain
    structured = structured_article_text(text, full=full)
    if structured:
        title, body = structured
        if len(body) < 600:
            parser = ArticleContainerParser(full=full)
            parser.feed(text)
            container_body = parser.text()
            if len(container_body) > len(body):
                body = (
                    container_body
                    if len(body) < 120
                    else compact_text(f"{body} {container_body}", len(body)+len(container_body)+1 if full else 8000)
                )
        return title, body
    title_match = re.search(
        r"<title[^>]*>(.*?)</title>",
        text,
        flags=re.I | re.S,
    )
    title = compact_text(title_match.group(1), 180) if title_match else ""
    parser = VisibleTextParser()
    parser.feed(text)
    source = " ".join(parser.parts)
    if full:
        article = ArticleContainerParser(full=True)
        article.feed(text)
        # Prefer article container to surrounding unrelated navigation.
        source = article.text() or source
    return title, compact_text(source, max(8000,len(source)) if full else 8000)


def request_bytes(url: str, timeout: int = 15, *, byte_limit=350_000, allow_partial=True,
                  _on_complete=None, _on_attempt=None) -> tuple[bytes, str, str]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml,application/xml,text/plain,*/*",
            "User-Agent": USER_AGENT,
        },
    )
    best_partial = b""
    best_content_type = ""
    best_resolved_url = url
    for attempt in range(2):
        with NETWORK_SEMAPHORE:
            if _on_attempt is not None:
                _on_attempt()
            with urllib.request.urlopen(request, timeout=timeout) as response:
                content_type = response.headers.get("Content-Type", "")
                resolved_url = response.geturl()
                try:
                    raw = response.read(byte_limit)
                    declared = response.headers.get('Content-Length', '')
                    if not allow_partial and str(declared).isdigit() and len(raw)<min(int(declared),byte_limit):
                        raise http.client.IncompleteRead(raw,int(declared)-len(raw))
                except http.client.IncompleteRead as exc:
                    partial = bytes(exc.partial)[:byte_limit]
                    if len(partial) > len(best_partial):
                        best_partial = partial
                        best_content_type = content_type
                        best_resolved_url = resolved_url
                    if attempt == 0:
                        continue
                    if best_partial and allow_partial:
                        return (
                            best_partial,
                            best_content_type,
                            best_resolved_url,
                        )
                    raise
                result = (raw, content_type, resolved_url)
                # An allowed partial response remains usable under the original
                # caller's policy, but must never become a reusable snapshot.
                if (_on_complete is not None and raw and
                        (not str(declared).isdigit() or len(raw) >= min(int(declared), byte_limit))):
                    _on_complete(result)
                return result
    if best_partial and allow_partial:
        return best_partial, best_content_type, best_resolved_url
    raise http.client.IncompleteRead(b"", None)


class RegisteredSourceSnapshots:
    """Exact-URL raw GET reuse for one collection only.

    Retain the bounded successful read, not a category-specific interpretation.
    Per-URL locks coalesce simultaneous checks. Failed and partial responses
    remain eligible for the other consumer's existing acquisition path.
    This is not a cross-day cache or a substitute for larger article reads.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._url_locks = {}
        self._responses = {}
        self._counts = {
            "consumer_requests": 0,
            "snapshot_hits": 0,
            "acquisition_calls": 0,
            "urlopen_attempts": 0,
            "reusable_acquisitions": 0,
            "nonreusable_acquisitions": 0,
            "failed_acquisitions": 0,
        }

    def _increment(self, key):
        with self._lock:
            self._counts[key] += 1

    def metrics(self) -> dict[str, int]:
        # Call after workers have joined for the complete accounting identity.
        # urlopen attempts include explicit retries, not internal redirects.
        # These counters cover registered URL consumers only, not all discovery.
        with self._lock:
            return {**self._counts, "distinct_requested_urls": len(self._url_locks)}

    def request(self, url: str, timeout: int = 15) -> tuple[bytes, str, str]:
        with self._lock:
            self._counts["consumer_requests"] += 1
            lock = self._url_locks.setdefault(url, threading.Lock())
        with lock:
            if url in self._responses:
                self._increment("snapshot_hits")
                return self._responses[url]

            def remember(response):
                self._responses[url] = response

            self._increment("acquisition_calls")
            try:
                result = request_bytes(
                    url, timeout=timeout, _on_complete=remember,
                    _on_attempt=lambda: self._increment("urlopen_attempts"),
                )
            except BaseException:
                self._increment("failed_acquisitions")
                raise
            self._increment("reusable_acquisitions" if url in self._responses
                            else "nonreusable_acquisitions")
            return result


def post_form_bytes(
    url: str,
    values: dict[str, str],
    timeout: int = 15,
) -> tuple[bytes, str, str]:
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(values).encode("utf-8"),
        headers={
            "Accept": "*/*",
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    with NETWORK_SEMAPHORE:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(100_000)
            content_type = response.headers.get("Content-Type", "")
            return raw, content_type, response.geturl()


def jina_url(url: str) -> str:
    return "https://r.jina.ai/http://" + re.sub(r"^https?://", "", url)


class GoogleNewsArticleParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.params: tuple[str, str, str] | None = None

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag != "div" or self.params is not None:
            return
        values = dict(attrs)
        article_id = values.get("data-n-a-id")
        timestamp = values.get("data-n-a-ts")
        signature = values.get("data-n-a-sg")
        if article_id and timestamp and signature:
            self.params = (article_id, timestamp, signature)


def google_news_decoding_params(params_url: str) -> tuple[str, str, str] | None:
    request = urllib.request.Request(
        params_url,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Encoding": "gzip",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=12) as response:
        content_type = response.headers.get("Content-Type", "")
        raw = response.read(500_000)
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            raw = gzip.decompress(raw)
        parser = GoogleNewsArticleParser()
        parser.feed(decode_http_text(raw, content_type))
        return parser.params


def _google_news_publisher_url_once(source_url: str) -> str | None:
    parsed = urllib.parse.urlparse(source_url)
    parts = [part for part in parsed.path.split("/") if part]
    if parsed.netloc.lower() != "news.google.com" or len(parts) < 2:
        return None
    if parts[-2] not in {"articles", "read"}:
        return None
    query = urllib.parse.parse_qs(parsed.query)
    query.update({"hl": ["en-US"], "gl": ["US"], "ceid": ["US:en"]})
    params_url = urllib.parse.urlunparse(
        parsed._replace(query=urllib.parse.urlencode(query, doseq=True))
    )
    try:
        params = google_news_decoding_params(params_url)
        if params is None:
            return None
        resolved_id, timestamp, signature = params
        inner = [
            "garturlreq",
            [
                [
                    "X",
                    "X",
                    ["X", "X"],
                    None,
                    None,
                    1,
                    1,
                    "US:en",
                    None,
                    1,
                    None,
                    None,
                    None,
                    None,
                    None,
                    0,
                    1,
                ],
                "X",
                "X",
                1,
                [1, 1, 1],
                1,
                1,
                None,
                0,
                0,
                None,
                0,
            ],
            resolved_id,
            int(timestamp),
            signature,
        ]
        envelope = [
            [
                [
                    "Fbv4je",
                    json.dumps(inner, ensure_ascii=False, separators=(",", ":")),
                    None,
                    "generic",
                ]
            ]
        ]
        raw, _, _ = post_form_bytes(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            {"f.req": json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))},
            timeout=12,
        )
        response_text = raw.decode("utf-8", errors="replace")
        for line in response_text.splitlines():
            line = line.strip()
            if not line.startswith("["):
                continue
            response = json.loads(line)
            for entry in response:
                if (
                    isinstance(entry, list)
                    and len(entry) >= 3
                    and entry[0] == "wrb.fr"
                    and entry[1] == "Fbv4je"
                    and isinstance(entry[2], str)
                ):
                    decoded = json.loads(entry[2])
                    publisher_url = decoded[1] if len(decoded) > 1 else None
                    if isinstance(publisher_url, str) and publisher_url.startswith(
                        ("http://", "https://")
                    ):
                        return publisher_url
    except (
        OSError,
        TimeoutError,
        ValueError,
        TypeError,
        json.JSONDecodeError,
        urllib.error.URLError,
    ):
        return None
    return None


def google_news_publisher_url(source_url: str) -> str | None:
    """Resolve a Google News article id, retrying only a failed signed request."""
    for _ in range(2):
        resolved = _google_news_publisher_url_once(source_url)
        if resolved:
            return resolved
    return None


def source_search_fallback(source: dict[str, Any]) -> dict[str, Any]:
    source_url = str(source["url"])
    parsed = urllib.parse.urlparse(source_url)
    account = f"{parsed.netloc}{parsed.path}".rstrip("/")
    queries = [
        f'site:{account} "{source["label"]}"',
        f'site:{parsed.netloc} "{source["label"]}"',
        f'"{source["label"]}"',
    ]
    excerpt = ""
    resolved_url = ""
    used_query = ""
    for query in queries:
        search_url = "https://www.bing.com/search?" + urllib.parse.urlencode(
            {"format": "rss", "q": query}
        )
        raw, content_type, resolved_url = request_bytes(search_url)
        try:
            root = ET.fromstring(raw)
            results: list[str] = []
            for item in root.findall(".//item"):
                title = compact_text(item.findtext("title") or "", 220)
                link = compact_text(item.findtext("link") or "", 1000)
                description = html_fragment_text(item.findtext("description") or "", 900)
                if not title or not link.startswith(("http://", "https://")):
                    continue
                result_host = urllib.parse.urlparse(link).netloc.lower().removeprefix("www.")
                source_host = parsed.netloc.lower().removeprefix("www.")
                if result_host != source_host and not result_host.endswith(f".{source_host}"):
                    continue
                if source.get("channel") == "sns_x":
                    source_path = parsed.path.rstrip("/").lower()
                    result_path = urllib.parse.urlparse(link).path.rstrip("/").lower()
                    if source_path and not (
                        result_path == source_path
                        or result_path.startswith(f"{source_path}/")
                    ):
                        continue
                results.append(" / ".join(part for part in (title, link, description) if part))
            excerpt = compact_text(" ".join(results), 1600)
        except ET.ParseError:
            _, excerpt = page_text(raw, content_type)
        if len(excerpt) >= 80:
            used_query = query
            break
    if len(excerpt) < 80:
        raise ValueError("source-limited search returned too little evidence")
    source_kind = "Xアカウント" if source.get("channel") == "sns_x" else "登録ソース"
    return {
        **source,
        "url": source_url,
        "observed": True,
        "resolved_url": resolved_url,
        "title": f"{source['label']}限定検索",
        "excerpt": excerpt,
        "verification_method": "source_limited_search",
        "evidence": (
            f"{source_kind}{source_url}に限定したBing RSS検索を確認した。"
            f"検索語: {used_query}。検索結果: {excerpt[:500]}"
        ),
    }


def dated_index_links(raw: bytes, index_url: str, article_prefix: str, issue_date: str):
    """Read dated same-origin article links from a registered official index."""
    origin = urllib.parse.urlsplit(index_url).netloc
    seen: set[str] = set()
    for match in re.finditer(
        r"""<a\b[^>]*\bhref=["']([^"']+)["'][^>]*>(.*?)</a\s*>""",
        raw.decode("utf-8", errors="replace"),
        re.I | re.S,
    ):
        url = urllib.parse.urljoin(index_url, html.unescape(match.group(1)))
        parsed = urllib.parse.urlsplit(url)
        if parsed.netloc != origin or not parsed.path.startswith(article_prefix) or url in seen:
            continue
        markup = match.group(2)
        posted = re.search(r"<time\b[^>]*>\s*(20\d{2}[-/.]\d{2}[-/.]\d{2})", markup, re.I)
        heading = re.search(r"<h[2-4]\b[^>]*>(.*?)</h[2-4]>", markup, re.I | re.S)
        if not posted or not heading:
            continue
        day = re.sub(r"[/.]", "-", posted.group(1))
        if not valid_date(day, issue_date):
            continue
        seen.add(url)
        yield url, day, compact_text(re.sub(r"<[^>]+>", "", heading.group(1)), 180)


def fetch_index_articles(source: dict[str, Any], issue_date: str, *, snapshots=None) -> list[dict[str, Any]]:
    index_url = str(source["url"])
    try:
        acquire = snapshots.request if snapshots is not None else request_bytes
        raw, _, _ = acquire(index_url, timeout=12)
    except (OSError, TimeoutError, urllib.error.URLError, ValueError):
        return []
    records = []
    for url, day, title in list(dated_index_links(
        raw, index_url, str(source["article_path_prefix"]), issue_date
    ))[:12]:
        fetched = fetch_source({**source, "url": url})
        if fetched.get("verification_method") not in {"direct_fetch", "reader_fetch"}:
            continue
        record = {**fetched, "title": title, "published_date": day}
        record["excerpt"] = article_source_window(record, full=True)
        if record_evidence_depth(title, record) == "body":
            records.append(record)
    return records


def official_preformatted_release(raw, content_type, path, *, now=None):
    """Extract a dated official statistical release, never its page navigation."""
    filename = re.fullmatch(r"/news\.release/archives/(cpi|empsit|realer)_(\d{8})\.htm", path)
    if not filename:
        return None
    text = decode_http_text(raw, content_type)
    for pre in re.finditer(r"<pre\b[^>]*>(.*?)</pre\s*>", text, re.I | re.S):
        body = html.unescape(re.sub(r"<[^>]+>", "", pre.group(1)))
        # BLS places the release ID either before or after the dated line.
        embargo = re.search(r"embargoed until\s+(?:USDL-\d{2}-\d+\s+)?(\d{1,2}:\d{2})\s+([ap]\.m\.)\s*"
                            r"\(ET\)\s+\w+,\s+([A-Za-z]+ \d{1,2}, \d{4})", body, re.I)
        if not embargo:
            continue
        try:
            hour, meridiem, day = embargo.groups()
            release = datetime.strptime(f"{day} {hour} {meridiem.replace('.', '').upper()}",
                                        "%B %d, %Y %I:%M %p").replace(tzinfo=ZoneInfo("America/New_York"))
        except ValueError:
            return None
        if release.strftime("%m%d%Y") != filename.group(2) or release > (now or datetime.now(JST)):
            return None
        prose = body[embargo.end():]
        heading = {"cpi": "CONSUMER PRICE INDEX", "empsit": "THE EMPLOYMENT SITUATION",
                   "realer": "REAL EARNINGS"}[filename.group(1)]
        start = re.search(rf"^\s*{heading}\s*[-–—\ufffd]\s*[A-Z]+\s+20\d{{2}}\s*$", prose, re.M)
        if not start:
            return None
        prose = prose[start.start():]
        stop = re.search(r"^\s*(?:TECHNICAL (?:NOTE|NOTES)|Table [A-Z1])\b", prose, re.M | re.I)
        return release, compact_text(prose[:stop.start()] if stop else prose, 14000)
    return None


_BOJ_STAT_NOTICE = re.compile(r"/statistics/outline/notice_(20\d{2})/[^/]+\.pdf")


def boj_notice_header_date(text: str, path: str) -> date:
    """Verify a dated first-page issuer header, not a future date in the text."""
    match_path = _BOJ_STAT_NOTICE.fullmatch(path)
    header = unicodedata.normalize("NFKC", text.partition("\f")[0])
    first = [line.strip() for line in header.splitlines() if line.strip()][:3]
    match = re.fullmatch(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", first[1]) if len(first) == 3 else None
    issuer = re.sub(r"\s+", "", first[2]) if len(first) == 3 else ""
    if not (match_path and match and match.group(1) == match_path.group(1)
            and re.fullmatch(r"日本銀行(?:[\u3400-\u9fff]{1,12}局)?", issuer)):
        raise ValueError("Bank of Japan statistics notice issuer/date mismatch")
    return date(*map(int, match.groups()))


def official_boj_pdf_notice(raw: bytes, content_type: str, path: str, day: str, title: str) -> str:
    if (content_type.split(";", 1)[0].strip().lower() != "application/pdf"
            or len(raw) > 800_000 or not raw.startswith(b"%PDF-")
            or not raw.rstrip().endswith(b"%%EOF")):
        raise ValueError("invalid or truncated Bank of Japan PDF")
    result = subprocess.run(
        ["pdftotext", "-f", "1", "-l", "8", "-enc", "UTF-8", "-", "-"],
        input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=6,
    )
    body = result.stdout.decode("utf-8")
    if boj_notice_header_date(body, path).isoformat() != day:
        raise ValueError("publication day does not match Bank of Japan PDF")
    header = next((line for line in body.partition("\f")[0].splitlines() if line.strip()), "")
    normalize = lambda value: re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))
    if not normalize(header) or normalize(header) != normalize(title):
        raise ValueError("RSS title does not match Bank of Japan PDF")
    return compact_text(body, 14000)


def official_feed_title_matches(entry_title, document_title):
    """Allow typography and a site suffix, never token-overlap alone."""
    def match_key(value):
        normalized = unicodedata.normalize("NFKC", html.unescape(value or ""))
        return " ".join(normalized.casefold().split())
    entry = match_key(entry_title)
    document = match_key(document_title)
    return bool(entry and entry in {document, document.rsplit(" | ", 1)[0]})


def fetch_official_rss_articles(source: dict[str, Any], issue_date: str, *, snapshots=None) -> list[dict[str, Any]]:
    """Bounded same-origin article discovery from a registered publisher-owned RSS feed."""
    feed_url = str(source["url"])
    origin = urllib.parse.urlsplit(feed_url).netloc
    prefix = str(source["official_rss_article_prefix"])
    boj_pdf = source.get("official_boj_statistics_pdf") is True
    verify_index_body = source.get("official_rss_verify_article") is True
    check = {**source, "observed": False, "verification_method": "unavailable"}
    try:
        if boj_pdf and feed_url != "https://www.boj.or.jp/rss/statistics.xml":
            raise ValueError("unregistered Bank of Japan feed")
        acquire = snapshots.request if snapshots is not None else request_bytes
        raw, _, resolved = acquire(feed_url, timeout=8)
        if (urllib.parse.urlsplit(resolved).netloc != origin
                or (boj_pdf and urllib.parse.urlsplit(resolved).scheme != "https")):
            raise ValueError("official RSS redirected off origin")
        root = ET.fromstring(raw)
        channel = root.find("channel")
        atom_ns = "{http://www.w3.org/2005/Atom}"
        preformatted = source.get("official_atom_preformatted_release") is True
        if preformatted and (origin != "www.bls.gov" or root.tag != atom_ns + "feed"):
            raise ValueError("unexpected statistical release feed")
        rss_ns = "{http://purl.org/rss/1.0/}"
        rdf_ns = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
        dc_date = "{http://purl.org/dc/elements/1.1/}date"
        if root.tag == "rss" and channel is not None:
            entries = ((item.findtext("link"), item.findtext("pubDate"), False, item.findtext("title"))
                       for item in channel.findall("item"))
        elif root.tag == rdf_ns + "RDF" and root.find(rss_ns + "channel") is not None:
            # RSS 1.0 publishes item nodes beside, not inside, its channel.
            entries = ((item.findtext(rss_ns + "link"), item.findtext(dc_date), True, None)
                       for item in root.findall(rss_ns + "item"))
        elif preformatted:
            entries = ((link.get("href"), entry.findtext(atom_ns + "published"), True, entry.findtext(atom_ns + "title"))
                       for entry in root.findall(atom_ns + "entry")
                       for link in entry.findall(atom_ns + "link")
                       if link.get("rel", "alternate") == "alternate")
        else:
            raise ValueError("unsupported official RSS structure")
    except (OSError, TimeoutError, urllib.error.URLError, ValueError, ET.ParseError, http.client.HTTPException) as exc:
        return [{**check, "error": f"Official RSS not read: {type(exc).__name__}"}]

    candidates = {}
    for target, published, is_rdf, entry_title in entries:
        if is_rdf:
            # A feed's date-only value is safe as a calendar date. A timed
            # value must state its zone so host timezone cannot shift the day.
            try:
                stamp = (published or "").strip()
                if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", stamp):
                    day = date.fromisoformat(stamp).isoformat()
                else:
                    instant = datetime.fromisoformat(stamp)
                    day = instant.astimezone(JST).date().isoformat() if instant.tzinfo else None
            except (ValueError, OverflowError):
                day = None
        else:
            day = parse_rss_date(published)
        try:
            link = urllib.parse.urlsplit((target or "").strip())
        except ValueError:
            continue
        allowed_target = (_BOJ_STAT_NOTICE.fullmatch(link.path) and link.scheme in {"http", "https"}
                          if boj_pdf else link.scheme == "https")
        if (allowed_target and link.netloc == origin
                and link.path.startswith(prefix) and link.path.rstrip("/") != prefix.rstrip("/")
                and valid_date(day, issue_date)):
            url = urllib.parse.urlunsplit(("https", origin, link.path, "", ""))
            candidates.setdefault(url, (day, published, entry_title))
    records = []
    failures: dict[str, int] = {}
    for url, (day, published, entry_title) in sorted(candidates.items(), key=lambda entry: entry[1][0], reverse=True)[:4]:
        try:
            # Official pages can place large inline assets before <article>.
            # Use a bounded complete read; do not treat RSS teaser as article body.
            raw, content_type, resolved = request_bytes(
                url, timeout=8, byte_limit=(2_000_000 if preformatted else 800_001 if boj_pdf else 800_000), allow_partial=False)
            parts = urllib.parse.urlsplit(resolved)
            expected_path = urllib.parse.urlsplit(url).path
            same_path = parts.path == expected_path or (
                verify_index_body and not expected_path.endswith("/") and parts.path == expected_path + "/"
            )
            if parts.scheme != "https" or parts.netloc != origin or not same_path:
                raise ValueError("official article redirect changed origin or path")
            if verify_index_body:
                if parts.query or parts.fragment:
                    raise ValueError("official article redirected to a modified URL")
                url = urllib.parse.urlunsplit(("https", origin, parts.path, "", ""))
            if boj_pdf:
                if not entry_title:
                    raise ValueError("missing Bank of Japan RSS title")
                title = f"日本銀行：{compact_text(entry_title, 190)}"
                excerpt = official_boj_pdf_notice(raw, content_type, parts.path, day, entry_title)
            else:
                title, _ = page_text(raw, content_type, full=True)
            if preformatted:
                release = official_preformatted_release(raw, content_type, parts.path)
                if release is None:
                    continue
                actual, excerpt = release
                program = parts.path.rsplit("/", 1)[-1].split("_", 1)[0]
                label = {"cpi": "米国消費者物価指数", "empsit": "米国雇用統計",
                         "realer": "米国実質賃金統計"}[program]
                title = f"{label}をBLSが公表: {compact_text(entry_title or title, 160)}"
                day, published = actual.astimezone(JST).date().isoformat(), actual.isoformat()
                if not valid_date(day, issue_date):
                    continue
            elif not boj_pdf:
                if verify_index_body and (
                    not official_feed_title_matches(entry_title, title)
                ):
                    raise ValueError("official RSS item and document title disagree")
                article = ArticleContainerParser(full=True)
                article.feed(decode_http_text(raw, content_type))
                excerpt = article.text()
                if verify_index_body:
                    excerpt = clean_extracted_body_v2(excerpt)
            tail = ARTICLE_REQUIRED_FACT_TAIL_RE.search(excerpt)
            if tail:
                excerpt = excerpt[:tail.start()]
            record = {**source, "url": url, "publisher_url": feed_url, "title": title,
                      "published_date": day, "publisher_published_at": published,
                      "excerpt": excerpt, "observed": True, "verification_method": "direct_fetch"}
            if verify_index_body:
                record["article_body_policy"] = ARTICLE_BODY_POLICY_V2
                record["body_transport_limit_reached"] = False
            record["excerpt"] = article_source_window(record, full=True)
            if (len(record["excerpt"]) >= 120 and record_evidence_depth(title, record) == "body"
                    and (not verify_index_body or actual_article_body(record))):
                records.append(record)
            elif verify_index_body:
                raise ValueError("official RSS item has no usable primary body")
            elif boj_pdf:
                raise ValueError("insufficient body in Bank of Japan PDF")
        except (OSError, TimeoutError, urllib.error.URLError, ValueError, http.client.HTTPException,
                subprocess.SubprocessError) as exc:
            kind = type(exc).__name__
            failures[kind] = failures.get(kind, 0) + 1
            continue
    failures_label = ", ".join(f"{kind}={count}" for kind, count in sorted(failures.items())) or "none"
    return [{**check, "observed": True, "verification_method": "direct_fetch",
             "evidence": f"Official RSS checked. Window/path matched: {len(candidates)}; "
                         f"article bodies verified: {len(records)}; not attempted past limit: {max(0, len(candidates) - 4)}; fetch/parse errors: {failures_label}."}, *records]


def parse_completed_score_cards(
    raw: bytes, source: dict[str, Any], issue_date: str
) -> list[dict[str, Any]]:
    """Adapt a dated official score-card feed to ordinary editorial Evidence."""
    records = []
    markup = raw.decode("utf-8", errors="replace")
    for anchor in re.finditer(r'<a\b[^>]*\bhref="([^"]+)"[^>]*>(.*?)</a>', markup, re.S | re.I):
        href, body = anchor.groups()
        link = urllib.parse.urljoin(str(source["url"]), html.unescape(href))
        parsed = urllib.parse.urlsplit(link)
        if parsed.scheme != "https" or parsed.hostname != source["result_detail_host"]:
            continue
        played = re.search(r"<strong>\s*(20\d{2}\.\d{2}\.\d{2})\s*</strong>", body)
        score = re.search(r'<span class="c-(win|lose)">\s*(\d{1,3})\s*</span>\s*[-–]\s*(\d{1,3})', body)
        opponent = re.search(r'class="p-stats__club"[^>]*>\s*<img[^>]*\balt="([^"]+)"', body)
        venue = re.search(r">\s*(HOME|AWAY)\s*</span>", body)
        if not (played and score and opponent and venue):
            continue
        day = played.group(1).replace(".", "-")
        if not valid_date(day, issue_date):
            continue
        state, team_score, opponent_score = score.groups()
        if ((int(team_score) > int(opponent_score)) != (state == "win")
                or team_score == opponent_score):
            continue
        team = str(source["result_team"])
        rival = html.unescape(opponent.group(1)).strip()
        result = "勝利" if state == "win" else "敗戦"
        location = "ホーム" if venue.group(1) == "HOME" else "アウェー"
        day_text = date.fromisoformat(day).strftime("%Y年%m月%d日")
        title = f"{team}対{rival}の試合結果"
        fact = f"{team}は{day_text}、{location}で{rival}と対戦し、{team_score}対{opponent_score}で{result}した。"
        records.append({
            **source, "url": link, "publisher_url": source["url"],
            "published_date": day, "title": title, "excerpt": fact,
            "evidence": fact, "observed": True, "verification_method": "direct_fetch",
        })
    return records


def fetch_completed_results(source: dict[str, Any], issue_date: str, *, snapshots=None) -> list[dict[str, Any]]:
    try:
        acquire = snapshots.request if snapshots is not None else request_bytes
        raw, _, _ = acquire(str(source["url"]), timeout=12)
    except (OSError, TimeoutError, urllib.error.URLError, ValueError):
        return []
    return parse_completed_score_cards(raw, source, issue_date)


def fetch_source(source: dict[str, Any], *, snapshots=None) -> dict[str, Any]:
    url = str(source["url"])
    if source.get("channel") in {"sns_x", "youtube", "instagram", "facebook"}:
        try:
            return source_search_fallback(source)
        except (OSError, TimeoutError, urllib.error.URLError, ValueError):
            pass
    attempts = [url]
    if not url.startswith("https://r.jina.ai/"):
        attempts.append(jina_url(url))
    errors: list[str] = []
    for attempt in attempts:
        try:
            acquire = snapshots.request if snapshots is not None and attempt == url else request_bytes
            raw, content_type, resolved_url = acquire(attempt)
            title, excerpt = page_text(raw, content_type, full=bool(source.get("article_path_prefix")))
            if len(excerpt) < 80:
                errors.append(f"{attempt}: usable text was too short")
                continue
            via = "direct" if attempt == url else "Jina Reader mirror"
            return {
                **source,
                "url": url,
                "observed": True,
                "resolved_url": resolved_url,
                "title": title or str(source["label"]),
                "excerpt": excerpt,
                "verification_method": "direct_fetch" if attempt == url else "reader_fetch",
                "evidence": (
                    f"{source['label']}を{via}で取得し、"
                    f"ページ「{title or source['label']}」の本文を確認した。"
                    f"抽出内容: {excerpt[:320]}"
                ),
            }
        except (OSError, TimeoutError, urllib.error.URLError, ValueError) as exc:
            errors.append(f"{attempt}: {type(exc).__name__}: {exc}")
    try:
        return source_search_fallback(source)
    except (
        OSError,
        TimeoutError,
        urllib.error.URLError,
        ValueError,
    ) as exc:
        errors.append(
            f"source-limited search: {type(exc).__name__}: {exc}"
        )
    return {
        **source,
        "url": url,
        "observed": False,
        "verification_method": "unavailable",
        "error": compact_text(" / ".join(errors), 700),
    }


def parse_rss_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(JST).date().isoformat()


def discovery_identity_queries(
    category: dict[str, Any],
    extra_terms: list[str] | None = None,
    *,
    replace_with_extra: bool = False,
) -> list[str]:
    label = str(category["label"])
    terms = (
        list(extra_terms or [])
        if replace_with_extra and extra_terms
        else [*(category_identity_terms(label) or (label,)), *(extra_terms or [])]
    )
    useful = list(dict.fromkeys(str(term) for term in terms if str(term).strip()))
    return [
        " OR ".join(f'"{term}"' if " " in term else term for term in group)
        for index in range(0, len(useful), 10)
        for group in [useful[index : index + 10]]
        if group
    ]


def configured_discovery_locales() -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    config = load_object(COVERAGE_CONFIG).get("discovery_locales", {})
    if not isinstance(config, dict):
        return ([{"id": "ja-JP", "hl": "ja", "gl": "JP", "ceid": "JP:ja"}], {})
    defaults = [value for value in config.get("default", []) if isinstance(value, dict)]
    category_horizon = config.get("category_horizon", {})
    return defaults, category_horizon if isinstance(category_horizon, dict) else {}


def discovery_queries(category: dict[str, Any], issue_date: str) -> list[dict[str, Any]]:
    """Build bounded searches that prove each watch topic was actually queried."""
    active_business_scope = category.get("label") == "SoftBank" and issue_date >= business_scope.ACTIVATION_DATE
    identities = business_scope.query_identities() if active_business_scope else discovery_identity_queries(category)
    default_locales, local_horizon = configured_discovery_locales()
    queries: list[dict[str, Any]] = []
    configured_topic_terms: set[str] = set()
    for topic in category.get("watch_topics", []):
        if not isinstance(topic, dict) or not topic.get("id"):
            continue
        topic_id = str(topic["id"])
        terms = list(
            dict.fromkeys(
                str(term).strip()
                for term in [*topic.get("terms", []), *topic.get("event_classes", [])]
                if str(term).strip()
            )
        )
        configured_topic_terms.update(term.lower() for term in terms)
        if active_business_scope and topic_id == "market_price_nav":
            # The identity alone must not satisfy the market predicate.
            terms = [term for term in terms if term.lower() not in {"9984", "softbank group", "sbg"}]
        for index in range(0, len(terms), 20):
            group = terms[index : index + 20]
            topic_identities = business_scope.query_identities(topic_id) if active_business_scope else identities
            for identity_index, identity in enumerate(topic_identities, start=1):
                for locale in default_locales:
                    locale_id = str(locale.get("id") or "default")
                    queries.append(
                        {
                            "query_id": (
                                f"topic:{topic_id}:{index // 20 + 1}:"
                                f"identity-{identity_index}:{locale_id}"
                            ),
                            "purpose": "watch_topic",
                            "watch_topic_ids": [topic_id],
                            "query": f"({identity}) ({' OR '.join(group)}) when:3d",
                            "provider": "google_news_rss",
                            "channel": "web",
                            "locale": locale,
                        }
                    )

    if category.get("label") == "F1":
        for locale in default_locales:
            for topic_id, query in (
                ("honda_aston_pu", '(F1 OR "Formula 1") (Honda OR HRC OR "Aston Martin") ("power unit" OR PU OR ADUO OR ERS OR development OR パワーユニット OR 回生 OR 開発)'),
                ("fia_regulation_development", '(F1 OR "Formula 1") FIA (regulations OR ADUO OR "technical directive" OR "cost cap" OR 規則 OR 技術指令)'),
            ):
                queries.append({
                    "query_id": f"topic:{topic_id}:f1-focused:{locale.get('id', 'default')}",
                    "purpose": "watch_topic",
                    "watch_topic_ids": [topic_id],
                    "query": f"{query} when:3d",
                    "provider": "google_news_rss",
                    "channel": "web",
                    "locale": locale,
                })

    if any(t.get("id") == AI_CONTROL_TOPIC for t in category.get("watch_topics", []) if isinstance(t, dict)):
        for locale in default_locales:
            for name, query in (
                ("compute", '(GPU OR "AI chips" OR "advanced computing") ("remote access" OR "export controls" OR BIS OR 中国 OR 輸出規制)'),
                ("equipment", '(ASML OR EUV OR DUV OR "MATCH Act" OR 半導体製造装置) (China OR Chinese OR 中国 OR servicing OR 保守 OR "export controls")'),
            ):
                queries.append({
                    "query_id": f"topic:{AI_CONTROL_TOPIC}:targeted-{name}:{locale.get('id', 'default')}",
                    "purpose": "watch_topic",
                    "watch_topic_ids": [AI_CONTROL_TOPIC],
                    "query": f"{query} when:3d",
                    "provider": "google_news_rss",
                    "channel": "web",
                    "locale": locale,
                })

        for host, query in (
            ("bis.gov", '("remote access" OR "advanced computing" OR "export controls")'),
            ("foreign.senate.gov", '("MATCH Act" OR "semiconductor manufacturing equipment")'),
            ("rijksoverheid.nl", '("MATCH Act" OR ASML)'),
        ):
            queries.append({
                "query_id": f"topic:{AI_CONTROL_TOPIC}:primary:{host}",
                "purpose": "watch_topic",
                "watch_topic_ids": [AI_CONTROL_TOPIC],
                "query": f"site:{host} {query} when:3d",
                "provider": "bing_rss",
                "fallback_provider": "google_news_rss",
                "channel": "web",
                "allowed_hosts": [host],
                "target_source_class": "official",
            })

    # Bounded discovery of leading indicators, without treating an undated
    # careers listing or an old permit as a newly occurred event.
    vision_queries = {
        "OpenAI": (
            ("strategic_talent_japan_gtm", '(OpenAI OR ChatGPT) ("job posting" OR hiring OR 招聘 OR 採用 OR "research engineer") (robotics OR inference OR research OR advertising OR enterprise OR 日本)'),
            ("enterprise_infrastructure", '(OpenAI OR Stargate) (permit OR interconnection OR commissioning OR capacity OR "power supply" OR 許認可 OR 受電 OR 稼働)'),
        ),
        "SoftBank": (
            ("ai_infrastructure", '(SoftBank OR "SB Energy" OR Stargate OR Arm OR Graphcore OR Ampere) (permit OR interconnection OR commissioning OR hiring OR 受電 OR 採用 OR 量産)'),
            ("ai_infrastructure", '("SB Energy" OR SBエナジー OR "SB エナジー") (OpenAI OR Stargate) (chips OR ASIC OR lease OR financing OR deployment OR 半導体 OR 協議 OR 資金調達)'),
        ),
        "Honda": (
            ("regional_production", '(Honda OR ホンダ OR 本田) (factory OR production OR hiring OR 工場 OR 生産 OR 採用) (investment OR capacity OR expansion OR 投資 OR 能力 OR 拡張)'),
        ),
        "F1": (
            ("honda_aston_pu", '(Honda OR "Aston Martin" OR HRC) (F1 OR "Formula 1") (hiring OR dynamometer OR reliability OR development OR 採用 OR 信頼性 OR 開発)'),
        ),
        "SpaceX": (
            ("starship_status", '(SpaceX OR Starship) (permit OR FAA OR testing OR commissioning OR hiring OR 許可 OR 試験 OR 採用)'),
            ("ai_mna_compute", '(SpaceX OR xAI OR Cursor OR Grok) (compute OR power OR training OR hiring OR infrastructure OR 計算資源 OR 採用)'),
        ),
    }
    configured_ids = {str(t.get("id")) for t in category.get("watch_topics", []) if isinstance(t, dict)}
    for topic_id, query in vision_queries.get(category.get("label"), ()):
        if topic_id not in configured_ids:
            continue
        if active_business_scope:
            query = query.replace("(SoftBank OR ", "(\"SoftBank Group\" OR ソフトバンクグループ OR ")
        for locale in default_locales:
            queries.append({
                "query_id": f"topic:{topic_id}:vision-leading:{locale.get('id', 'default')}:{len(queries)}",
                "purpose": "watch_topic",
                "watch_topic_ids": [topic_id],
                "query": f"{query} when:3d",
                "provider": "google_news_rss",
                "channel": "web",
                "locale": locale,
            })

    axis_only_terms = list(
        dict.fromkeys(
            str(term).strip()
            for axis in category.get("axes", [])
            if isinstance(axis, dict)
            for term in axis.get("terms", [])
            if str(term).strip().lower() not in configured_topic_terms
        )
    )
    horizon_terms = list(dict.fromkeys([*axis_only_terms, *DISCOVERY_CHANGE_TERMS]))
    for index in range(0, len(horizon_terms), 20):
        group = horizon_terms[index : index + 20]
        for identity_index, identity in enumerate(identities, start=1):
            for locale in default_locales:
                locale_id = str(locale.get("id") or "default")
                queries.append(
                    {
                        "query_id": (
                            f"horizon:material-change:{index // 20 + 1}:"
                            f"identity-{identity_index}:{locale_id}"
                        ),
                        "purpose": "horizon",
                        "watch_topic_ids": [],
                        "query": f"({identity}) ({' OR '.join(group)}) when:3d",
                        "provider": "google_news_rss",
                        "channel": "web",
                        "locale": locale,
                    }
                )

    category_locales = [
        value
        for value in local_horizon.get(str(category.get("label")), [])
        if isinstance(value, dict)
    ]
    configured_locales = {
        str(value.get("id")) for value in category_locales if value.get("id")
    }
    required_locales = {
        str(value)
        for value in category.get("required_local_horizon_locales", [])
        if str(value).strip()
    }
    missing_locales = required_locales - configured_locales
    if missing_locales:
        raise ValueError(
            f"{category.get('label')} has unconfigured required local horizons: "
            + ", ".join(sorted(missing_locales))
        )
    for locale in category_locales:
        locale_id = str(locale.get("id") or "local")
        local_identities = discovery_identity_queries(
            category,
            [str(value) for value in locale.get("identity_terms", [])],
            replace_with_extra=True,
        )
        changes = [str(value) for value in locale.get("change_terms", []) if str(value).strip()]
        if changes:
            for identity_index, identity in enumerate(local_identities, start=1):
                queries.append(
                    {
                        "query_id": (
                            f"horizon:local-language:{locale_id}:"
                            f"identity-{identity_index}"
                        ),
                        "purpose": "horizon",
                        "watch_topic_ids": [],
                        "query": f"({identity}) ({' OR '.join(changes)}) when:3d",
                        "provider": "google_news_rss",
                        "channel": "web",
                        "locale": locale,
                    }
                )

    for channel, domains in INDEXED_CHANNEL_DOMAINS.items():
        sites = " OR ".join(f"site:{domain}" for domain in domains)
        for change_index in range(0, len(DISCOVERY_CHANGE_TERMS), 16):
            indexed_terms = " OR ".join(
                DISCOVERY_CHANGE_TERMS[change_index : change_index + 16]
            )
            for identity_index, identity in enumerate(identities, start=1):
                queries.append(
                    {
                        "query_id": (
                            f"horizon:indexed:{channel}:"
                            f"change-{change_index // 16 + 1}:identity-{identity_index}"
                        ),
                        "purpose": "horizon",
                        "watch_topic_ids": [],
                        "query": f"({sites}) ({identity}) ({indexed_terms})",
                        "provider": "bing_rss",
                        "channel": channel,
                    }
                )
    return queries


def shallow_topic_leads(records, issue_date):
    """A fetched body can still be a teaser. Seek depth without changing evidence status."""
    if issue_date < "2026-12-30":
        return {}
    rich, thin = set(), {}
    for record in records:
        title = record_public_title(record)
        key = record_cluster_key(record) or record.get("url")
        if not key or not title:
            continue
        facts = editor_source_fact_inventory("e001", record, issue_date)
        if len(facts) >= 2 or sum(len(f["text"]) for f in facts) >= 160:
            rich.add(key)
        elif facts:
            for topic in record.get("watch_topic_ids", []):
                thin.setdefault(str(topic), []).append((key, title))
    return {topic: next(title for key, title in candidates if key not in rich)
            for topic, candidates in thin.items() if any(key not in rich for key, _ in candidates)}


def depth_recovery_queries(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
    *, unresolved_topics=(),
) -> list[dict[str, Any]]:
    """Build a second search pass for evidence-thin or partially unresolved topics."""
    topics = [
        topic
        for topic in category.get("watch_topics", [])
        if isinstance(topic, dict) and topic.get("id")
    ]
    if not topics:
        return []
    eligible = [
        record
        for record in records
        if publication_evidence_record(category, issue_date, record)
    ]
    body_records = [
        record
        for record in eligible
        if record_evidence_depth(record_public_title(record), record) == "body"
        and record_has_trusted_editor_source(record)
    ]
    body_topics = {
        str(topic_id)
        for record in body_records
        for topic_id in record.get("watch_topic_ids", [])
        if str(topic_id)
    }
    body_events = {
        record_cluster_key(record) or str(record.get("url", ""))
        for record in body_records
    }
    headline_topics = {
        str(topic_id)
        for record in eligible
        if record_evidence_depth(record_public_title(record), record) == "headline"
        for topic_id in record.get("watch_topic_ids", [])
        if str(topic_id)
    }
    thin_leads = shallow_topic_leads(body_records, issue_date)
    weak_topics = [topic for topic in topics if str(topic["id"]) not in body_topics
                   or str(topic["id"]) in unresolved_topics or str(topic["id"]) in thin_leads]
    if not weak_topics:
        return []
    weak_threshold = max(1, (len(topics) + 1) // 2)
    if (
        len(body_events) >= 2
        and len(weak_topics) < weak_threshold
        and not headline_topics
        and not thin_leads
        and not unresolved_topics
        and not any(t.get("id") == AI_CONTROL_TOPIC for t in weak_topics)
    ):
        return []

    configured_max_queries = os.getenv("NIGHT_SIGNAL_DEPTH_RECOVERY_MAX_QUERIES")
    try:
        max_queries = (
            max(0, int(configured_max_queries))
            if configured_max_queries is not None
            else len(weak_topics) * 2
        )
    except ValueError:
        max_queries = len(weak_topics) * 2
    if max_queries == 0:
        return []
    identities = discovery_identity_queries(category)
    if not identities:
        return []
    prioritized = sorted(
        weak_topics,
        key=lambda topic: (
            str(topic["id"]) not in unresolved_topics,
            str(topic["id"]) != AI_CONTROL_TOPIC,
            str(topic["id"]) not in headline_topics,
            str(topic["id"]),
        ),
    )
    candidates: list[list[dict[str, Any]]] = []
    for topic_index, topic in enumerate(prioritized):
        topic_id = str(topic["id"])
        official_hosts = list(
            dict.fromkeys(
                normalized_source_host(source.get("url"))
                for source in configured_official_depth_sources()
                .get(str(category.get("label", "")), {})
                .get(topic_id, [])
                if normalized_source_host(source.get("url"))
            )
        )
        publishers = discovery_publishers_for_topic(
            str(category.get("label", "")), topic_id
        )
        specialist_hosts = list(
            dict.fromkeys(
                normalized_source_host(publisher.get("url"))
                for publisher in publishers
                if publisher.get("source_class") == "specialist_media"
                and normalized_source_host(publisher.get("url"))
            )
        )
        major_hosts = list(
            dict.fromkeys(
                normalized_source_host(publisher.get("url"))
                for publisher in publishers
                if publisher.get("source_class") == "major_media"
                and normalized_source_host(publisher.get("url"))
            )
        )
        terms = list(
            dict.fromkeys(
                str(term).strip()
                for term in [*topic.get("terms", []), *topic.get("event_classes", [])]
                if str(term).strip()
            )
        )
        topic_specs: list[dict[str, Any]] = []
        scope_identities = (business_scope.query_identities(topic_id)
                            if category.get("label") == "SoftBank" and issue_date >= business_scope.ACTIVATION_DATE
                            else identities)
        # Official/financial source checks must use the parent ticker/entity first.
        identity = scope_identities[0] if scope_identities is not identities else identities[topic_index % len(identities)]

        def targeted_spec(kind: str, host: str) -> dict[str, Any]:
            return {
                "query_id": f"depth:{kind}:{topic_id}:bing",
                "purpose": "watch_topic",
                "watch_topic_ids": [topic_id],
                "query": (
                    f"site:{host} ({identity}) "
                    f"({' OR '.join(terms[:6])}) when:3d"
                ),
                "provider": "bing_rss",
                "fallback_provider": "google_news_rss",
                "channel": "web",
                "allowed_hosts": [host],
                "target_source_class": kind,
            }

        if terms and official_hosts:
            topic_specs.append(
                targeted_spec(
                    "official",
                    official_hosts[0],
                )
            )
        if terms and specialist_hosts:
            topic_specs.append(
                targeted_spec(
                    "specialist_media",
                    specialist_hosts[0],
                )
            )
        if terms and len(topic_specs) < 2 and major_hosts:
            topic_specs.append(
                targeted_spec(
                    "major_media",
                    major_hosts[0],
                )
            )
        if terms and len(topic_specs) < 2:
            topic_specs.append(
                {
                    "query_id": f"depth:open-web:{topic_id}:bing",
                    "purpose": "watch_topic",
                    "watch_topic_ids": [topic_id],
                    "query": f"({identity}) ({' OR '.join(terms[:6])}) when:3d",
                    "provider": "bing_rss",
                    "channel": "web",
                }
            )
        if topic_id in thin_leads and topic_specs and topic_id not in unresolved_topics:
            # Retain the first official probe. Focus only the second slot on the
            # specific event, instead of a second generic topic search.
            probe = event_probe_query(thin_leads[topic_id])
            if probe and len(topic_specs) >= 2:
                slot = topic_specs[1]
                domain = slot.get("allowed_hosts", [])
                prefix = "site:" + domain[0] + " " if domain else ""
                slot["query"] = prefix + "(" + probe + ") when:3d"
        candidates.append(topic_specs)
    # Round-robin gives every weak watch topic one diverse query before a
    # second query is spent on any one topic.
    selected: list[dict[str, Any]] = []
    for round_index in range(2):
        for topic_specs in candidates:
            if round_index < len(topic_specs):
                selected.append(topic_specs[round_index])
            if len(selected) >= max_queries:
                return selected
    return selected


def news_queries(category: dict[str, Any], issue_date: str) -> list[str]:
    return [str(spec["query"]) for spec in discovery_queries(category, issue_date)]


def canonical_article_match_text(value: str) -> str:
    text = str(value).lower()
    replacements = (
        (r"総理大臣|総理|prime minister", " 首相 "),
        (r"パートナーシップ|協業|連携|mou|覚書|共同(?:展開|開発)?", " 提携 "),
        (r"announc\w*|launch\w*|発表|公表|公開|提供開始", " 発表 "),
        (r"acqui\w*|買収|取得", " 買収 "),
        (r"agreement|contract|契約|合意|締結", " 契約 "),
    )
    for pattern, replacement in replacements:
        text = re.sub(pattern, replacement, text, flags=re.I)
    return compact_text(text, 1200)


EVENT_QUERY_STOPWORDS = {
    "発表",
    "公表",
    "強化",
    "推進",
    "開始",
    "更新",
    "協力",
    "提携",
    "契約",
    "分野",
    "方針",
    "最新",
    "ニュース",
    "announced",
    "announces",
    "launch",
    "launched",
    "release",
    "released",
    "update",
    "updated",
}


def event_probe_terms(title: str) -> list[str]:
    """Extract a small, deterministic event query without domain-specific rules."""
    canonical = canonical_article_match_text(record_public_title({"title": title}))
    chunks = re.split(
        r"[、。,:：;；/／|｜・（）()【】\[\]\s]+|"
        r"(?<=[0-9A-Za-z一-龥ぁ-んァ-ンー])(?:から|より|の|と|が|を|へ|に|で)"
        r"(?=[0-9A-Za-z一-龥ぁ-んァ-ンー])",
        canonical,
    )
    chunks.extend(re.findall(r"[A-Za-z][A-Za-z0-9.+-]{2,}|\d+(?:\.\d+)?", canonical))
    ranked: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    for position, raw in enumerate(chunks):
        term = raw.strip(" -–—'\"")
        term = re.sub(r"^(?:から|より|の|と|が|を|へ|に|で)+", "", term)
        key = term.casefold()
        if len(term) < 2 or key in EVENT_QUERY_STOPWORDS or key in seen:
            continue
        if not re.search(r"[0-9A-Za-z一-龥ァ-ヶー]", term):
            continue
        seen.add(key)
        score = min(len(term), 12)
        if re.search(r"(?:首相|大統領|政府|省|庁|社|銀行|大学|機構|委員会)$", term):
            score += 10
        if re.search(r"[A-Z0-9]", term):
            score += 5
        ranked.append((score, -position, term))
    return [term for _, _, term in sorted(ranked, reverse=True)[:5]]


def event_probe_query(title: str) -> str:
    terms = event_probe_terms(title)
    return " ".join(terms) if terms else compact_text(title, 180)


def article_candidate_score(original_title: str, candidate_text: str) -> int:
    original = canonical_article_match_text(original_title)
    candidate = canonical_article_match_text(candidate_text)
    matched_terms = sum(
        1 for term in event_probe_terms(original_title) if term.casefold() in candidate
    )
    return (
        round(100 * state_contract.title_repetition_score(original, candidate))
        + 12 * state_contract.text_overlap(original, candidate)
        + 18 * matched_terms
        + 25 * bool(PUBLICATION_EVENT_RE.search(candidate_text))
        + 15 * bool(MATERIAL_SIGNAL_RE.search(candidate_text))
    )


def article_result_matches(original_title: str, result_title: str) -> bool:
    canonical_original = canonical_article_match_text(original_title)
    canonical_result = canonical_article_match_text(result_title)
    return (
        state_contract.title_repetition_score(original_title, result_title) >= 0.45
        or state_contract.text_overlap(original_title, result_title) >= 2
        or state_contract.title_repetition_score(
            canonical_original,
            canonical_result,
        ) >= 0.45
        or state_contract.text_overlap(canonical_original, canonical_result) >= 2
    )


def candidate_matches_publisher(record: dict[str, Any], candidate_url: str) -> bool:
    expected = urllib.parse.urlparse(str(record.get("publisher_url", ""))).netloc.lower()
    candidate = urllib.parse.urlparse(candidate_url).netloc.lower()
    expected = expected.removeprefix("www.")
    candidate = candidate.removeprefix("www.")
    if not expected:
        return True
    return candidate == expected or candidate.endswith(f".{expected}")


def reader_resolved_discovery_url(candidate_url: str, resolved_url: str) -> bool:
    candidate_host = urllib.parse.urlparse(candidate_url).netloc.lower()
    resolved_host = urllib.parse.urlparse(resolved_url).netloc.lower()
    return (
        candidate_host == "news.google.com"
        or candidate_host.endswith(".news.google.com")
    ) and resolved_host == "r.jina.ai"


def normalized_ocr_digits(value: str) -> str:
    text = re.sub(r"(?<!\d)(20\d)\s+(\d)(?=\s*年)", r"\1\2", str(value))
    return re.sub(r"(?<=\d)\s+(?=\d\s*(?:月|日))", "", text)


def document_period_months(value: str) -> set[int]:
    normalized = normalized_ocr_digits(value)
    return {
        int(month)
        for month in re.findall(
            r"(?<!\d)(\d{1,2})\s*月\s*(?:調査|期|分|実績|結果)",
            normalized,
        )
        if 1 <= int(month) <= 12
    }


def embedded_document_date(value: str) -> date | None:
    normalized = normalized_ocr_digits(value)
    published = re.search(
        r"Published Time:\s*([^\n]{8,80}?GMT)",
        normalized,
        flags=re.I,
    )
    if published:
        try:
            return email.utils.parsedate_to_datetime(published.group(1)).date()
        except (TypeError, ValueError):
            pass
    document_header = normalized[:1600]
    japanese = (
        re.search(
            r"(?<!\d)(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日",
            document_header,
        )
        if re.search(
            r"経済レポート|発行日|作成日|お問い合わせ|Number of Pages|Markdown Content",
            document_header,
            flags=re.I,
        )
        else None
    )
    if japanese:
        try:
            return date(*(int(part) for part in japanese.groups()))
        except ValueError:
            pass
    return None


# Activated for new editions only; sealed historical reviews retain their IDs.
TEMPORAL_SOURCE_V1_FROM = "2027-01-01"
_HEADER_STAMP = re.compile(
    r"(?<!\d)(?:(20\d{2})[./年-])?(\d{1,2})[./月-](\d{1,2})日?"
    r"\s*[(（]([月火水木金土日])[)）]\s*(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)"
)
_REL_YEAR_MONTH = re.compile(r"(来年|翌年|今年|本年|昨年|前年)\s*(\d{1,2})月(?:\s*(\d{1,2})日)?")
_ABS_YEAR_MONTH = re.compile(r"(?<!\d)(20\d{2})\s*年\s*(\d{1,2})月(?:\s*(\d{1,2})日)?")


def headline_dateline(title: str, body: str, reference: date) -> date | None:
    """Find a publication stamp attached to the article's own headline.

    A date in the article body, navigation, or the related-news list cannot
    refresh a syndicated article. For yearless stamps use the latest plausible
    past calendar date and cross-check the explicitly displayed weekday.
    """
    title = compact_text(unicodedata.normalize("NFKC", title), 220)
    text = compact_text(unicodedata.normalize("NFKC", body), 2400)
    if len(title) < 15:
        return None
    candidates = set()
    # The discovery headline can be truncated; allow only a short continuation
    # of that headline, not a sentence of article content.
    for hit in re.finditer(re.escape(title.rstrip("…")), text[:1800], re.I):
        following = text[hit.end():hit.end() + 80]
        m = _HEADER_STAMP.search(following)
        if not m or m.start() > 36 or re.search(r"[。！？!?；;]|関連記事|関連ニュース|新着記事|最新ニュース|Related", following[:m.start()], re.I):
            continue
        year, month, day, weekday = m.groups()
        try:
            value = date(int(year) if year else reference.year, int(month), int(day))
            if not year and value > reference:
                value = value.replace(year=reference.year - 1)
        except ValueError:
            continue
        if value <= reference and "月火水木金土日"[value.weekday()] == weekday:
            candidates.add(value)
    return next(iter(candidates)) if len(candidates) == 1 else None


def source_publication_day(record: dict[str, Any], reference: date) -> date | None:
    """Prefer the document's own dated headline to search-feed timestamps."""
    stamp = headline_dateline(str(record.get("title") or ""), str(record.get("excerpt") or ""), reference)
    if stamp:
        return stamp
    try:
        return date.fromisoformat(str(record.get("published_date") or ""))
    except ValueError:
        return None


def relative_calendar_conflict(copy: str, cited: list[tuple[str, date | None]], reader_day: date | None = None) -> bool:
    """Check relative-year/month translations by exact calendar value.

    Unlike generic approximate numeric comparison, 2026 and 2027 are never
    interchangeable. Only compare a month/day actually present in the cited
    source; explicit competing dates remain ambiguous rather than guessed.
    """
    relative = set()
    explicit = set()
    offsets = {"来年": 1, "今年": 0, "本年": 0, "昨年": -1}
    for text, anchor in cited:
        for year, month, day in _ABS_YEAR_MONTH.findall(text):
            explicit.add((int(year), int(month), int(day) if day else None))
        if anchor:
            # 翌年/前年 may refer to a prior event rather than publication.
            # Do not infer their meaning from publication time.
            for word, month, day in _REL_YEAR_MONTH.findall(text):
                if word in offsets:
                    relative.add((anchor.year + offsets[word], int(month), int(day) if day else None))
    claims = {(int(year), int(month), int(day) if day else None)
              for year, month, day in _ABS_YEAR_MONTH.findall(copy)}
    if reader_day:
        claims.update((reader_day.year + offsets[word], int(month), int(day) if day else None)
                      for word, month, day in _REL_YEAR_MONTH.findall(copy) if word in offsets)
    for claimed in claims:
        def matches_period(value):
            return value[1] == claimed[1] and (claimed[2] is None or value[2] is None or claimed[2] == value[2])
        relevant = {v for v in relative | explicit if matches_period(v)}
        if relevant and not any(v[0] == claimed[0] for v in relevant):
            return True
    return False


def url_document_month(value: str) -> tuple[int, int] | None:
    match = re.search(r"/(20\d{2})/(0?[1-9]|1[0-2])(?:/|$)", str(value))
    return (int(match.group(1)), int(match.group(2))) if match else None


def url_document_date(value: str) -> date | None:
    match = re.search(
        r"/(20\d{2})/(0?[1-9]|1[0-2])/(0?[1-9]|[12]\d|3[01])(?:/|$)",
        str(value),
    )
    if not match:
        return None
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        return None


def sb_energy_release_dateline(url: str, body: str) -> date | None:
    """An SB Energy release can retain its original dateline after CMS republication."""
    if normalized_source_host(url) != "sbenergy.com":
        return None
    matches = re.findall(
        r"\b((?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
        r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?))\.?\s+(\d{1,2}),\s+(20\d{2})"
        r"\s+[–—-]\s+(?:Today\s+)?SB Energy\b",
        body[:1800], re.I,
    )
    if len(matches) != 1:
        return None
    month, day, year = matches[0]
    try:
        return datetime.strptime(f"{month[:3]} {day} {year}", "%b %d %Y").date()
    except ValueError:
        return None


def document_matches_discovery(
    record: dict[str, Any],
    candidate_url: str,
    page_title: str,
    body: str,
) -> bool:
    try:
        discovery_date = date.fromisoformat(str(record.get("published_date", "")))
    except ValueError:
        return False
    candidate_text = f"{page_title} {body}"
    document_date = sb_energy_release_dateline(candidate_url, body) or embedded_document_date(candidate_text)
    url_date = url_document_date(candidate_url)
    if document_date and abs((discovery_date - document_date).days) > 7:
        return False
    if url_date and abs((discovery_date - url_date).days) > 7:
        return False
    document_month = url_document_month(candidate_url)
    if document_month:
        distance = abs(
            (discovery_date.year * 12 + discovery_date.month)
            - (document_month[0] * 12 + document_month[1])
        )
        if distance > 1:
            return False
    discovery_months = document_period_months(record_public_title(record))
    page_months = document_period_months(page_title)
    return not (
        discovery_months
        and page_months
        and discovery_months.isdisjoint(page_months)
    )


def explicit_title_event_dates(value: str, reference: date) -> set[date]:
    """Extract explicit event dates from a headline without treating data periods as dates."""
    text = normalized_ocr_digits(value)
    found: set[date] = set()
    covered: list[tuple[int, int]] = []
    full_patterns = (
        r"(?<!\d)(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日",
        r"(?<!\d)(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)",
    )
    for pattern in full_patterns:
        for match in re.finditer(pattern, text):
            try:
                found.add(date(*(int(part) for part in match.groups())))
                covered.append(match.span())
            except ValueError:
                continue

    def overlaps_full_date(span: tuple[int, int]) -> bool:
        return any(start <= span[0] and span[1] <= end for start, end in covered)

    month_days: set[tuple[int, int]] = set()
    short_patterns = (
        r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日",
        r"(?<!\d)(\d{1,2})/(\d{1,2})\s*(?:付|公開|発表|時点|号|開催|配信|発売|開始)",
    )
    for pattern in short_patterns:
        for match in re.finditer(pattern, text):
            if overlaps_full_date(match.span()):
                continue
            month_days.add((int(match.group(1)), int(match.group(2))))

    english_months = {
        name.casefold(): number
        for number, names in enumerate(
            (
                (),
                ("January", "Jan"),
                ("February", "Feb"),
                ("March", "Mar"),
                ("April", "Apr"),
                ("May",),
                ("June", "Jun"),
                ("July", "Jul"),
                ("August", "Aug"),
                ("September", "Sep", "Sept"),
                ("October", "Oct"),
                ("November", "Nov"),
                ("December", "Dec"),
            )
        )
        for name in names
    }
    english_pattern = re.compile(
        r"\b(" + "|".join(re.escape(name) for name in english_months) + r")\.?\s+"
        r"(\d{1,2})(?:st|nd|rd|th)?\b",
        re.I,
    )
    for match in english_pattern.finditer(text):
        month_days.add((english_months[match.group(1).casefold()], int(match.group(2))))

    for month, day in month_days:
        candidates: list[date] = []
        for year in (reference.year - 1, reference.year, reference.year + 1):
            try:
                candidates.append(date(year, month, day))
            except ValueError:
                pass
        if candidates:
            found.add(min(candidates, key=lambda candidate: abs(candidate - reference)))
    return found


def record_explicit_event_dates(
    record: dict[str, Any],
    issue_day: date,
) -> set[date]:
    """Extract dates that the article itself ties to the reported event."""
    lead = reader_facing_text(
        str(record.get("excerpt") or record.get("evidence") or ""),
        620,
    )
    return explicit_title_event_dates(
        f"{record_public_title(record)} {lead}",
        issue_day,
    )


DATED_ACTION_RE = re.compile(
    r"発表|公開|発売|提供開始|要請|求めた|決定|締結|承認|施行|稼働開始|着工|修正|訂正|"
    r"\b(?:announc\w*|releas\w*|launch\w*|ask\w*|request\w*|unveil\w*|"
    r"approv\w*|sign\w*|enact\w*|correct\w*|commenc\w*)\b", re.I
)


def dated_prior_action(fact: str, issue_date: str) -> bool:
    """Only clear dated prior actions, not old reporting periods or future milestones."""
    if not DATED_ACTION_RE.search(fact):
        return False
    issue_day = date.fromisoformat(issue_date)
    dates = explicit_title_event_dates(fact, issue_day)
    if not dates or not all((issue_day - day).days > 7 for day in dates):
        return False
    # A recent result can refer to an earlier launch, contract or approval.
    if re.search(r"以来|以降|を受け|に続|を経て|現在|新たに|初めて|"
                 r"\b(?:since|following|after|now|newly)\b", fact, re.I):
        return False
    return True


def retrospective_sources_only(records: list[dict]) -> bool:
    """A new explainer's publication date does not date the events it cites."""
    retrospective = re.compile(
        r"の軌跡を整理|(?:投資|買収|資金調達)全史|"
        r"構造を整理[。．]\s*.{0,180}を例に[、,]|"
        r"\b(?:retrospective|a look back|a history of)\b", re.I
    )
    return bool(records) and all(
        retrospective.search(record_public_title(record) + " " + str(record.get("excerpt", "")))
        for record in records
    )


def aggregate_report_example_as_new_event(title: str, records: list[dict]) -> bool:
    """Reject an isolated action headline supported only by annual aggregate examples.

    Keep the newly released aggregate itself eligible. A separate direct report
    can establish a genuinely new individual action. Do not infer a date for
    an example from the publication date of its surrounding report.
    """
    annual = re.compile(
        r"20\d{2}年|年末|年間|年次|通年|今年|総括|"
        r"\b(?:20\d{2}|annual|year.end|full.year|this year|year in review)\b", re.I
    )
    aggregate = re.compile(
        r"件数|総額|市場全体|市場動向|市場規模|市場の規模|過去最高ペース|"
        r"前年比|通年比|年次集計|年間ランキング|業界全体|M&Aを席巻|"
        r"\b(?:aggregate|market trends?|deal volume|total value|year.over.year|"
        r"acquisitions surge|industry trends?|annual rankings?)\b", re.I
    )
    example = re.compile(
        r"単年最大案件|年間最大案件|その象徴となった|代表的な事例|代表例|"
        r"事例のひとつ|事例の一つ|一例として|筆頭に|"
        r"\b(?:for example|one example|the year.s largest deal|"
        r"the biggest deal of the year|among the largest deals)\b", re.I
    )
    action = re.compile(
        r"買収|合併|出資|資金調達|契約|発表|公開|発売|承認|稼働|着工|打ち上げ|"
        r"\b(?:acquir\w*|merg\w*|fundrais\w*|rais\w*|launch\w*|"
        r"announc\w*|releas\w*|approv\w*|sign\w*)\b", re.I
    )
    if not records or not action.search(title) or aggregate.search(title):
        return False

    def aggregate_example_record(record: dict) -> bool:
        source_title = record_public_title(record)
        lead = article_source_window(record)
        return bool(
            annual.search(source_title)
            and aggregate.search(source_title)
            and example.search(source_title + " " + lead[:8000])
        )

    return all(aggregate_example_record(record) for record in records)


def historical_headline_with_mixed_updates(title: str, facts: list[str], issue_date: str, *, source_facts: list[str] | None = None) -> bool:
    """Do not let a different current announcement validate an old named release."""
    if explicitly_historical_announcement(title, "。".join(facts), issue_date):
        return True
    # Prefer exact named product/version anchors over coincidental action verbs.
    # When there are no distinct anchors, leave the conservative original test.
    anchors = set(re.findall(r"\b(?:GPT|Claude|Gemini|Grok|Llama)[ -]?\d+(?:\.\d+)*\b", title, re.I))
    if not anchors or not re.search(r"発表|公開|発売|提供開始|\b(?:announc\w*|releas\w*|launch\w*|unveil\w*)\b", title, re.I):
        return False
    if re.search(r"修正|訂正|追加|更新|比較|検証|評価|判明|利用枠|"
                 r"\b(?:correct\w*|update\w*|benchmark\w*|compar\w*)\b", title, re.I):
        return False
    same_subject = [fact for fact in [*facts, *(source_facts or [])] if any(anchor.casefold() in fact.casefold() for anchor in anchors)]
    return bool(same_subject and explicitly_historical_announcement(title, "。".join(same_subject), issue_date))


def explicitly_historical_announcement(title: str, lead: str, issue_date: str) -> bool:
    """Conservative extra check for a dated old announcement presented as new."""
    issue_day = date.fromisoformat(issue_date)
    event_re = re.compile(
        r"発表|公開|発売|提供開始|要請|求めた|求める|"
        r"\b(?:announc\w*|releas\w*|launch\w*|ask\w*|request\w*|unveil\w*)\b", re.I
    )
    if not event_re.search(title):
        return False
    # Keep reports of a concrete new development, not mere publication dates.
    if re.search(r"訂正|修正|新たに|追加|更新|判明|今回|\b(?:correct\w*|update\w*|newly|reveal\w*)\b", title, re.I):
        return False
    # Consider all factual points, but only clauses describing the same kind
    # of announcement as the headline. Do not confuse historic context with
    # a new announcement; a recent matching action defeats the stale signal.
    action_groups = (
        r"発表|公開|発売|提供開始|\b(?:announc\w*|releas\w*|launch\w*|unveil\w*)\b",
        r"要請|求めた|求める|\b(?:ask\w*|request\w*)\b",
    )
    groups = [re.compile(pattern, re.I) for pattern in action_groups if re.search(pattern, title, re.I)]
    older = False
    for clause in re.split(r"[。！？\n]|(?<=[.!?])\s+(?=[A-Z])", lead.strip()):
        if not any(group.search(clause) for group in groups):
            continue
        event_dates = explicit_title_event_dates(clause, issue_day)
        if any(0 <= (issue_day - d).days <= 7 for d in event_dates):
            return False
        if event_dates and all((issue_day - d).days > 7 for d in event_dates):
            older = True
        for year, month in re.findall(r"(?<!\d)(20\d{2})\s*年\s*(\d{1,2})\s*月", clause):
            if 1 <= int(month) <= 12 and (issue_day.year - int(year)) * 12 + issue_day.month - int(month) >= 2:
                older = True
        english = re.search(
            r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})\b",
            clause, re.I,
        )
        if english and int(english.group(1)) < issue_day.year:
            older = True
    return older


def record_is_delayed_untrusted_recap(
    record: dict[str, Any],
    issue_date: str,
) -> bool:
    """Reject a late secondary retelling while preserving primary and material data."""
    if (
        str(record.get("source_class", "")) != "discovered_media"
        or record_has_trusted_editor_source(record)
    ):
        return False
    try:
        issue_day = date.fromisoformat(issue_date)
    except ValueError:
        return True
    title = record_public_title(record)
    excerpt = reader_facing_text(
        str(record.get("excerpt") or record.get("evidence") or ""),
        1200,
    )
    if (
        not PUBLICATION_EVENT_RE.search(title)
        or ACTUAL_EARNINGS_EVENT_RE.search(title)
        or MATERIAL_EARNINGS_EXCEPTION_RE.search(title)
        or ROUTINE_MARKET_EXCEPTION_RE.search(title)
        or (
            state_contract.ANALYSIS_HEADLINE_RE.search(title)
            and state_contract.ANALYSIS_REASONING_RE.search(excerpt)
        )
    ):
        return False
    event_dates = record_explicit_event_dates(record, issue_day)
    past_dates = {
        event_day
        for event_day in event_dates
        if event_day <= issue_day
    }
    return bool(
        past_dates
        and all((issue_day - event_day).days > 2 for event_day in past_dates)
    )


def expired_plan_claim(text: str, issue_date: str) -> bool:
    """Detect a dated plan whose stated execution is already in the past."""
    issue_day = date.fromisoformat(issue_date)
    for sentence in re.split(r"[。！？]", text):
        if not re.search(
            r"(?:を|に|付で|から)(?:正式に)?(?:開催|開始|発売|配信|発表|決定|就任|施行|稼働|完了)(?:する(?:予定(?:だ|です)?)?|予定(?:だ|です)?)(?:[。\s]|$)"
            r"|(?:正式決定する|正式に決定する|就任予定だ)(?:[。\s]|$)",
            sentence,
        ):
            continue
        # An explicit rescheduling or new decision can itself be the update.
        if re.search(r"延期|前倒し|撤回|中止|再開|改めて|予定だった|予定されていた", sentence):
            continue
        dates = explicit_title_event_dates(sentence, issue_day)
        if dates and all((issue_day - event_date).days > 7 for event_date in dates):
            return True
    return False


def record_document_is_current(record: dict[str, Any], issue_date: str) -> bool:
    try:
        issue_day = date.fromisoformat(issue_date)
    except ValueError:
        return False
    if issue_date >= TEMPORAL_SOURCE_V1_FROM:
        actual_day = headline_dateline(str(record.get("title") or ""), str(record.get("excerpt") or ""), issue_day)
        if actual_day is not None and not valid_date(actual_day.isoformat(), issue_date):
            return False
    text = f"{record.get('title', '')} {record.get('excerpt', '')}"
    title_dates = explicit_title_event_dates(str(record.get("title", "")), issue_day)
    if title_dates and all(
        event_date <= issue_day and (issue_day - event_date).days > 7
        for event_date in title_dates
    ):
        return False
    lead = reader_facing_text(str(record.get("excerpt", "")), 520)
    lead_dates = explicit_title_event_dates(lead, issue_day)
    # A refreshed article date must not make an expired approval plan new.
    if re.search(r"新社長|次期社長|社長就任|社長交代", str(record.get("title", ""))):
        for sentence in re.split(r"[。！？]", lead):
            if not re.search(r"株主総会.*取締役会.*(?:正式決定|正式に決定|就任予定)", sentence):
                continue
            approval_dates = explicit_title_event_dates(sentence, issue_day)
            if len(approval_dates) >= 2 and all(
                (issue_day - approval_date).days > 7
                for approval_date in approval_dates
            ):
                return False
    if (
        not title_dates
        and RECAP_EXPLAINER_RE.search(str(record.get("title", "")))
        and lead_dates
        and all(
            event_date <= issue_day and (issue_day - event_date).days > 7
            for event_date in lead_dates
        )
    ):
        return False
    document_date = sb_energy_release_dateline(
        str(record.get("url", "")), str(record.get("excerpt", ""))
    ) or embedded_document_date(text)
    url_date = url_document_date(str(record.get("url", "")))
    if document_date and not 0 <= (issue_day - document_date).days <= 7:
        return False
    if url_date and not 0 <= (issue_day - url_date).days <= 7:
        return False
    document_month = (
        url_document_month(str(record.get("url", "")))
        if record.get("source_class") == "discovered_media"
        or record.get("original_discovery_url")
        else None
    )
    if document_month:
        distance = abs(
            (issue_day.year * 12 + issue_day.month)
            - (document_month[0] * 12 + document_month[1])
        )
        if distance > 1:
            return False
    return True


def article_search_queries(record: dict[str, Any], original_title: str) -> list[str]:
    queries = [f'"{original_title}"']
    publisher = urllib.parse.urlparse(str(record.get("publisher_url", "")))
    host = publisher.netloc.lower().removeprefix("www.")
    if host:
        queries.append(f"site:{host} {original_title}")
    probe = event_probe_query(original_title)
    if probe and probe != original_title:
        queries.append(probe)
    return list(dict.fromkeys(queries))


# New discovery records carry a versioned clean body and the original source URL.
# Historical sealed records are not rewritten.
ARTICLE_BODY_POLICY_V2 = "clean-body-v2"
ARTICLE_INLINE_AD_V2 = re.compile(
    r"This Rare Signal Is Flashing Again|Total Conviction.{0,100}signal is flashing|"
    r"\bContinue\s*»|\bConsider supporting the site through a donation\b|"
    r"\bAdvertisement Crypto Briefing Pro\b|\bAdd your holdings to find\b",
    re.I,
)

def clean_extracted_body_v2(body: str) -> str:
    """Remove specific publisher boilerplate without truncating after inline ads."""
    body = strip_subscription_access_tail(body)
    # Remove only complete engagement widgets. Keep surrounding reporting,
    # including genuine audience numbers, and never edit sealed facts.
    body = re.sub(
        r"\bCombined views\s+[\d,.]+[kmb]?\s+\d+\s+Sources?\s*,\s*"
        r"first seen\s+\d+\s*(?:[smhdw]|minutes?|hours?|days?|weeks?)\s+ago\b"
        r"(?:\s+[\d,.]+[kmb]?\s+likes?\b)?[。]?",
        " ", body, flags=re.I,
    )
    # Apply on acquisition, not against previously sealed evidence.
    chrome = dated_news_list_tail(body)
    if chrome is not None:
        body = body[:chrome]
    # Author introductions may precede real article prose, so only treat
    # unmistakable comment/recommendation/donation tails as terminal.
    tail = re.search(
        r"■関連キーワード|今、あなたにオススメ|\[\s*Login to comment\s*\]|"
        r"\bSort by\b.{0,50}\bOldest\b|A favor to ask while you're here|"
        r"As the Lord Leads, Pray with Us|\b(?:Sponsored Content|Recommended for you|Reader Comments)\b|"
        r"Comments\s+Leave a Reply|他にも興味を持つかもしれないニュース：|"
        r"Advertisement\s+Advertisement\s+Advertisement.{0,250}\bRanking\s+1\s*\.",
        body, re.I,
    )
    if tail:
        body = body[:tail.start()]
    # Avoid the sentence splitter's synthetic trailing Japanese periods for
    # source text; preserve exact substrings and all material numeric units.
    pieces = re.split(r"(?<=[。！？!?])\s*|(?<=\.)\s+(?=[A-Z0-9“\"'])", body)
    kept = [part.strip() for part in pieces
            if part.strip() and not ARTICLE_INLINE_AD_V2.search(part)
            and not re.search(r"著者のコラム一覧|著者プロフィール|\b\d+ Comments\b.{0,60}©", part, re.I)]
    return " ".join(kept)


def actual_article_body(record):
    """No snippet, empty inventory or transport-limited body counts as source completion."""
    record = subscription_access_record(record)
    return (record.get("article_body_policy")!="search-snippet-v1"
            and not record.get("body_transport_limit_reached")
            and record_has_material_body(record_public_title(record),record)
            and bool(source_claims(editor_source_fact_inventory("e",record,LOSSLESS_FACTS_FROM), "2026-12-31")))


def article_record_from_candidate(
    category_label: str,
    record: dict[str, Any],
    original_title: str,
    candidate_url: str,
    result_title: str,
    description: str,
    *, start_deadline=None, note=lambda *_: None,
) -> dict[str, Any] | None:
    new_policy = record.get("article_body_policy") in {"search-snippet-v1",ARTICLE_BODY_POLICY_V2}
    candidate_host = urllib.parse.urlparse(candidate_url).netloc.lower()
    discovery_redirect = candidate_host == "news.google.com" or candidate_host.endswith(
        ".news.google.com"
    )
    if not discovery_redirect and not candidate_matches_publisher(record, candidate_url):
        note("candidate.publisher_mismatch")
        return None
    publisher_candidate = (
        google_news_publisher_url(candidate_url)
        if discovery_redirect
        else candidate_url
    )
    source_candidates = list(
        dict.fromkeys(
            [
                *([publisher_candidate] if publisher_candidate else []),
                candidate_url,
            ]
        )
    )
    attempts = [
        (source_candidate, attempt)
        for source_candidate in source_candidates
        for attempt in (source_candidate, jina_url(source_candidate))
    ]
    best_partial = None
    for source_candidate, attempt in attempts:
        route = "direct" if attempt == source_candidate else "reader"
        def seen(reason):
            note(f"{route}.{reason}")
        remaining=12 if start_deadline is None else min(12,start_deadline-monotonic())
        if remaining<1:
            seen("deadline_before_attempt")
            break
        seen("attempted")
        try:
            page_raw, content_type, resolved_url = request_bytes(attempt, timeout=remaining, byte_limit=2_000_000, allow_partial=not new_policy)
            page_title, body = page_text(page_raw, content_type, full=True)
        except (OSError, TimeoutError, urllib.error.URLError, ValueError, http.client.IncompleteRead) as exc:
            seen(diagnostics.transport_reason(exc))
            continue
        reader_fetch = (
            urllib.parse.urlparse(resolved_url).netloc.lower() == "r.jina.ai"
        )
        reader_resolved_discovery = (
            source_candidate == candidate_url
            and reader_resolved_discovery_url(candidate_url, resolved_url)
        )
        effective_url = (
            source_candidate
            if reader_fetch
            else resolved_url
        )
        if not reader_resolved_discovery and not candidate_matches_publisher(
            record, effective_url
        ):
            seen("publisher_mismatch")
            continue
        body = clean_extracted_body_v2(body)
        body_record = {**record, "excerpt": body}
        combined = (
            body
            if record_has_material_body(original_title, body_record)
            else clean_extracted_body_v2(f"{description} {body}")
        )
        candidate_record = {**record, "excerpt": combined}
        if new_policy:
            # Search descriptions are not original source text. Never let a
            # snippet make an otherwise unusable downloaded page pass.
            combined=body
            candidate_record={**record,"excerpt":body,"article_body_policy":ARTICLE_BODY_POLICY_V2,"body_transport_limit_reached":False}
            if not actual_article_body(candidate_record):
                if not body:
                    reason = "empty_extracted_body"
                elif state_contract.navigation_shell_text(body):
                    reason = "navigation_shell"
                else:
                    reason = "no_usable_body_facts"
                seen(reason)
                continue
        rejection = (
            "short_body" if len(combined) < 80 else
            "navigation_shell" if state_contract.navigation_shell_text(combined) else
            "no_usable_body_facts" if not record_has_material_body(original_title, candidate_record) else
            "entity_or_category_mismatch" if not category_identity_ok(category_label, original_title, combined) else
            "headline_mismatch" if not article_result_matches(original_title, page_title or result_title) else
            "document_date_or_period_mismatch" if not document_matches_discovery(
                record, effective_url, page_title or result_title, combined,
            ) else None
        )
        if rejection:
            seen(rejection)
            continue
        parsed = urllib.parse.urlparse(effective_url)
        page_date = sb_energy_release_dateline(effective_url, combined) or embedded_document_date(
            page_raw.decode("utf-8", errors="ignore")
        )
        discovered_day = str(record.get("published_date") or "")
        if discovered_day >= TEMPORAL_SOURCE_V1_FROM:
            try:
                stamped_day = headline_dateline(original_title, combined, date.fromisoformat(discovered_day))
            except ValueError:
                stamped_day = None
            if stamped_day:
                page_date = stamped_day
        resolved_label = (
            str(record.get("label", ""))
            if reader_resolved_discovery
            else parsed.netloc.lower().removeprefix("www.")
        )
        publisher_url = str(record.get("publisher_url", ""))
        if not reader_resolved_discovery and parsed.scheme in {"http", "https"} and parsed.netloc:
            publisher_url = f"{parsed.scheme}://{parsed.netloc}"
        recovered = {
            **record,
            "label": resolved_label or str(record.get("label", "")),
            "url": effective_url,
            "publisher_url": publisher_url,
            "published_date": page_date.isoformat() if page_date else record.get("published_date"),
            **({"discovery_published_date": discovered_day} if discovered_day >= TEMPORAL_SOURCE_V1_FROM and page_date and page_date.isoformat() != discovered_day else {}),
            "original_discovery_url": str(record.get("original_discovery_url") or record.get("url", "")),
            "article_body_policy": ARTICLE_BODY_POLICY_V2,
            "body_transport_limit_reached": len(page_raw)>=2_000_000,
            "title": original_title,
            "excerpt": combined,
            "evidence": (
                f"Google News RSSで「{original_title}」を確認し、"
                f"配信元ページ{effective_url}を特定した。"
                f"本文抽出: {combined[:700]}"
            ),
        }
        if new_policy and recovered["body_transport_limit_reached"]:
            best_partial=recovered
            seen("body_byte_limit")
            continue
        seen("accepted_body")
        return recovered
    return best_partial


def enrich_discovered_record(
    category: dict[str, Any],
    record: dict[str, Any],
    *, start_deadline=None, note=lambda *_: None,
) -> dict[str, Any]:
    original_title = record_public_title(record)
    if not original_title:
        note("candidate.no_title")
        return record
    category_label = str(category.get("label", ""))
    new_policy=record.get("article_body_policy") in {"search-snippet-v1",ARTICLE_BODY_POLICY_V2}
    if new_policy:
        start_deadline=min(start_deadline,monotonic()+75) if start_deadline is not None else monotonic()+75
    direct = article_record_from_candidate(
        category_label,
        record,
        original_title,
        str(record.get("url", "")),
        original_title,
        str(record.get("excerpt", "")), start_deadline=start_deadline, note=note,
    )
    if direct and (not new_policy or actual_article_body(direct)):
        return direct
    partial=direct

    def resolve_candidates(
        values: list[tuple[int, str, str, str]],
    ) -> dict[str, Any] | None:
        best_partial=partial
        for _, candidate_url, result_title, description in (values if new_policy else values[:8]):
            if start_deadline is not None and monotonic()+1>=start_deadline:
                note("lookup.deadline_before_candidate")
                break
            if new_policy and candidate_url==str(record.get("url","")):
                continue
            parsed_candidate = urllib.parse.urlparse(candidate_url)
            snippet_record = {
                **record,
                "label": parsed_candidate.netloc.lower().removeprefix("www."),
                "url": candidate_url,
                "publisher_url": (
                    f"{parsed_candidate.scheme}://{parsed_candidate.netloc}"
                ),
                "original_discovery_url": str(record.get("url", "")),
                "title": original_title,
                "excerpt": description,
                "evidence": (
                    f"Google News RSSで「{original_title}」を確認し、"
                    f"配信元ページ候補{candidate_url}と本文抜粋を特定した。"
                    f"本文抜粋: {description[:700]}"
                ),
            }
            resolved = article_record_from_candidate(
                category_label,
                record,
                original_title,
                candidate_url,
                result_title,
                description, start_deadline=start_deadline, note=note,
            )
            if resolved and (not new_policy or actual_article_body(resolved)):
                return resolved
            if resolved and new_policy:
                best_partial=resolved
            if not new_policy and (
                description
                and category_identity_ok(
                    category_label,
                    original_title,
                    description,
                )
                and document_matches_discovery(
                    record,
                    candidate_url,
                    result_title,
                    description,
                )
                and record_has_material_body(original_title, snippet_record)
            ):
                return snippet_record
        return best_partial

    candidates: dict[str, tuple[int, str, str, str]] = {}
    tested_urls = set()
    for query in article_search_queries(record, original_title):
        remaining=12 if start_deadline is None else min(12,start_deadline-monotonic())
        if remaining<1:
            note("lookup.deadline_before_search")
            break
        note("lookup.attempted")
        search_url = "https://www.bing.com/search?" + urllib.parse.urlencode(
            {"format": "rss", "q": query}
        )
        try:
            raw, _, _ = request_bytes(search_url, timeout=remaining)
            root = ET.fromstring(raw)
        except (OSError, TimeoutError, urllib.error.URLError, ET.ParseError) as exc:
            note(f"lookup.{diagnostics.transport_reason(exc)}")
            continue
        for item in root.findall(".//item"):
            result_title = compact_text(item.findtext("title") or "", 220)
            candidate_url = compact_text(item.findtext("link") or "", 1000)
            description = html_fragment_text(item.findtext("description") or "", 1000)
            if (
                not candidate_url.startswith(("http://", "https://"))
                or "news.google.com" in candidate_url
                or not candidate_matches_publisher(record, candidate_url)
                or not article_result_matches(
                    original_title,
                    result_title,
                )
                or not category_identity_ok(
                    category_label,
                    result_title,
                    description,
                )
            ):
                continue
            candidate = (
                article_candidate_score(
                    original_title,
                    f"{result_title} {description}",
                ),
                candidate_url,
                result_title,
                description,
            )
            current = candidates.get(candidate_url)
            if current is None or candidate[0] > current[0]:
                candidates[candidate_url] = candidate
        # Spend the remaining deadline on an exact publisher hit before
        # another search. A title match never substitutes for verified facts.
        if new_policy and candidates:
            best = max(candidates.values())
            if best[1] not in tested_urls and best[2].strip() == original_title.strip():
                tested_urls.add(best[1])
                hit = resolve_candidates([best])
                if hit and actual_article_body(hit):
                    note("lookup.exact_body_verified")
                    return {**hit, "body_recovery_attempted": True, "body_recovery_deferred": False}
                if hit:
                    partial = hit
    if not candidates:
        note("lookup.no_matching_publisher_candidate")
    remaining_hits = [v for u, v in candidates.items() if u not in tested_urls]
    result=resolve_candidates(sorted(remaining_hits, reverse=True)) or record
    # A second broad search may discover a new original URL, but the same
    # failed source/body must not trigger identical HTTP work on every pass.
    return {**result,"body_recovery_attempted":True,
            "body_recovery_deferred":bool(start_deadline is not None and monotonic()+1>=start_deadline and not actual_article_body(result))} if new_policy else result


def enrichment_target_urls(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
) -> set[str]:
    targets: set[str] = set()
    category_label = str(category.get("label", ""))
    # Every URL counted as a material candidate must get the same enrichment
    # opportunity. Clustering is an editorial deduplication step and must not
    # shrink the collector's resolution set.
    for record in records:
        url = str(record.get("url", ""))
        title = record_public_title(record)
        excerpt = str(record.get("excerpt") or "")
        if (
            url
            and record.get("observed")
            and valid_date(record.get("published_date"), issue_date)
            and record_document_is_current(record, issue_date)
            and editor_candidate_boundary(
                category_label,
                title,
                excerpt,
                source_label=str(record.get("label", "")),
            )
            and (not record.get("body_recovery_attempted") if lossless_fact_policy(issue_date) else True)
            and ((not actual_article_body(record)) if lossless_fact_policy(issue_date) and record.get("article_body_policy") in {"search-snippet-v1",ARTICLE_BODY_POLICY_V2} else (record.get("article_body_policy")=="search-snippet-v1" or not record_has_material_body(title, record)))
        ):
            targets.add(url)
    return targets


def enrich_discovered_records(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
    *, start_deadline=None, observations=None,
) -> list[dict[str, Any]]:
    def usable(record):
        if issue_date < READER_DEPTH_FROM or record.get("article_body_policy") == "search-snippet-v1":
            return record
        if fragment_only(str(record.get("excerpt") or "")):
            return {**record, "article_body_policy":"search-snippet-v1",
                    "reader_depth_gap":"fragment_only"}
        return record
    records = [usable(r) for r in records]
    targets = enrichment_target_urls(category, issue_date, records)
    # Dict construction is serial; each worker updates only its URL counter.
    if observations is not None:
        for url in targets:
            observations.setdefault(url, {})
    def acquire(record):
        url = str(record.get("url", ""))
        if url not in targets:
            return record
        def note(code):
            if observations is not None:
                counts = observations[url]
                counts[code] = counts.get(code, 0) + 1
        if start_deadline is not None and monotonic()+1>=start_deadline:
            note("candidate.deadline_before_enrichment")
            return record
        return usable(enrich_discovered_record(category, record, start_deadline=start_deadline, note=note))
    if not lossless_fact_policy(issue_date):
        return [acquire(record) for record in records]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(acquire,records))


def discovery_record_is_relevant(
    category: dict[str, Any],
    issue_date: str,
    record: dict[str, Any],
) -> bool:
    title = record_public_title(record)
    excerpt = str(record.get("excerpt") or "")
    return bool(
        valid_date(record.get("published_date"), issue_date)
        and record_document_is_current(record, issue_date)
        and not roster_name_collision(category.get("label"), issue_date, title, excerpt)
        and not (category.get("label") == "SoftBank" and issue_date >= business_scope.ACTIVATION_DATE
                 and business_scope.source_reason(title, excerpt))
        and editor_candidate_boundary(
            str(category.get("label", "")),
            title,
            excerpt,
            source_label=str(record.get("label", "")),
        )
    )


def discovery_record_is_material(record: dict[str, Any]) -> bool:
    title = record_public_title(record)
    excerpt = str(record.get("excerpt") or "")
    text = f"{title} {excerpt}"
    return bool(
        title
        and excerpt
        and not record_has_only_headline(title, record)
        and not state_contract.navigation_shell_text(text)
        and not state_contract.NO_UPDATE_ASSERTION_RE.search(text)
        and material_event_candidate(title, excerpt)
    )


def discovery_record_needs_resolution(record: dict[str, Any]) -> bool:
    """Keep concrete headline-only changes visible until enrichment finishes."""
    title = record_public_title(record)
    excerpt = str(record.get("excerpt") or "")
    return bool(
        discovery_record_is_material(record)
        or (
            title
            and excerpt
            and record_evidence_depth(title, record) == "headline"
            and material_event_candidate(title, excerpt)
        )
    )


def material_candidate_has_resolved_peer(
    candidate: dict[str, Any],
    records: list[dict[str, Any]],
) -> bool:
    """Resolve one search candidate by event, not only by its discovery URL."""
    candidate_title = record_public_title(candidate)
    if not candidate_title:
        return False
    return any(
        record.get("observed")
        and same_material_event(candidate_title, record_public_title(record))
        and actual_article_body(record)
        for record in records
    )


def remaining_editor_coverage_gaps(
    bundle: dict[str, Any],
    report: dict[str, Any],
) -> list[str]:
    """Keep only material topic gaps that lack a body-rich peer for every event."""
    remaining: list[str] = []
    categories = bundle.get("categories", {})
    issue_date = str(bundle.get("issue_date", ""))
    for gap in report.get("editor_coverage_gaps", []):
        label, separator, topic = str(gap).partition("/")
        entry = categories.get(label) if isinstance(categories, dict) else None
        if not separator or not isinstance(entry, dict):
            remaining.append(str(gap))
            continue
        records = [
            record
            for record in entry.get("records", [])
            if isinstance(record, dict)
        ]
        unresolved_query_ids = {
            str(check.get("query_id"))
            for check in entry.get("discovery_checks", [])
            if isinstance(check, dict)
            and topic in check.get("watch_topic_ids", [])
            and int(check.get("material_candidate_count", 0)) > 0
            and int(check.get("resolved_candidate_count", 0)) == 0
        }
        bounded_depth_attempted = any(
            isinstance(check, dict)
            and str(check.get("query_id", "")).startswith("depth:")
            and topic in check.get("watch_topic_ids", [])
            for check in entry.get("discovery_checks", [])
        )
        candidates = [
            record
            for record in records
            if unresolved_query_ids
            & {
                str(query_id)
                for query_id in record.get("discovery_query_ids", [])
            }
            and discovery_record_is_material(record)
            and bool(issue_date)
            and valid_date(record.get("published_date"), issue_date)
            and record_document_is_current(record, issue_date)
            and editor_candidate_boundary(
                label,
                record_public_title(record),
                str(record.get("excerpt") or ""),
                source_label=str(record.get("label", "")),
            )
        ]
        # Discovery counters are historical collection metadata. If every URL
        # they counted now fails the current material boundary, the Editor has
        # no honest coverage obligation and should not trigger recollection.
        if candidates and not all(
            material_candidate_has_resolved_peer(candidate, records)
            for candidate in candidates
        ) and not bounded_depth_attempted:
            remaining.append(str(gap))
    return remaining


def diversify_empty_depth(spec, fallback, category, issue_date):
    """Reuse the existing empty-result retry, never replace a primary source."""
    kind = spec.get("target_source_class")
    topics = spec.get("watch_topic_ids", [])
    hosts = spec.get("allowed_hosts", [])
    if (issue_date < "2026-12-30" or kind not in ("specialist_media", "major_media")
            or len(topics) != 1 or len(hosts) != 1
            or spec.get("query_id") != f"depth:{kind}:{topics[0]}:bing"):
        return fallback
    prefix = "site:" + hosts[0] + " "
    if not spec["query"].startswith(prefix) or spec["query"].count("site:") != 1:
        return fallback
    alternatives = []
    for publisher in discovery_publishers_for_topic(category["label"], topics[0]):
        host = normalized_source_host(publisher.get("url"))
        if (publisher.get("source_class") == kind and host and host != hosts[0]
                and host not in alternatives):
            alternatives.append(host)
    offset = 0
    if issue_date >= "2026-12-31" and kind == "specialist_media":
        # Topic matches keep the first probe. Give untargeted registered
        # publishers a turn on the existing empty-result fallback only.
        broad = []
        for publisher in configured_depth_publishers().get(category["label"], []):
            host = normalized_source_host(publisher.get("url"))
            if (publisher.get("source_class") == kind and host and host != hosts[0]
                    and "registered_seed_depth" in publisher.get("roles", [])
                    and not publisher.get("topic_ids_by_category", {}).get(category["label"])
                    and host not in broad):
                broad.append(host)
        if broad:
            alternatives = broad + [h for h in alternatives if h not in broad]
            offset = next((i for i, t in enumerate(category.get("watch_topics", []))
                           if t.get("id") == topics[0]), 0)
    if not alternatives:
        return fallback
    host = alternatives[(date.fromisoformat(issue_date).toordinal() + offset) % len(alternatives)]
    return dict(fallback, allowed_hosts=[host], original_query=spec["query"],
                query="site:" + host + " " + spec["query"][len(prefix):],
                empty_primary_host=hosts[0])


def discovery_fallback_spec(spec: dict[str, Any]) -> dict[str, Any] | None:
    fallback_provider = str(spec.get("fallback_provider", ""))
    primary_provider = str(spec.get("provider", ""))
    if (
        not fallback_provider
        or fallback_provider == primary_provider
        or spec.get("fallback_attempted")
    ):
        return None
    return {
        **spec,
        "provider": fallback_provider,
        "fallback_provider": "",
        "fallback_attempted": True,
        "fallback_from_provider": primary_provider,
    }


def recovery_fallback(spec, category, issue_date):
    """Spend the one existing alternate-provider retry on complementary anchors."""
    fallback = discovery_fallback_spec(spec)
    title = spec.get("source_recovery_target_title")
    if (not fallback or issue_date < "2026-12-31" or not title
            or spec.get("allowed_hosts") or not spec["query"].endswith(" when:3d")):
        return fallback
    plain = unicodedata.normalize("NFKC", title)
    clean = re.sub(r"(?<![A-Za-z0-9])(?:19|20)\d{2}(?:[-/]\d{1,2})?(?:年(?:\d{1,2}月(?:\d{1,2}日)?)?)?", " ", plain)
    identities = [t for t in category.get("identity_terms", []) if len(t) >= 2
                  and re.search(r"(?<![a-zA-Z0-9])"+re.escape(t)+r"(?![a-zA-Z0-9])",plain,re.I)]
    anchors = identities[:1]
    if not anchors and category.get("label") in category.get("identity_terms", []) and category.get("label") not in MACRO_CATEGORY_SCOPE_RE:
        anchors = [category["label"]]
    if not anchors:
        return fallback
    tokens = re.findall(r"[「『]([^」』]{2,18})[」』]", clean)
    tokens += re.findall(r"(?<![a-zA-Z0-9])(?:[A-Z]{2,8}|[A-Z][a-z]+[A-Z][A-Za-z]*)(?![a-zA-Z0-9])", clean)
    if re.search(r"[ぁ-ん一-龥]", clean):
        tokens += re.findall(r"(?<![a-zA-Z0-9])[A-Z][a-z]{2,}(?![a-zA-Z0-9])", clean)
    tokens += re.findall(r"[一-龥]{2,10}|[ァ-ヶー]{3,12}", re.sub(r"([一-龥]{2,})[一-龥]([ぁ-ん][一-龥][ぁ-ん])", r"\1 ", clean))
    tokens += event_probe_terms(clean)
    words = list(anchors)
    for token in tokens:
        if (not re.fullmatch(r"[A-Za-z0-9一-龥ぁ-んァ-ヶー]+", token)
                or not re.search(r"[a-zA-Z一-龥ァ-ヶ]", token)
                or token.lower() in {"or","and","not","deal","updated","the","with","months","時点","シーズン"}
                or any(token.casefold() in w.casefold() or w.casefold() in token.casefold() for w in words)):
            continue
        words.append(token)
        if len(words) == 4:
            break
    if len(words) >= 3:
        fallback.update(original_query=spec["query"],query="("+" ".join(words)+") when:3d")
    return fallback


def fetch_discovery_spec(
    category: dict[str, Any],
    issue_date: str,
    spec: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    query = str(spec["query"])
    provider = str(spec.get("provider"))
    locale = spec.get("locale") if isinstance(spec.get("locale"), dict) else {}
    if provider == "google_news_rss":
        rss_url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {
                "q": query,
                "hl": str(locale.get("hl") or "ja"),
                "gl": str(locale.get("gl") or "JP"),
                "ceid": str(locale.get("ceid") or "JP:ja"),
            }
        )
        provider_label = "Google News RSS"
    elif provider == "bing_rss":
        rss_url = "https://www.bing.com/search?" + urllib.parse.urlencode(
            {"format": "rss", "q": query}
        )
        provider_label = "Bing indexed search"
    else:
        raise ValueError(f"unsupported discovery provider: {provider}")

    try:
        raw, _, _ = request_bytes(rss_url)
        root = ET.fromstring(raw)
    except (OSError, TimeoutError, urllib.error.URLError, ET.ParseError) as exc:
        fallback = recovery_fallback(spec, category, issue_date)
        if fallback is not None:
            records, check = fetch_discovery_spec(
                category,
                issue_date,
                fallback,
            )
            check["evidence_summary"] = (
                f"{provider_label}失敗後に代替検索を実行した。"
                f"{check['evidence_summary']}"
            )
            return records, check
        return [], {
            **spec,
            "url": rss_url,
            "label": provider_label,
            "slot_state": "search_unavailable",
            "result_count": 0,
            "relevant_result_count": 0,
            "material_candidate_count": 0,
            "resolved_candidate_count": 0,
            "evidence_summary": f"検索に失敗した: {type(exc).__name__}: {exc}",
        }

    result_count = 0
    scoped_out = set()
    active_business_scope = category.get("label") == "SoftBank" and issue_date >= business_scope.ACTIVATION_DATE
    relevant_urls: set[str] = set()
    material_urls: set[str] = set()
    records: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        title = compact_text(item.findtext("title") or "", 220)
        link = compact_text(item.findtext("link") or "", 1000)
        if not title or not link.startswith(("http://", "https://")):
            continue
        result_count += 1
        description = html_fragment_text(item.findtext("description") or "", 1200)
        published_date = parse_rss_date(item.findtext("pubDate"))
        source = item.find("source") if provider == "google_news_rss" else None
        parsed = urllib.parse.urlparse(link)
        source_label = (
            compact_text(source.text or "", 120)
            if source is not None
            else parsed.netloc.lower().removeprefix("www.")
        )
        publisher_url = (
            compact_text(source.get("url") or "", 1000)
            if source is not None
            else f"{parsed.scheme}://{parsed.netloc}"
        )
        if not publisher_url.startswith(("http://", "https://")):
            publisher_url = ""
        channel = str(spec.get("channel") or "web")
        record = {
            "label": source_label or provider_label,
            "url": link,
            "source_role": (
                "independent_media_or_data"
                if channel == "web"
                else "social_or_video_signal"
            ),
            "channel": channel,
            "source_class": "discovered_media",
            "publisher_url": publisher_url,
            "observed": True,
            "published_date": published_date,
            "title": title,
            "excerpt": description or title,
            **({"article_body_policy":"search-snippet-v1"} if lossless_fact_policy(issue_date) else {}),
            "discovery_query_ids": [str(spec["query_id"])],
            "watch_topic_ids": list(spec["watch_topic_ids"]),
            "evidence": (
                f"{provider_label}で「{title}」を確認した。"
                f"配信元は{source_label or parsed.netloc}、配信日は"
                f"{published_date or '日付不明'}。"
            ),
        }
        allowed_hosts = [
            str(host)
            for host in spec.get("allowed_hosts", [])
            if isinstance(host, str) and host.strip()
        ]
        if allowed_hosts and not record_matches_allowed_hosts(record, allowed_hosts):
            continue
        excluded_hosts=spec.get("source_recovery_excluded_hosts",[])
        if excluded_hosts and record_matches_allowed_hosts(record,excluded_hosts):
            continue
        target_title=spec.get("source_recovery_target_title")
        if target_title and not article_result_matches(target_title,title):
            continue
        if active_business_scope and business_scope.source_reason(title, description):
            scoped_out.add(link)
            continue
        if not discovery_record_is_relevant(category, issue_date, record):
            continue
        relevant_urls.add(link)
        if discovery_record_needs_resolution(record):
            material_urls.add(link)
        records.append(record)

    if (spec.get("allowed_hosts") or spec.get("source_recovery_target_title")) and not relevant_urls:
        fallback = recovery_fallback(spec, category, issue_date)
        if fallback is not None:
            fallback = diversify_empty_depth(spec, fallback, category, issue_date)
            if spec.get("official_topic_probe"):
                fallback.update(query=spec["official_topic_probe"], original_query=spec["query"],
                                locale={"hl":"en","gl":"US","ceid":"US:en"})
            fallback_records, fallback_check = fetch_discovery_spec(
                category,
                issue_date,
                fallback,
            )
            fallback_check["evidence_summary"] = (
                f"{provider_label}の対象ドメイン結果が0件だったため"
                f"代替検索を実行した。{fallback_check['evidence_summary']}"
            )
            return fallback_records, fallback_check

    return records, {
        **spec,
        "url": rss_url,
        "label": provider_label,
        "slot_state": "searched",
        "result_count": result_count,
        "relevant_result_count": len(relevant_urls),
        "material_candidate_count": len(material_urls),
        "resolved_candidate_count": 0,
        "material_urls": sorted(material_urls),
        **({"subject_scope_excluded_count": len(scoped_out)} if active_business_scope else {}),
        "evidence_summary": (
            f"{result_count}件を確認し、対象期間・カテゴリに合う結果は"
            f"{len(relevant_urls)}件、重要更新候補は{len(material_urls)}件だった。"
        ),
    }


def execute_discovery_specs(
    category: dict[str, Any],
    issue_date: str,
    specs: list[dict[str, Any]],
    *, start_deadline=None,
) -> list[tuple[int, list[dict[str, Any]], dict[str, Any]]]:
    """Fetch one bounded discovery pass while preserving configured order."""
    search_results: list[tuple[int, list[dict[str, Any]], dict[str, Any]]] = []
    if not specs:
        return search_results
    from time import monotonic
    def fetch(spec):
        if start_deadline is not None and monotonic()>=start_deadline:
            raise TimeoutError("source-recovery start budget exhausted; candidate remains unresolved")
        return fetch_discovery_spec(category,issue_date,spec)
    workers = max(1, int(os.getenv("NIGHT_SIGNAL_SEARCH_CONCURRENCY", "8")))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(fetch, spec): index
            for index, spec in enumerate(specs)
        }
        for future in concurrent.futures.as_completed(futures):
            index = futures[future]
            try:
                records, check = future.result()
            except (OSError, TimeoutError, ValueError) as exc:
                spec = specs[index]
                records = []
                check = {
                    **spec,
                    "url": (
                        "https://news.google.com/"
                        if spec.get("provider") == "google_news_rss"
                        else "https://www.bing.com/"
                    ),
                    "label": str(spec.get("provider") or "search"),
                    "slot_state": "search_unavailable",
                    "result_count": 0,
                    "relevant_result_count": 0,
                    "material_candidate_count": 0,
                    "resolved_candidate_count": 0,
                    "evidence_summary": f"検索に失敗した: {type(exc).__name__}: {exc}",
                }
            search_results.append((index, records, check))
    return sorted(search_results, key=lambda value: value[0])


def merge_discovery_results(
    records_by_url: dict[str, dict[str, Any]],
    search_results: list[tuple[int, list[dict[str, Any]], dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Merge query provenance without dropping a richer duplicate result."""
    # Resolved articles retain the discovery URL as their dictionary key.
    # Do not enqueue the same verified version again through a direct link.
    def version(row):
        return (row.get("url"), row.get("published_date"), record_public_title(row).strip())
    aliases = {version(row): row for key, row in records_by_url.items()
               if row.get("url") and key != row["url"] and row.get("observed")
               and row.get("published_date") and record_public_title(row).strip()
               and row.get("article_body_policy") == ARTICLE_BODY_POLICY_V2
               and actual_article_body(row)}
    checks: list[dict[str, Any]] = []
    for _, records, check in search_results:
        checks.append(check)
        for record in records:
            link = str(record.get("url", ""))
            current = records_by_url.get(link)
            if current is None and record.get("article_body_policy") == "search-snippet-v1":
                current = aliases.get(version(record))
            if current is None:
                records_by_url[link] = record
                continue
            query_ids = list(
                dict.fromkeys(
                    [
                        *current.get("discovery_query_ids", []),
                        *record.get("discovery_query_ids", []),
                    ]
                )
            )
            topic_ids = list(
                dict.fromkeys(
                    [
                        *current.get("watch_topic_ids", []),
                        *record.get("watch_topic_ids", []),
                    ]
                )
            )
            if (current.get("article_body_policy") != ARTICLE_BODY_POLICY_V2 and
                len(str(record.get("excerpt", ""))) > len(str(current.get("excerpt", "")))):
                records_by_url[link] = {
                    **record,
                    **({"body_recovery_attempted":True,"body_recovery_deferred":bool(current.get("body_recovery_deferred"))} if current.get("body_recovery_attempted") else {}),
                    "discovery_query_ids": query_ids,
                    "watch_topic_ids": topic_ids,
                }
            else:
                current["discovery_query_ids"] = query_ids
                current["watch_topic_ids"] = topic_ids
    return checks


def body_resolution_index(records):
    """Bind source-body resolution to both original discovery and resolved URLs."""
    index={}
    for record in records:
        if not actual_article_body(record):
            continue
        for key in ("url","original_discovery_url"):
            url=str(record.get(key) or "")
            if url:
                index[url]=record
    return index


def refresh_enriched_records(records_by_url, records):
    """Retain original query keys; never refetch a successfully acquired body."""
    keys=list(records_by_url)
    if len(keys)!=len(records):
        raise ValueError("enrichment changed record cardinality")
    for key,record in zip(keys,records):
        records_by_url[key]=record


def finalize_discovery_checks(
    checks: list[dict[str, Any]],
    records: list[dict[str, Any]],
    *, issue_date: str = "",
) -> list[dict[str, Any]]:
    """Bind search counters to the strongest Evidence obtained after enrichment."""
    enriched_by_url: dict[str, dict[str, Any]] = {}
    for record in records:
        enriched_by_url[str(record.get("url"))] = record
        original_url = str(record.get("original_discovery_url") or "")
        if original_url:
            enriched_by_url[original_url] = record
    body_index=body_resolution_index(records) if lossless_fact_policy(issue_date) else {}
    # A later headline alias cannot supersede an already resolved body.
    enriched_by_url.update(body_index)
    for check in checks:
        if check["slot_state"] == "search_unavailable":
            continue
        material_urls = check.pop("material_urls", [])
        if lossless_fact_policy(issue_date):
            unresolved=[url for url in dict.fromkeys(material_urls) if url not in body_index]
            check["body_resolved_candidate_count"]=len(set(material_urls))-len(unresolved)
            check["unresolved_body_candidate_count"]=len(unresolved)
            check["unresolved_body_urls"]=unresolved
            check["body_resolution_state"] = (
                "unresolved" if unresolved else
                "resolved" if material_urls else "no_material_candidates"
            )
        resolved = sum(
            bool(
                record
                and record_evidence_depth(record_public_title(record), record) != "none"
            )
            for url in material_urls
            for record in [enriched_by_url.get(str(url))]
        )
        if lossless_fact_policy(issue_date):
            check["headline_or_body_candidate_count"] = resolved
            resolved = check["body_resolved_candidate_count"]
        check["resolved_candidate_count"] = resolved
        if check["relevant_result_count"] == 0:
            check["slot_state"] = "searched_no_results"
        elif check["material_candidate_count"] == 0:
            check["slot_state"] = "searched_no_material_results"
        elif check.get("unresolved_body_urls"):
            check["slot_state"] = "searched_unresolved"
        elif resolved:
            check["slot_state"] = "searched_resolved"
        else:
            check["slot_state"] = "searched_unresolved"
        check["evidence_summary"] += (
            f" 確認済みの重要更新候補は{resolved}件。"
        )
        if lossless_fact_policy(issue_date):
            check["evidence_summary"] += (
                f" 本文取得済み{check['body_resolved_candidate_count']}件、"
                f"本文未取得{check['unresolved_body_candidate_count']}件。"
            )
    return checks


def discovery_gaps(specs, results, required_locales=()):
    """Retry one query per uncovered topic and channel, sharing overlapping retries."""
    def slots(spec):
        keys = {(topic, spec.get("channel") or "web") for topic in spec.get("watch_topic_ids", [])}
        if spec.get("purpose") == "horizon":
            # Horizon queries intentionally carry no watch topic. Mirror the
            # final evidence checks for any horizon and each required locale.
            keys.add(("horizon", None, None))
            locale = (spec.get("locale") or {}).get("id")
            if locale and locale in required_locales:
                keys.add(("horizon", "local", locale))
        return keys

    covered = set()
    for index, _, check in results:
        if check["slot_state"] != "search_unavailable":
            covered.update(slots(specs[index]))
    retry = []
    for index, _, check in results:
        needed = slots(specs[index]) - covered
        if check["slot_state"] == "search_unavailable" and needed:
            retry.append(index)
            covered.update(needed)
    return retry


def pending_source_index(checks, covered):
    """One open item per URL across searches, with every originating topic."""
    pending = {}
    for check in checks:
        urls = check.get("unresolved_body_urls", check.get("material_urls", []))
        for url in urls:
            if url and url not in covered:
                pending.setdefault(url, set()).update(check.get("watch_topic_ids", []))
    return pending


def official_topic_probe(category, topics, hosts, title):
    """Use curated English terminology for foreign-language discovery only."""
    if not re.search(r"[ぁ-ヿ一-鿿]", title) or not hosts:
        return ""
    foreign = [h for h in hosts if not h.endswith(".jp")]
    if not foreign:
        return ""
    terms = []
    for topic in category.get("watch_topics", []):
        if topic.get("id") not in topics:
            continue
        for term in topic.get("terms", []):
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{2,48}", term) and term not in terms:
                terms.append(term)
    if not terms:
        return ""
    scope = " OR ".join("site:" + h for h in foreign)
    words = " OR ".join('"' + t + '"' for t in terms[:8])
    return f"({scope}) ({words}) when:3d"


def recovery_search_terms(category, issue_date, title):
    """Keep a named subject actually present in the headline in the same query."""
    query = event_probe_query(title)
    if issue_date < "2026-12-30" or not query:
        return query
    terms = sorted((t for t in category.get("identity_terms", []) if isinstance(t, str)
                    and len(t.strip()) >= 2), key=len, reverse=True)
    for term in terms:
        if re.fullmatch(r"[一-龯]{2}", term) and re.search(re.escape(term) + r"[一-龯]{2,}", title):
            continue
        pattern = r"(?<![a-zA-Z0-9])" + re.escape(term) + r"(?![a-zA-Z0-9])"
        if re.search(pattern, title, re.I):
            if re.search(pattern, query, re.I):
                return query
            return term + " " + query
    return query


def candidate_source_recovery_specs(category, issue_date, records, checks, *, alternate=False):
    if not lossless_fact_policy(issue_date):
        return []
    covered=body_resolution_index(records)
    pending = pending_source_index(checks, covered)
    wanted = set(pending)
    # Recovery results and redirects can introduce a qualifying lead without
    # preserving the first RSS result's material_urls membership.
    for record in records:
        title = record_public_title(record)
        if (record.get("observed") and record_evidence_depth(title, record) == "headline"
                and publication_evidence_record(category, issue_date, record)
                and discovery_record_is_relevant(category, issue_date, record)):
            wanted.update(str(record[key]) for key in ("url", "original_discovery_url")
                          if record.get(key))
    phase = "alternate-source:" if alternate else "source-recovery:"
    attempted = {str(url) for check in checks if str(check.get("query_id", "")).startswith(phase)
                 for url in check.get("source_recovery_original_urls", [])}
    wanted.difference_update(set(covered) | attempted)
    profiles=configured_official_depth_sources().get(str(category.get("label","")),{})
    by_title={}
    covered_titles={canonical_article_match_text(record_public_title(record)) for record in covered.values()}
    for record in records:
        urls={str(record.get("url","")),str(record.get("original_discovery_url",""))}
        if not urls & wanted:
            continue
        title=record_public_title(record)
        key=canonical_article_match_text(title)
        if not key or (alternate and key in covered_titles):
            continue
        by_title.setdefault(key,{"title":title,"topics":set(),"urls":set(),"publishers":set()})
        publisher=normalized_source_host(record.get("publisher_url") or record.get("url"))
        if publisher and publisher!="news.google.com":
            by_title[key]["publishers"].add(publisher)
        by_title[key]["topics"].update(str(topic) for topic in record.get("watch_topic_ids",[]) if topic in profiles)
        for url in urls & wanted:
            by_title[key]["topics"].update(t for t in pending.get(url, ()) if t in profiles)
        by_title[key]["urls"].update(urls & wanted)
    specs=[]
    reserved = {c.get("official_topic_probe") for c in checks}
    for key,group in sorted(by_title.items()):
        hosts=sorted({normalized_source_host(source.get("url")) for topic in group["topics"] for source in profiles.get(topic,[]) if normalized_source_host(source.get("url"))})
        if not hosts:
            # Horizon-only discovery still gets the registered official domains.
            hosts=sorted({normalized_source_host(source.get("url")) for sources in profiles.values() for source in sources if normalized_source_host(source.get("url"))})
        if not hosts and not alternate:
            continue
        topic_ids=sorted(group["topics"])
        query=recovery_search_terms(category, issue_date, group["title"])
        if not query:
            continue
        digest=hashlib.sha256(key.encode()).hexdigest()[:20]
        query_id = phase + digest
        prior = next((c for c in checks if c.get("query_id") == query_id), None)
        if prior is not None:
            # Preserve late aliases separately. They were never directly fetched by this search.
            if not alternate:
                field = "related_late_urls" if prior.get("allowed_hosts") == hosts else "scope_mismatch_urls"
                prior[field] = sorted(set(prior.get(field, [])) | group["urls"])
            continue
        locale={"hl":"ja","gl":"JP","ceid":"JP:ja"} if re.search(r"[\u3040-\u30ff\u3400-\u9fff]",group["title"]) else {"hl":"en","gl":"US","ceid":"US:en"}
        spec={"query_id":query_id,
            "purpose":"watch_topic" if topic_ids else "horizon","watch_topic_ids":topic_ids,
            "provider":"google_news_rss" if alternate else "bing_rss",
            "fallback_provider":"bing_rss" if alternate else "google_news_rss","channel":"web","locale":locale,
            "source_recovery_original_urls":sorted(group["urls"])}
        if alternate:
            spec.update(query="("+query+") when:3d",source_recovery_target_title=group["title"],source_recovery_excluded_hosts=sorted(group["publishers"]))
        else:
            spec.update(query="("+" OR ".join("site:"+host for host in hosts)+") ("+query+") when:3d",allowed_hosts=hosts)
            probe = official_topic_probe(category, topic_ids, hosts, group["title"])
            if probe and probe not in reserved:
                spec["official_topic_probe"] = probe
                reserved.add(probe)
        specs.append(spec)
    return specs


def coverage_tail_specs(category, issue_date, records, checks):
    """One bounded independent probe per unresolved topic, never proof of recovery."""
    if issue_date < "2026-12-15":
        return []
    topics = {t["id"]: t for t in category.get("watch_topics", []) if t.get("id")}
    profiles = configured_official_depth_sources().get(category["label"], {})
    covered = body_resolution_index(records)
    by_url = {r[k]: r for r in records for k in ("url","original_discovery_url") if r.get(k)}
    attempts = {c.get("query_id") for c in checks}
    queries = {c.get("query") for c in checks}
    gaps = {}
    for url, origins in pending_source_index(checks, covered).items():
        if url not in by_url:
            continue
        for tid in origins:
            if tid in topics:
                gaps.setdefault(tid, set()).add(url)
    specs = []
    for tid, urls in sorted(gaps.items()):
        qid = "coverage-tail:" + tid
        if qid in attempts:
            continue
        hosts = sorted({normalized_source_host(s.get("url")) for s in profiles.get(tid, [])
                        if normalized_source_host(s.get("url"))})
        terms = [t for t in topics[tid].get("terms", []) if t]
        identity = next(iter(category.get("identity_terms", [])), "")
        filing = next((m for u in sorted(urls) if (m := re.match(
            r"^Form\s+(4|3|5)\s+([A-Za-z0-9 .&'-]{2,75}):\s*([A-Za-z0-9 .&'-]{2,75})\s*\(",
            record_public_title(by_url[u]), re.I))), None)
        if filing:
            # Reporting owner and issuer can belong to different watch universes.
            hosts = ["sec.gov"]
            query = f'site:sec.gov/Archives/edgar/data "{filing[2].strip()}" "{filing[3].strip()}" when:3d'
        elif hosts and terms and identity:
            sites = " OR ".join("site:" + h for h in hosts)
            query = f'({sites}) "{identity}" ({" OR ".join(terms[:6])}) (announcement OR update OR release) when:3d'
        else:
            continue
        if query in queries:
            continue
        queries.add(query)
        specs.append(dict(query_id=qid, purpose="watch_topic", watch_topic_ids=[tid],
                          query=query, provider="bing_rss", channel="web", allowed_hosts=hosts,
                          coverage_gap_urls=sorted(urls)))
    return specs


def fetch_news(category: dict[str, Any], issue_date: str) -> dict[str, Any]:
    records_by_url: dict[str, dict[str, Any]] = {}
    observations = {} if lossless_fact_policy(issue_date) else None
    specs = discovery_queries(category, issue_date)
    results = execute_discovery_specs(category, issue_date, specs)
    failed_indices = discovery_gaps(specs, results, category.get("required_local_horizon_locales", []))
    if failed_indices:
        retries = execute_discovery_specs(category, issue_date, [specs[index] for index in failed_indices])
        recovered = {
            failed_indices[index]: (records, check)
            for index, records, check in retries if check["slot_state"] != "search_unavailable"
        }
        results = [(index, *recovered.get(index, (records, check))) for index, records, check in results]
    checks = merge_discovery_results(records_by_url, results)
    records = enrich_discovered_records(
        category, issue_date, list(records_by_url.values()), observations=observations
    )
    if lossless_fact_policy(issue_date):
        refresh_enriched_records(records_by_url,records)
        body_index=body_resolution_index(records)
        unresolved_topics={str(topic) for check in checks if any(url not in body_index for url in check.get("material_urls",[])) for topic in check.get("watch_topic_ids",[])}
        depth_specs=depth_recovery_queries(category,issue_date,records,unresolved_topics=unresolved_topics)
    else:
        depth_specs = depth_recovery_queries(category, issue_date, records)
    if depth_specs:
        checks.extend(
            merge_discovery_results(
                records_by_url,
                execute_discovery_specs(category, issue_date, depth_specs),
            )
        )
        records = enrich_discovered_records(
            category, issue_date, list(records_by_url.values()), observations=observations
        )
    if lossless_fact_policy(issue_date):
        refresh_enriched_records(records_by_url,records)
        # Preserve separate primary and independent-publisher recovery phases.
        # A related source is not a proof that the original URL was retrieved.
        started=monotonic()
        # One finite tail pass for leads first seen in the alternate search.
        # It can use unused time but never receives a new collection budget.
        for alternate,until in ((False,started+90),(True,started+180),(False,started+180)):
            if monotonic() >= until:
                continue
            recovery_specs=candidate_source_recovery_specs(category,issue_date,records,checks,alternate=alternate)
            if recovery_specs:
                checks.extend(merge_discovery_results(records_by_url,execute_discovery_specs(category,issue_date,recovery_specs,start_deadline=until)))
                records=enrich_discovered_records(category,issue_date,list(records_by_url.values()),start_deadline=until,observations=observations)
                refresh_enriched_records(records_by_url,records)
        # Never reactivate an exhausted budget or re-enrich every old failure.
        until = started + 180
        if monotonic() + 15 < until:
            tail = coverage_tail_specs(category, issue_date, records, checks)
            if tail:
                found = {}
                checks.extend(merge_discovery_results(found, execute_discovery_specs(
                    category, issue_date, tail, start_deadline=until)))
                existing = {r.get("url"):r for r in records}
                existing.update(records_by_url)
                known = set(existing)
                for u in known.intersection(found):
                    for field in ("discovery_query_ids","watch_topic_ids"):
                        existing[u][field] = list(dict.fromkeys(
                            [*existing[u].get(field, []), *found[u].get(field, [])]))
                fresh = [r for u, r in found.items() if u not in known]
                if fresh:
                    records.extend(enrich_discovered_records(category, issue_date, fresh,
                                   start_deadline=until, observations=observations))
                    records_by_url.update({r["url"]: r for r in fresh})
                    refresh_enriched_records(records_by_url, records)
    checks = finalize_discovery_checks(checks, records, issue_date=issue_date)
    traces = source_observation_rows(records_by_url, records, checks, observations)
    return {"records": records, "discovery_checks": checks, "source_observations": traces}


def source_observation_rows(records_by_url, records, checks, observations):
    if observations is None:
        return {}
    body_index = body_resolution_index(records)
    followups = {}
    for check in checks:
        query_id = str(check.get("query_id", ""))
        if query_id.startswith("source-recovery:"):
            kind = "official"
        elif query_id.startswith("alternate-source:"):
            kind = "alternate"
        else:
            continue
        # Empty results are distinct from an unavailable or unattempted search.
        status = check.get("slot_state")
        if status == "search_unavailable":
            outcome = ("deadline_before_search" if str(check.get("evidence_summary", "")).endswith(
                "source-recovery start budget exhausted; candidate remains unresolved") else "unavailable")
        elif check.get("body_resolved_candidate_count"):
            outcome = "related_result_with_usable_body"
        elif check.get("relevant_result_count"):
            outcome = "matching_result_without_confirmed_body"
        else:
            outcome = "no_matching_result"
        for url in check.get("scope_mismatch_urls", []):
            followups.setdefault(url, {}).setdefault(kind, "unverified_different_search_scope")
        for url in check.get("related_late_urls", []):
            followups.setdefault(url, {}).setdefault(kind, "prior_title_search_" + outcome)
        for url in check.get("source_recovery_original_urls", []):
            followups.setdefault(url, {})[kind] = outcome
    urls = observations.keys() | followups.keys() | {
        url for check in checks for url in check.get("unresolved_body_urls", [])
    }
    return {
        diagnostics.source_key(url): {
            "body_state": "usable" if url in body_index else "not_verified",
            "observations": observations.get(url, {}),
            "followup": {kind: followups.get(url, {}).get(kind, "not_recorded")
                         for kind in ("official", "alternate")},
            "resolved_source_key": diagnostics.source_key(str(records_by_url[url]["url"]))
                if url in body_index and url in records_by_url else None,
        }
        for url in sorted(urls)
    }


def category_contracts() -> list[dict[str, Any]]:
    return list(configured_category_contracts().values())


def collection_checked_at(issue_date: str) -> str:
    issue_day = date.fromisoformat(issue_date)
    now = datetime.now(JST)
    if issue_day > now.date():
        fail(f"issue date is in the future: {issue_date}")
    if issue_day < now.date():
        return datetime.combine(
            issue_day,
            datetime.max.time().replace(microsecond=0),
            tzinfo=JST,
        ).isoformat(timespec="seconds")
    return now.isoformat(timespec="seconds")


def field_report(record, issue_date):
    """Classify the publication channel separately from the platform owner."""
    if issue_date < "2026-12-31":
        return False
    for field in ("publisher_url", "resolved_url", "url"):
        url = record.get(field)
        if not url:
            continue
        host = normalized_source_host(url)
        path = urllib.parse.urlsplit(url).path.lower()
        if (set(host.split(".")) & {"community", "communities", "forum", "forums", "discuss"}
                or re.match(r"^/(?:community|forums?|discussions?)/", path)
                or any(host == domain or host.endswith("." + domain)
                       for domain in ("reddit.com", "news.ycombinator.com"))):
            return True
    label = str(record.get("label", "")).strip().casefold()
    return bool(re.search(r"(?:^|[. ])(?:community|forums?|discuss)(?:[. ]|$)", label))


def editorial_origin(record, issue_date):
    if field_report(record, issue_date):
        return {"source_class": "community_report",
                "source": "コミュニティ投稿（公式発表として扱わず、投稿者の観測と明記。全体への一般化は不可） " + str(record.get("label") or "")}
    return {"source": record.get("label"), "source_class": effective_source_class(record)}


def attributed_title(title, records, issue_date):
    tag = "【投稿情報】"
    if records and all(field_report(r, issue_date) for r in records) and not title.startswith(tag):
        return tag + title
    return title


def category_prompt(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    selected = editor_evidence_records(category, issue_date, records)
    required_facts_by_event = editor_required_source_facts(selected, issue_date)

    def build_payload() -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        events_by_id: dict[str, dict[str, Any]] = {}
        for evidence_id, record in selected:
            title = record_public_title(record)
            evidence_depth = record_evidence_depth(title, record)
            event_id = str(record.get("_editor_event_id") or evidence_id)
            required_fact_ids = {
                fact["id"]
                for fact in required_facts_by_event.get(event_id, [])
                if fact["evidence_id"] == evidence_id
            }
            event = events_by_id.get(event_id)
            if event is None:
                event = {
                    "id": event_id,
                    "previous_updates": record.get("_editor_previous_updates", []),
                    "evidence": [],
                    "_records": [],
                }
                events_by_id[event_id] = event
                events.append(event)
            event["_records"].append(record)
            article_fact_count = (
                len(editor_article_facts(record))
                if evidence_depth == "body"
                else 0
            )
            fact_inventory = (
                editor_source_fact_inventory(evidence_id, record, issue_date)
                if evidence_depth == "body"
                else []
            )
            event["evidence"].append(
                {
                    "id": evidence_id,
                    "watch_topic_ids": list(
                        dict.fromkeys(
                            str(value)
                            for value in record.get("watch_topic_ids", [])
                            if str(value)
                        )
                    ),
                    "date": record.get("published_date"),
                    **editorial_origin(record, issue_date),
                    "title": title,
                    "evidence_depth": evidence_depth,
                    "body": " ".join(
                        f"[{fact['id']}] {fact['text']}"
                        for fact in fact_inventory
                    ),
                    "required_fact_ids": [
                        fact["id"]
                        for fact in fact_inventory
                        if fact["id"] in required_fact_ids
                    ],
                    "article_fact_count": len(fact_inventory) if lossless_fact_policy(issue_date) else article_fact_count,
                    "source_fact_overflow_count": 0 if lossless_fact_policy(issue_date) else max(
                        0,
                        article_fact_count - len(fact_inventory),
                    ),
                }
            )
        issue_day = date.fromisoformat(issue_date)
        for event in events:
            event_records = event.pop("_records")
            previous_dates = {
                str(update.get("date"))
                for update in event.get("previous_updates", [])
                if re.fullmatch(
                    r"20\d{2}-\d{2}-\d{2}",
                    str(update.get("date", "")),
                )
            }
            explicit_dates = sorted(
                {
                    event_day.isoformat()
                    for record in event_records
                    for event_day in record_explicit_event_dates(record, issue_day)
                    if event_day <= issue_day
                }
            )
            known_dates = sorted(previous_dates | set(explicit_dates))
            event["novelty_context"] = {
                "known_since": known_dates[0] if known_dates else None,
                "explicit_event_dates": explicit_dates,
            }
        return {
            "category": category["label"],
            "allowed_watch_topic_ids": [
                str(topic["id"])
                for topic in category.get("watch_topics", [])
                if isinstance(topic, dict) and topic.get("id")
            ],
            "events": events,
        }

    return build_payload()


def valid_date(value: Any, issue_date: str) -> bool:
    try:
        parsed = date.fromisoformat(str(value))
        end = date.fromisoformat(issue_date)
    except ValueError:
        return False
    return end - timedelta(days=2) <= parsed <= end


def reader_facing_source_label(value: Any, url: str) -> str:
    label = compact_text(str(value or ""), 120)
    if re.search(r"[0-9A-Za-z\u3040-\u30ff\u3400-\u9fff]", label):
        return label
    hostname = urllib.parse.urlparse(url).hostname or ""
    return hostname.removeprefix("www.") or url


def sentence_parts(
    value: str,
    *,
    limit: int = 2400,
    split_latin_sentences: bool = True,
    protect_month_dates: bool = False,
) -> list[str]:
    parts: list[str] = []
    splitter = (
        r"(?<=[。！？!?])\s*|(?<=\.)\s+(?=[A-Z0-9“\"'])"
        if split_latin_sentences
        else r"(?<=[。！？!?])"
    )
    source = reader_facing_text(value, limit)
    if protect_month_dates:
        # Do not turn "Feb. 1" or "Nov. 30" into two different facts.
        source = re.sub(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.(?=\s+\d{1,2}\b)",lambda m:m[1]+"\ue000",source,flags=re.I)
    for part in re.split(splitter,source):
        text = part.replace("\ue000",".").strip()
        if text and not re.fullmatch(
            r"(?:ニュース|ファイナンス|MSN|web|オンライン)[。．.!！?？]*",
            text,
            flags=re.I,
        ):
            parts.append(
                text
                if text.endswith(("。", "．", ".", "！", "？", "!", "?"))
                else f"{text}。"
            )
    if not parts and value:
        text = reader_facing_text(value, min(limit, 700)).strip()
        if text:
            parts.append(text if text.endswith("。") else f"{text}。")
    return parts


def sources_from_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in records:
        url = str(record.get("url", ""))
        host = urllib.parse.urlparse(url).netloc.lower()
        title = record_public_title(record)
        if (
            (host == "news.google.com" or host.endswith(".news.google.com"))
            and record_evidence_depth(title, record) != "headline"
        ):
            continue
        if not url or url in seen:
            continue
        seen.add(url)
        sources.append(
            {
                "label": reader_facing_source_label(record.get("label"), url),
                "url": url,
                "source_role": str(
                    record.get("source_role", "independent_media_or_data")
                ),
                "channel": str(record.get("channel", "web")),
                "published_date": str(record.get("published_date", "")),
            }
        )
    return sources


def derived_watch_topic(
    category: dict[str, Any],
    records: list[dict[str, Any]],
    *texts: str,
) -> str:
    topics = [
        topic
        for topic in category.get("watch_topics", [])
        if isinstance(topic, dict) and topic.get("id")
    ]
    valid_topic_ids = {str(topic["id"]) for topic in topics}
    evidence_topics = [
        str(topic_id)
        for record in records
        for topic_id in record.get("watch_topic_ids", [])
        if str(topic_id) in valid_topic_ids
    ]
    if category.get("label") == "F1" and texts:
        title = texts[0]
        # Query hits are discovery metadata, not evidence of topical relevance.
        if "honda_aston_pu" in valid_topic_ids and F1_HONDA_ASTON_RE.search(title) and F1_PU_TECH_RE.search(title):
            return "honda_aston_pu"
        if "fia_regulation_development" in valid_topic_ids and F1_REG_TECH_RE.search(title):
            return "fia_regulation_development"
        if "race_schedule_results" in valid_topic_ids:
            return "race_schedule_results"
    # The specific strategic supply-chain event takes precedence over broad
    # macro terms when the actual headline establishes the subject.
    if AI_CONTROL_TOPIC in valid_topic_ids and texts and ai_control_material_title(texts[0]):
        return AI_CONTROL_TOPIC
    if evidence_topics:
        return min(
            valid_topic_ids,
            key=lambda topic_id: (
                -evidence_topics.count(topic_id),
                next(
                    index
                    for index, topic in enumerate(topics)
                    if str(topic["id"]) == topic_id
                ),
            ),
        )
    haystack = " ".join(texts).lower()
    ranked = [
        (
            sum(
                1
                for term in topic.get("terms", [])
                if str(term).strip() and str(term).lower() in haystack
            ),
            -index,
            str(topic["id"]),
        )
        for index, topic in enumerate(topics)
    ]
    return max(ranked, default=(0, 0, ""))[2]


ANALYSIS_INFERENCE_RE = re.compile(
    r"(?:示唆|兆し|可能性|とみられ|考えられ|整合|一方|反面|"
    r"suggest|indicat|signal|could|may\b)",
    re.I,
)


def analysis_publisher_host(record: dict[str, Any]) -> str:
    # Bloomberg's licensed TBS copy is the same reporting as the original.
    article = urllib.parse.urlsplit(str(record.get("url") or ""))
    if (normalized_source_host(record.get("url")) == "newsdig.tbs.co.jp"
            and article.path.startswith("/articles/withbloomberg/")):
        return "bloomberg.com"
    return normalized_source_host(record.get("publisher_url") or record.get("url"))


def normalize_analysis_block(
    raw: Any,
    records_by_id: dict[str, dict[str, Any]],
    *, issue_date: str = "",
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate optional multi-source analysis separately from confirmed facts."""
    if raw is None:
        return None, []
    if not isinstance(raw, dict):
        return None, ["analysis_shape"]
    inference = reader_facing_text(raw.get("inference", ""), 900)
    counterargument = reader_facing_text(raw.get("counterargument", ""), 700)
    uncertainty = reader_facing_text(raw.get("remaining_uncertainty", ""), 700)
    confidence = str(raw.get("confidence", ""))
    evidence_ids = list(
        dict.fromkeys(
            str(value)
            for value in raw.get("evidence_ids", [])
            if isinstance(value, str) and value
        )
    )
    unknown_ids = [value for value in evidence_ids if value not in records_by_id]
    records = [records_by_id[value] for value in evidence_ids if value in records_by_id]
    hosts = {host for record in records if (host := analysis_publisher_host(record))}
    reasons: list[str] = []
    if not inference or not counterargument or not uncertainty:
        reasons.append("analysis_layers_incomplete")
    if confidence not in {"high", "medium", "low"}:
        reasons.append("analysis_confidence")
    if unknown_ids:
        reasons.append("analysis_unknown_evidence_id")
    if len(evidence_ids) < 2 or len(hosts) < 2:
        reasons.append("analysis_requires_two_independent_sources")
    if records and any(
        record_evidence_depth(record_public_title(record), record) != "body"
        for record in records
    ):
        reasons.append("analysis_requires_body_evidence")
    if records and not any(not field_report(record, issue_date) and record_has_trusted_editor_source(record)
                           for record in records):
        reasons.append("analysis_requires_trusted_source")
    if inference and not ANALYSIS_INFERENCE_RE.search(inference):
        reasons.append("analysis_not_labeled_as_inference")
    if any(
        not reader_public_copy_ok(text, kind="summary")
        for text in (inference, counterargument, uncertainty)
        if text
    ):
        reasons.append("analysis_copy")
    analysis_text = " ".join((inference, counterargument, uncertainty))
    analysis_amounts, analysis_without_amounts = normalized_financial_amounts(
        analysis_text
    )
    evidence_text = " ".join(
        f"{record.get('title', '')} {record.get('excerpt') or record.get('evidence') or ''}"
        for record in records
    )
    evidence_amounts, evidence_without_amounts = normalized_financial_amounts(
        evidence_text
    )
    evidence_numbers = numeric_claims(evidence_without_amounts)
    if any(
        not numeric_claim_supported(number, evidence_numbers, approximate=True)
        for number in numeric_claims(analysis_without_amounts)
    ):
        reasons.append("analysis_unsupported_number")
    if any(
        not any(
            (currency == observed_currency or "UNSPECIFIED" in {currency, observed_currency})
            and abs(amount - observed_amount) <= max(1.0, abs(amount) * 1e-9)
            for observed_currency, observed_amount in evidence_amounts
        )
        for currency, amount in analysis_amounts
    ):
        reasons.append("analysis_unsupported_amount")
    if reasons:
        return None, list(dict.fromkeys(reasons))
    return (
        {
            "inference": inference,
            "counterargument": counterargument,
            "remaining_uncertainty": uncertainty,
            "confidence": confidence,
            "evidence_ids": evidence_ids,
            "source_urls": list(
                dict.fromkeys(str(record.get("url")) for record in records)
            ),
        },
        [],
    )


def measured_values(text):
    """Preserve rates, percentage points and power, including equivalent SI scales."""
    from decimal import Decimal
    text = unicodedata.normalize("NFKC", text)
    values = set()
    for m in re.finditer(
        r"(?<![\d.])(\d+(?:,\d{3})*(?:\.\d+)?)\s*"
        r"(percentage\s+points?\b|%ポイント|パーセントポイント|basis\s+points?\b|bps\b|"
        r"%|percent(?:age)?\b|パーセント|[kMGT]W(?![a-zA-Z時])|キロワット|メガワット|ギガワット|テラワット)",
        text, re.I,
    ):
        n = Decimal(m[1].replace(",", ""))
        unit = m[2].lower()
        if "point" in unit or "ポイント" in unit:
            values.add(("pp", n))
        elif unit.startswith("b"):
            values.add(("pp", n / 100))
        elif unit in {"%", "percent", "percentage", "パーセント"}:
            values.add(("rate", n))
        elif m[2] != "mW" and not text[m.end():].startswith(("時", "アワー")):
            prefix = unit[0]
            scale = dict(k=-3,m=0,g=3,t=6,キ=-3,メ=0,ギ=3,テ=6)
            values.add(("MW", n * Decimal(10) ** scale[prefix]))
    return values


def missing_measurements(required, points, *, counts=False):
    """A shared entity, date or citation alone cannot prove a quantity was conveyed."""
    missing = set()
    for fact in required:
        needed = measured_values(fact["text"])
        if counts:
            needed.update(count_claims(fact["text"]))
        if not needed:
            continue
        for text, evidence, refs, _ in points:
            if fact["evidence_id"] in evidence and (
                    fact["id"] in refs or source_fact_covered_by_summary(fact["text"], text)):
                needed.difference_update(measured_values(text))
                if counts and fact["id"] in refs:
                    needed.difference_update(count_claims(text))
        if needed:
            missing.add(fact["id"])
    return missing


def source_fact_covered_by_summary(source_fact: str, summary_point: str) -> bool:
    """Verify that a cited source-fact id is actually represented in the copy."""
    source_numbers = numeric_claims(source_fact)
    summary_numbers = numeric_claims(summary_point)
    if source_requires_japanese_translation(source_fact):
        source_anchors = {
            re.sub(r"[^a-z0-9]", "", value.casefold())
            for value in re.findall(r"[A-Za-z][A-Za-z0-9.+-]{1,}", source_fact)
            if value.casefold() not in {"ai", "the", "and", "for", "with", "from"}
        }
        summary_anchors = {
            re.sub(r"[^a-z0-9]", "", value.casefold())
            for value in re.findall(r"[A-Za-z][A-Za-z0-9.+-]{1,}", summary_point)
        }
        # Source sentences often contain publication times or other incidental
        # numbers beside the material claim.  Require one numeric bridge for a
        # translated numeric fact, not every number in the source sentence.
        # The opposite direction is still strict below:
        # summary_claims_supported_by_source_facts rejects every number added
        # by the summary unless it exists in the cited source facts.
        numeric_anchor = not source_numbers or any(
            numeric_claim_supported(number, summary_numbers, approximate=True)
            for number in source_numbers
        )
        return numeric_anchor and bool(source_anchors & summary_anchors)
    if state_contract.materially_same_fact(source_fact, summary_point):
        return True
    required_overlap = min(2, max(1, len(state_contract.content_terms(source_fact))))
    return state_contract.text_overlap(source_fact, summary_point) >= required_overlap


def normalize_supported_periods(summary: str, source: str) -> str | None:
    """Remove only month endpoints proven by an equivalent source period."""
    quarter_counts = {"two": 2, "three": 3, "four": 4, "2": 2, "3": 3, "4": 4}
    supported = {
        (match["year"], quarter_counts[match["count"].lower()] * 3)
        for match in re.finditer(
            r"\bfirst (?P<count>two|three|four|[234]) quarters of (?P<year>20[0-9]{2})\b",
            source, re.IGNORECASE,
        )
    }
    if not supported:
        return summary

    month_range = r"(?P<year>20[0-9]{2})年\s*(?P<start>[0-9]{1,2})月?\s*[～〜–-]\s*(?P<end>[0-9]{1,2})月"
    for match in re.finditer(month_range, summary):
        if (match["year"], int(match["end"])) not in supported or int(match["start"]) != 1:
            return None
    return re.sub(month_range, lambda match: f'{match["year"]}年', summary)


def summary_claims_supported_by_source_facts(
    summary_point: str,
    source_facts: list[dict[str, str]],
) -> bool:
    """Reject translated copy that adds a number or amount absent from its facts."""
    if not source_facts:
        return False
    source_text = " ".join(fact["text"] for fact in source_facts)
    source_amounts, source_without_amounts = normalized_financial_amounts(source_text)
    normalized_summary = normalize_supported_periods(summary_point, source_text)
    if normalized_summary is None:
        return False
    summary_amounts, summary_without_amounts = normalized_financial_amounts(
        normalized_summary
    )
    source_numbers = numeric_claims(source_without_amounts)
    summary_numbers = numeric_claims(summary_without_amounts)
    if normalized_summary != summary_point:
        # Allow only floating-point conversion noise for a normalized period.
        # Otherwise an unrelated near-match amount could pass the period bridge.
        if any(
            not any(
                abs(number - observed) <= max(1e-8, abs(observed) * 1e-12)
                for observed in source_numbers
            )
            for number in summary_numbers
        ):
            return False
    elif any(
        not numeric_claim_supported(number, source_numbers, approximate=True)
        for number in summary_numbers
    ):
        return False
    return not any(
        not any(
            (currency == observed_currency or "UNSPECIFIED" in {currency, observed_currency})
            and abs(amount - observed_amount) <= max(1.0, abs(amount) * 1e-9)
            for observed_currency, observed_amount in source_amounts
        )
        for currency, amount in summary_amounts
    )


def normalize_result(
    raw: dict[str, Any],
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
    *,
    require_source_fact_coverage: bool = False,
    evidence_entries=None,
) -> dict[str, Any]:
    valid_topic_order = [
        str(topic["id"])
        for topic in category.get("watch_topics", [])
        if isinstance(topic, dict)
    ]
    valid_topics = set(valid_topic_order)
    if evidence_entries is None:
        evidence_entries = editor_evidence_records(category, issue_date, records)
    records_by_id = dict(evidence_entries)
    publication_days = {
        eid: source_publication_day(record, date.fromisoformat(issue_date))
        for eid, record in evidence_entries
    } if issue_date >= TEMPORAL_SOURCE_V1_FROM else {}
    required_facts_by_event = editor_required_source_facts(evidence_entries, issue_date)
    # Classify only original source widgets. An editor cannot drop a required
    # claim by adding a navigation label to the summary. Keep packet IDs fixed.
    if issue_date >= "2026-12-12":
        for event_id, required in required_facts_by_event.items():
            required_facts_by_event[event_id] = [
                fact for fact in required if claim_boundaries.clean_navigation_point(issue_date, fact["text"])
            ]
    source_facts_by_id = {
        fact["id"]: {**fact, "evidence_id": evidence_id}
        for evidence_id, record in evidence_entries
        for fact in editor_source_fact_inventory(evidence_id, record, issue_date)
    }
    expected_event_ids = {
        str(record.get("_editor_event_id") or evidence_id)
        for evidence_id, record in evidence_entries
    }
    items: list[dict[str, Any]] = []
    rejected_items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    seen_clusters: set[str] = set()
    published_event_ids: set[str] = set()
    covered_source_fact_ids_by_event: dict[str, set[str]] = {}
    excluded_event_ids = {
        str(value.get("event_id"))
        for value in raw.get("excluded_events", [])
        if isinstance(value, dict)
        and str(value.get("event_id", "")) in expected_event_ids
    }
    unknown_excluded_event_ids = {
        str(value.get("event_id"))
        for value in raw.get("excluded_events", [])
        if isinstance(value, dict)
        and str(value.get("event_id", "")) not in expected_event_ids
    }
    for item in raw.get("items", []):
        if not isinstance(item, dict):
            continue
        title = compact_text(str(item.get("title", "")), 180)
        indexed_point_values: list[
            tuple[int, str, list[str], list[str], list[dict[str, str]]]
        ] = []
        seen_point_texts: set[str] = set()
        invalid_point_shape = False
        invalid_summary_points: list[dict[str, Any]] = []
        for index, raw_point in enumerate(item.get("summary_points", []), start=1):
            if not isinstance(raw_point, dict):
                invalid_summary_points.append({"point": index, "reason": "expected_object"})
                invalid_point_shape = True
                continue
            text = compact_text(str(raw_point.get("text", "")), 500)
            cleaned = claim_boundaries.clean_navigation_point(issue_date, text)
            if text and not cleaned:
                print(json.dumps({"phase": "navigation_feed_removed", "point": index,
                                  "event": item.get("event_id")}), file=sys.stderr)
                continue
            text = cleaned
            point_ids = list(
                dict.fromkeys(
                    str(value)
                    for value in raw_point.get("evidence_ids", [])
                    if isinstance(value, str) and value
                )
            )
            source_fact_ids = list(
                dict.fromkeys(
                    str(value)
                    for value in raw_point.get("source_fact_ids", [])
                    if isinstance(value, str) and value
                )
            )
            if (
                not text
                or not point_ids
                or (require_source_fact_coverage and not source_fact_ids)
            ):
                invalid_summary_points.append({
                    "point": index,
                    "text": text,
                    "reason": "missing_text_or_citations",
                })
                invalid_point_shape = True
                continue
            normalized_texts = state_contract.normalize_material_facts(title, [text])
            if not normalized_texts:
                invalid_summary_points.append({
                    "point": index,
                    "text": text,
                    "reason": "no_material_fact_after_normalization",
                })
                invalid_point_shape = True
                continue
            for normalized_text in normalized_texts:
                if normalized_text in seen_point_texts:
                    continue
                seen_point_texts.add(normalized_text)
                support_quotes = [
                    {
                        "evidence_id": evidence_id,
                        "quote": support_quote_from_record(
                            normalized_text,
                            records_by_id[evidence_id],
                        ),
                    }
                    for evidence_id in point_ids
                    if evidence_id in records_by_id
                ]
                indexed_point_values.append(
                    (index, normalized_text, point_ids, source_fact_ids, support_quotes)
                )
        unsupported_facts: list[str] = []
        unsupported_point_indexes: set[int] = set()
        directive_point_diagnostics: list[dict] = []
        exact_cited_source_facts: list[str] = []
        supported_point_values: list[
            tuple[str, list[str], list[str], list[dict[str, str]]]
        ] = []
        invalid_source_fact_ids: set[str] = set()
        uncovered_source_fact_ids: set[str] = set()
        covered_source_fact_ids: set[str] = set()
        for source_index, text, point_ids, source_fact_ids, support_quotes in indexed_point_values:
            if any(evidence_id not in records_by_id for evidence_id in point_ids):
                supported_point_values.append(
                    (text, point_ids, source_fact_ids, support_quotes)
                )
                continue
            for source_fact_id in source_fact_ids:
                source_fact = source_facts_by_id.get(source_fact_id)
                if (
                    source_fact is None
                    or source_fact["evidence_id"] not in point_ids
                ):
                    invalid_source_fact_ids.add(source_fact_id)
                    continue
                if not source_fact_covered_by_summary(source_fact["text"], text):
                    uncovered_source_fact_ids.add(source_fact_id)
                else:
                    covered_source_fact_ids.add(source_fact_id)
            cited_source_facts = [
                source_facts_by_id[source_fact_id]
                for source_fact_id in source_fact_ids
                if source_fact_id in source_facts_by_id
                and source_facts_by_id[source_fact_id]["evidence_id"] in point_ids
            ]
            if issue_date >= claim_boundaries.ACTIVATION_DATE:
                cited_texts = [entry["text"] for entry in cited_source_facts]
                exact_cited_source_facts.extend(cited_texts)
                issues = list(claim_boundaries.directive_defects(text, cited_texts))
                issues.extend(claim_boundaries.edition_copy_defects(issue_date, text))
                if issue_date >= "2026-12-31" and nonclaim_reason(text):
                    issues.append("navigation_not_context")
                if issue_date >= QUALIFIED_SUMMARY_FROM:
                    issues.extend(qualification_defects(text, cited_texts))
                    if re.search(r"外部サイト\s*【写真】|(?:【写真】[^【]{1,100}){2}", text):
                        issues.append("navigation_not_context")
                    if cited_texts and all(fragment_only(t) for t in cited_texts):
                        issues.append("fragment_only")
                    if unsupported_named_codes(text, cited_texts + [
                        record_public_title(records_by_id[eid]) for eid in point_ids
                    ]):
                        issues.append("uncorroborated_identifier")
                if issue_date >= TEMPORAL_SOURCE_V1_FROM and relative_calendar_conflict(text, [
                    (fact["text"], publication_days.get(fact["evidence_id"]))
                    for fact in cited_source_facts
                ], date.fromisoformat(issue_date)):
                    issues.append("relative_calendar_date_conflict")
                if issues:
                    directive_point_diagnostics.append({"point_index": source_index - 1, "codes": issues})
                    unsupported_facts.append(text)
                    unsupported_point_indexes.add(source_index - 1)
                    continue
            claims_supported = summary_claims_supported_by_source_facts(
                text, cited_source_facts
            )
            if claims_supported:
                # Exact source-fact ids are the semantic bridge for natural
                # Japanese translations.  Deterministic validation still owns
                # id existence, Evidence boundaries, and every numeric claim.
                covered_source_fact_ids.update(
                    source_fact["id"]
                    for source_fact in cited_source_facts
                    if source_requires_japanese_translation(source_fact["text"])
                )
            explicitly_supported = claims_supported and bool(
                covered_source_fact_ids
                & {source_fact["id"] for source_fact in cited_source_facts}
            )
            if fact_supported_by_records(
                text,
                [records_by_id[evidence_id] for evidence_id in point_ids],
            ) or explicitly_supported:
                supported_point_values.append(
                    (text, point_ids, source_fact_ids, support_quotes)
                )
            else:
                unsupported_facts.append(text)
                unsupported_point_indexes.add(source_index - 1)
        uncovered_source_fact_ids -= covered_source_fact_ids
        point_values = supported_point_values
        if unsupported_facts:
            print(
                json.dumps(
                    {
                        "phase": "unsupported_summary_points_rejected",
                        "category": category.get("label"),
                        "facts": unsupported_facts,
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        evidence_ids = list(
            dict.fromkeys(
                evidence_id
                for _, point_ids, _, _ in point_values
                for evidence_id in point_ids
            )
        )
        if invalid_point_shape:
            print(
                json.dumps(
                    {
                        "phase": "invalid_summary_points_rejected",
                        "category": category.get("label"),
                        "title": title,
                        "points": invalid_summary_points,
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        unknown_evidence_ids = [
            evidence_id
            for evidence_id in evidence_ids
            if evidence_id not in records_by_id
        ]
        source_records = [
            records_by_id[evidence_id]
            for evidence_id in evidence_ids
            if evidence_id in records_by_id
        ]
        title = attributed_title(title, source_records, issue_date)
        analysis, analysis_reasons = normalize_analysis_block(
            item.get("analysis"),
            records_by_id, issue_date=issue_date,
        )
        if analysis_reasons:
            print(
                json.dumps(
                    {
                        "phase": "analysis_not_published",
                        "category": category.get("label"),
                        "title": title,
                        "reasons": analysis_reasons,
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        analysis_evidence_ids = analysis.get("evidence_ids", []) if analysis else []
        evidence_ids = list(dict.fromkeys([*evidence_ids, *analysis_evidence_ids]))
        unknown_evidence_ids = [
            evidence_id
            for evidence_id in evidence_ids
            if evidence_id not in records_by_id
        ]
        source_records = [
            records_by_id[evidence_id]
            for evidence_id in evidence_ids
            if evidence_id in records_by_id
        ]
        sources = sources_from_records(source_records)
        item_event_id = compact_text(item.get("event_id", ""), 40)
        source_event_ids = {
            str(record.get("_editor_event_id"))
            for record in source_records
            if record.get("_editor_event_id")
        }
        available_event_ids = {
            str(record.get("_editor_event_id"))
            for record in records_by_id.values()
            if record.get("_editor_event_id")
        }
        topic = derived_watch_topic(
            category,
            source_records,
            title,
            *[text for text, _, _, _ in point_values],
        )
        point_texts = [text for text, _, _, _ in point_values]
        # The model-provided id-to-sentence mapping is useful grounding but is
        # not itself the completeness boundary.  Credit every required fact
        # that the accepted title or summary actually represents.  This avoids
        # rejecting a complete review merely because an id was attached to the
        # wrong point, while the event-wide missing-fact gate still rejects a
        # real omission.
        represented_texts = [title, *point_texts]
        covered_source_fact_ids.update(
            fact["id"]
            for fact in required_facts_by_event.get(item_event_id, [])
            if fact["evidence_id"] in evidence_ids
            and any(
                source_fact_covered_by_summary(fact["text"], represented)
                for represented in represented_texts
            )
        )
        # Keep sealed editions reproducible. New issues use the existing
        # missing-fact repair and full validation, without extra retry slots.
        if issue_date >= "2026-12-30":
            if issue_date >= "2026-12-31":
                covered_source_fact_ids.difference_update(missing_decision_context(
                    required_facts_by_event.get(item_event_id, []), point_values))
            covered_source_fact_ids.difference_update(missing_measurements(
                required_facts_by_event.get(item_event_id, []), point_values,
                counts=issue_date >= "2026-12-31"))
            for fact in required_facts_by_event.get(item_event_id, []):
                if (binding_conditions(fact["text"]) or measurement_transitions(fact["text"])) and not any(
                    fact["id"] in refs and fact["evidence_id"] in ids
                    and not qualification_defects(text, [fact["text"]])
                    for text, ids, refs, _ in point_values
                ):
                    covered_source_fact_ids.discard(fact["id"])
        facts = point_texts
        summary = " ".join(facts)
        invalid_support_quotes = [
            quote
            for _, point_ids, _, quotes in point_values
            for quote in quotes
            if quote["evidence_id"] not in point_ids
            or quote["evidence_id"] not in records_by_id
            or len(compact_text(quote["quote"], 320)) < 8
        ]
        missing_quote_ids = [
            evidence_id
            for _, point_ids, _, quotes in point_values
            for evidence_id in point_ids
            if evidence_id
            not in {str(quote.get("evidence_id")) for quote in quotes}
        ]
        factual_text = " ".join([summary, *facts])
        item_cluster = normalized_topic_key(title)
        topic_value = str(item.get("topic_value_class", ""))
        change_class = str(item.get("change_class", ""))
        source_dates = {
            str(record.get("published_date"))
            for record in source_records
            if record.get("published_date")
        }
        source_date = max(source_dates, default="")
        fact_source_urls = [
            {
                "fact": fact,
                "source_urls": [
                    str(records_by_id[evidence_id].get("url"))
                    for evidence_id in point_ids
                    if evidence_id in records_by_id
                ],
            }
            for fact, (_, point_ids, _, _) in zip(facts, point_values)
        ]
        category_label = str(category.get("label", ""))
        required_scope_diagnostics = claim_boundaries.required_reader_scope(
            category_label, issue_date, title,
            [(index - 1, point, ids) for index, point, ids, _, _ in indexed_point_values],
            records_by_id,
        )
        active_business_scope = category_label == "SoftBank" and issue_date >= business_scope.ACTIVATION_DATE
        softbank_points = [
            index - 1 for index, point, ids, _, _ in indexed_point_values
            if active_business_scope and business_scope.unrelated_point(
                title, point, [record_public_title(records_by_id[key]) for key in ids if key in records_by_id]
            )
        ]
        if active_business_scope and business_scope.preferred_topic(title) in valid_topics:
            topic = business_scope.preferred_topic(title)
        cited_refs = {ref for _, _, _, refs, _ in indexed_point_values for ref in refs}
        rejection_checks = [
            ("relative_calendar_headline_conflict", issue_date >= TEMPORAL_SOURCE_V1_FROM
             and relative_calendar_conflict(title, [
                 (fact["text"], publication_days.get(fact["evidence_id"]))
                 for fact in source_facts_by_id.values() if fact["evidence_id"] in evidence_ids
                 and fact["id"] in cited_refs
             ], date.fromisoformat(issue_date))),
            ("stale_source_dateline", issue_date >= TEMPORAL_SOURCE_V1_FROM and bool(source_records)
             and all((stamp := headline_dateline(str(record.get("title") or ""), str(record.get("excerpt") or ""), date.fromisoformat(issue_date))) is not None
                     and not valid_date(stamp.isoformat(), issue_date) for record in source_records)),
            ("edition_copy_conflict", bool(claim_boundaries.edition_copy_defects(issue_date, title))),
            ("official_appointment_identity_conflict", verified_honda_appointment_reader_conflict(
                category, issue_date, title, point_texts,
                (record for evidence_id, record in evidence_entries
                 if str(record.get("_editor_event_id") or evidence_id) == item_event_id))),
            ("softbank_parent_operator_mismatch", active_business_scope and business_scope.corporate_entity_mismatch(
                title, [record_public_title(record) for record in source_records])),
            (business_scope.SPORT, active_business_scope and bool(business_scope.source_reason(title, " ".join(facts)))),
            (business_scope.POINT, bool(softbank_points)),
            ("cited_subject_out_of_scope", not active_business_scope and issue_date >= claim_boundaries.ACTIVATION_DATE
             and claim_boundaries.scoped_entity_collision(
                 str(category.get("label", "")), title, point_texts,
                 [*(record_public_title(record) for record in source_records), *exact_cited_source_facts],
             )),
            ("unrelated_place_report", issue_date >= "2026-12-12" and category_label == "SpaceX"
             and claim_boundaries.unrelated_place_report(
                 title, point_texts, [record_public_title(r) for r in source_records] + exact_cited_source_facts, _FALCON_SPACE_EVENT)),
            ("spacex_aviation_name_collision", spacex_aviation_name_collision(
                category_label, title, [record_public_title(record) for record in source_records], issue_date,
                "\n".join(exact_cited_source_facts),
            )),
            ("reported_directive_claim_mismatch",
             bool(directive_point_diagnostics)),
            (claim_boundaries._SCOPE_REJECTION, bool(required_scope_diagnostics)),
            ("invalid_summary_point", invalid_point_shape),
            ("subject_collision_v2", issue_date >= EDITOR_SCOPE_POLICY_V2_FROM and known_subject_mismatch_v2(str(category.get("label", "")), title)),
            ("subject_collision_v3", not active_business_scope and issue_date >= EDITOR_SCOPE_POLICY_V3_FROM and known_subject_mismatch_v3(
                str(category.get("label", "")), title,
                " ".join(record_public_title(record) + " " + article_source_window(record) for record in source_records))),
            ("sports_person_only", roster_name_collision(category.get("label"), issue_date, title, summary)),
            ("subject_collision_v4", issue_date >= EDITOR_PUBLISHER_CHROME_V4_FROM and known_subject_mismatch_v4(
                str(category.get("label", "")), title,
                " ".join(record_public_title(record) + " " + article_source_window(record) for record in source_records))),
            ("reader_fact_contamination_v3", issue_date >= EDITOR_SCOPE_POLICY_V3_FROM and any(contaminated_reader_fact_v3(fact) for fact in facts)),
            ("pmi_headline_mismatch_v3", issue_date >= EDITOR_SCOPE_POLICY_V3_FROM and pmi_headline_mismatch_v3(title, facts)),
            ("historical_ipo_as_new", issue_date >= EDITOR_SCOPE_POLICY_V2_FROM and historical_ipo_headline_v2(title, [*facts, *(sentence for record in source_records for sentence in sentence_parts(article_source_window(record), limit=8000))], issue_date)),
            ("macro_subject_relevance", not macro_subject_relevant(
                str(category.get("label", "")), title, summary)
                and not (
                    category.get("label") == "アジア経済"
                    and ai_control_material_title(title)
                    and any(
                        ai_control_material_title(record_public_title(record))
                        and AI_CONTROL_REGION_RE.search(
                            record_public_title(record) + " " + article_source_window(record)[:1600])
                        for record in source_records
                    )
                )),
            ("f1_subject_or_importance", category.get("label") == "F1" and (not f1_subject_relevant(title, summary) or f1_minor_item(title, summary))),
            ("expired_plan_claim", any(expired_plan_claim(fact, issue_date) for fact in facts)),
            ("historical_announcement_as_new",
             historical_headline_with_mixed_updates(
                 title, facts, issue_date, source_facts=[
                     fact for record in source_records
                     for fact in sentence_parts(article_source_window(record), limit=8000)
                 ])),
            ("retrospective_without_current_evidence", retrospective_sources_only(source_records)),
            ("aggregate_example_as_new_event", issue_date >= "2027-01-01"
             and aggregate_report_example_as_new_event(title, source_records)),
            ("unsupported_summary_point", bool(unsupported_facts)),
            (
                "invalid_source_fact_id",
                require_source_fact_coverage and bool(invalid_source_fact_ids),
            ),
            ("missing_evidence_id", not evidence_ids),
            ("unknown_evidence_id", bool(unknown_evidence_ids)),
            (
                "insufficient_body_evidence",
                bool(source_records)
                and not any(
                    record_evidence_depth(record_public_title(record), record)
                    == "body"
                    for record in source_records
                ),
            ),
            ("unknown_topic", topic not in valid_topics),
            (
                "missing_event_id",
                bool(available_event_ids) and not item_event_id,
            ),
            (
                "unknown_event_id",
                bool(available_event_ids) and item_event_id not in available_event_ids,
            ),
            (
                "event_evidence_mismatch",
                bool(source_event_ids)
                and bool(item_event_id)
                and source_event_ids != {item_event_id},
            ),
            ("mixed_event_boundary", len(source_event_ids) > 1),
            ("empty_title", not title),
            ("title_copy", not reader_public_copy_ok(title, kind="title")),
            ("empty_summary", not facts),
            ("information_incomplete", item.get("information_complete") is not True),
            ("summary_copy", not reader_public_copy_ok(summary, kind="summary")),
            (
                "unsupported_title",
                (bool(source_records) and not fact_supported_by_records(title, source_records))
                or (issue_date >= QUALIFIED_SUMMARY_FROM
                    and bool(qualification_defects(title, exact_cited_source_facts, headline=True)))
                or (issue_date >= claim_boundaries.ACTIVATION_DATE
                    and claim_boundaries.directive_title_overbroad(title, exact_cited_source_facts)),
            ),
            (
                "summary_repetition",
                bool(state_contract.reader_summary_violations(title, summary)),
            ),
            (
                "category_identity",
                not (
                    category_identity_ok(
                        str(category.get("label", "")), title, factual_text
                    )
                    or any(
                        category_identity_ok(
                            str(category.get("label", "")),
                            f"{record.get('label', '')} {record_public_title(record)}",
                            "",
                        )
                        for record in source_records
                    )
                ),
            ),
            ("duplicate_title", title in seen_titles),
            (
                "insufficient_facts",
                not facts_add_information_beyond_title(title, facts)
                or (issue_date >= READER_DEPTH_FROM and headline_measurement_gap(title, facts)),
            ),
            (
                "generic_padding",
                any(not useful_fact(fact, str(category.get("label", ""))) for fact in facts),
            ),
            ("unsupported_quote", bool(invalid_support_quotes)),
            ("missing_support_quote", bool(missing_quote_ids)),
            ("missing_source", not sources),
            ("duplicate_cluster", cluster_seen(seen_clusters, item_cluster)),
            ("unknown_topic_value", topic_value not in ALLOWED_TOPIC_VALUES),
            (
                "unknown_change_class",
                change_class
                not in {"new_event", "material_update", "new_analysis_of_existing_fact"},
            ),
            ("invalid_source_date", not valid_date(source_date, issue_date)),
            (
                "unmapped_fact_source",
                any(not mapping["source_urls"] for mapping in fact_source_urls),
            ),
        ]
        rejection_reasons = [reason for reason, rejected in rejection_checks if rejected]
        if rejection_reasons:
            rejected_items.append(
                {
                    "event_id": item_event_id,
                    "title": title,
                    "reasons": rejection_reasons,
                    "unsupported_facts": unsupported_facts,
                    "unsupported_point_indexes": sorted(set(unsupported_point_indexes) | set(softbank_points)),
                    **({"directive_point_diagnostics": directive_point_diagnostics} if directive_point_diagnostics else {}),
                    **({"required_scope_diagnostics": required_scope_diagnostics} if required_scope_diagnostics else {}),
                    "invalid_summary_points": invalid_summary_points,
                    "invalid_source_fact_ids": sorted(invalid_source_fact_ids),
                    "uncovered_source_fact_ids": sorted(uncovered_source_fact_ids),
                }
            )
            print(
                json.dumps(
                    {
                        "phase": "normalized_item_rejected",
                        "category": category.get("label"),
                        "title": title,
                        "reasons": rejection_reasons,
                        "fact_count": len(facts),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            continue
        seen_titles.add(title)
        seen_clusters.add(item_cluster)
        if issue_date >= READER_DEPTH_FROM:
            # Only accepted items may contribute context. Never mix events,
            # different source rows or navigation material into a repair.
            inventory = [f for f in source_facts_by_id.values()
                         if f["evidence_id"] in evidence_ids
                         and str(records_by_id[f["evidence_id"]].get("_editor_event_id") or f["evidence_id"]) == item_event_id
                         and not ARTICLE_OPTIONAL_REQUIRED_FACT_RE.search(f["text"])
                         and not ARTICLE_REQUIRED_FACT_TAIL_RE.search(f["text"])
                         and not dated_prior_action(f["text"], issue_date)]
            gap = reader_missing_context(title, inventory, point_values)
            gaps = missing_reader_roles(title, inventory, point_values)
            if gap:
                gaps.add(gap)
            for missing_id in sorted(gaps):
                required = required_facts_by_event.setdefault(item_event_id, [])
                if not any(f["id"] == missing_id for f in required):
                    required.append(source_facts_by_id[missing_id])
                covered_source_fact_ids.discard(missing_id)
        published_event_ids.add(item_event_id)
        covered_source_fact_ids_by_event.setdefault(item_event_id, set()).update(
            covered_source_fact_ids
        )
        first_source = sources[0]
        items.append(
            {
                "event_id": item_event_id,
                "evidence_ids": evidence_ids,
                "watch_topic_id": topic,
                "title": title,
                "summary": summary,
                "source_published_date": source_date,
                "topic_value_class": topic_value,
                "priority_class": (
                    "top" if topic == AI_CONTROL_TOPIC else str(item.get("priority_class"))
                    if item.get("priority_class") in {"top", "priority", "standard"}
                    else "standard"
                ),
                "change_class": change_class,
                "slug": (
                    "auto-"
                    + hashlib.sha1(title.encode("utf-8")).hexdigest()[:12]
                    + f"-{issue_date}"
                ),
                "confirmed_facts": facts,
                "source_fact_ids": sorted(covered_source_fact_ids),
                "fact_sources": fact_source_urls,
                "analysis": analysis,
                "sources": sources,
                "observation_source_role": first_source["source_role"],
                "observation_channel": first_source["channel"],
            }
        )
    rejected_by_event: dict[str, list[dict[str, Any]]] = {}
    for rejected in rejected_items:
        event_id = str(rejected.get("event_id", ""))
        if event_id in expected_event_ids:
            rejected_by_event.setdefault(event_id, []).append(rejected)
    # A publish decision must never disappear merely because a deterministic
    # identity heuristic disagrees with the reviewed, source-bound event.  Keep
    # the rejection visible so only this event is corrected/reviewed.
    deterministic_wrong_category_ids: set[str] = set()
    conflicting_event_ids = sorted(published_event_ids & excluded_event_ids)
    accounted_event_ids = published_event_ids | excluded_event_ids
    missing_event_ids = sorted(expected_event_ids - accounted_event_ids)
    missing_source_fact_ids_by_event = {
        event_id: sorted(
            {fact["id"] for fact in required_facts_by_event.get(event_id, [])}
            - covered_source_fact_ids_by_event.get(event_id, set())
        )
        for event_id in sorted(published_event_ids)
        if {
            fact["id"] for fact in required_facts_by_event.get(event_id, [])
        }
        - covered_source_fact_ids_by_event.get(event_id, set())
    }
    return {
        "items": items,
        "coverage_complete": not (
            missing_event_ids
            or conflicting_event_ids
            or unknown_excluded_event_ids
            or (
                require_source_fact_coverage
                and missing_source_fact_ids_by_event
            )
        ),
        "missing_event_ids": missing_event_ids,
        "conflicting_event_ids": conflicting_event_ids,
        "unknown_excluded_event_ids": sorted(unknown_excluded_event_ids),
        "missing_source_fact_ids_by_event": missing_source_fact_ids_by_event,
        "deterministic_wrong_category_ids": sorted(
            deterministic_wrong_category_ids
        ),
        "expected_event_ids": sorted(expected_event_ids),
        "rejected_items": rejected_items,
    }


def collect_evidence(issue_date: str) -> dict[str, Any]:
    collection_started = monotonic()
    source_config = load_object(SOURCE_CONFIG)
    sources = source_config.get("categories")
    if not isinstance(sources, dict):
        fail("source config categories must be an object")
    contracts = category_contracts()
    try:
        evidence_contract.validate_source_configuration(
            load_object(COVERAGE_CONFIG),
            source_config,
        )
        # Generate every query once before starting network work so a missing
        # required locale fails fast instead of wasting a partial collection.
        for category in contracts:
            discovery_queries(category, issue_date)
    except (evidence_contract.EvidenceContractError, ValueError) as exc:
        fail(str(exc))
    flat_sources = [
        {**source, "category": category}
        for category, category_sources in sources.items()
        for source in category_sources
        if isinstance(source, dict)
    ]
    snapshots = RegisteredSourceSnapshots()
    from night_signal_media import collect as collect_public_media
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
        media_future = executor.submit(collect_public_media, flat_sources, issue_date, snapshots, sys.modules[__name__])
        news_futures = [
            executor.submit(fetch_news, category, issue_date)
            for category in contracts
        ]
        source_futures = [
            executor.submit(fetch_source, source, snapshots=snapshots)
            for source in flat_sources if not source.get("official_rss_article_prefix")
        ]
        rss_futures = [
            executor.submit(fetch_official_rss_articles, source, issue_date, snapshots=snapshots)
            for source in flat_sources
            if source.get("official_rss_article_prefix") and source.get("source_class") == "official"
        ]
        index_futures = [
            executor.submit(fetch_index_articles, source, issue_date, snapshots=snapshots)
            for source in flat_sources
            if source.get("article_path_prefix") and source.get("source_class") == "official"
        ]
        result_futures = [
            executor.submit(fetch_completed_results, source, issue_date, snapshots=snapshots)
            for source in flat_sources
            if source.get("result_team") and source.get("result_detail_host")
            and source.get("source_class") == "official"
        ]
        fetched = [future.result() for future in source_futures]
        fetched.extend(record for future in result_futures for record in future.result())
        fetched.extend(record for future in index_futures for record in future.result())
        fetched.extend(record for future in rss_futures for record in future.result())
        news_results = [future.result() for future in news_futures]
        media_rows, media_report = media_future.result()
        known = {(r["category"], r["url"]) for r in fetched}
        for row in media_rows:
            key = (row["category"], row["url"])
            if key not in known:
                fetched.append(row)
                known.add(key)
    records_by_category: dict[str, list[dict[str, Any]]] = {
        str(category["label"]): [] for category in contracts
    }
    discovery_checks_by_category: dict[str, list[dict[str, Any]]] = {
        str(category["label"]): [] for category in contracts
    }
    for record in fetched:
        label = str(record["category"])
        records_by_category[label].append(record)
    for category, news_result in zip(contracts, news_results):
        label = str(category["label"])
        known_urls = {str(record.get("url")) for record in records_by_category[label]}
        records_by_category[label].extend(
            record
            for record in news_result["records"]
            if record.get("observed") and str(record.get("url")) not in known_urls
        )
        discovery_checks_by_category[label] = news_result["discovery_checks"]

    checked_at = collection_checked_at(issue_date)
    bundle = evidence_contract.build_evidence_bundle(
        issue_date,
        checked_at,
        records_by_category,
        discovery_checks_by_category=discovery_checks_by_category,
        collection_mode="web_evidence_plus_review",
    )
    state_dir = STATE_ROOT / issue_date
    state_dir.mkdir(parents=True, exist_ok=True)
    evidence_path = state_dir / "evidence.json"
    evidence_contract.write_bundle(evidence_path, bundle)
    efficiency = {
        "issue_date": issue_date,
        "checked_at_jst": checked_at,
        "collection_elapsed_seconds": round(monotonic() - collection_started, 3),
        "registered_source_snapshot_metrics": snapshots.metrics(),
    }
    if lossless_fact_policy(issue_date):
        traces = {
            str(category["label"]): result.get("source_observations", {})
            for category, result in zip(contracts, news_results)
        }
        diagnostics.write(state_dir / "source_diagnostics.json", diagnostics.collection_report(
            issue_date, checked_at, evidence_contract.bundle_sha256(evidence_path), traces,
        ))
        diagnostics.write(state_dir / "collection_efficiency.json", {
            **efficiency, "public_media": media_report, "evidence_sha256": evidence_contract.bundle_sha256(evidence_path),
        })
    return {
        **efficiency,
        "categories": len(records_by_category),
        "source_checks": sum(
            len(entry["source_checks"])
            for entry in bundle["categories"].values()
        ),
        "discovery_checks": sum(
            len(entry["discovery_checks"])
            for entry in bundle["categories"].values()
        ),
        "records": sum(
            len(entry["records"])
            for entry in bundle["categories"].values()
        ),
        "coverage_proof": {
            "source_registry_version": source_config.get("version"),
            "source_registry_sha256": bundle["source_registry_contract"]["sha256"],
            "publisher_portfolio_version": bundle[
                "publisher_portfolio_contract"
            ]["portfolio_version"],
            "publisher_portfolio_sha256": bundle[
                "publisher_portfolio_contract"
            ]["sha256"],
            "required_official_scopes": sum(
                len(category.get("required_official_scopes", []))
                for category in contracts
            ),
            "required_local_horizons": sum(
                len(category.get("required_local_horizon_locales", []))
                for category in contracts
            ),
            "completed_local_horizon_queries": sum(
                1
                for entry in bundle["categories"].values()
                for check in entry["discovery_checks"]
                if str(check.get("query_id", "")).startswith(
                    "horizon:local-language:"
                )
            ),
            "local_horizon_relevant_results": sum(
                int(check.get("relevant_result_count", 0))
                for entry in bundle["categories"].values()
                for check in entry["discovery_checks"]
                if str(check.get("query_id", "")).startswith(
                    "horizon:local-language:"
                )
            ),
            "local_horizon_material_candidates": sum(
                int(check.get("material_candidate_count", 0))
                for entry in bundle["categories"].values()
                for check in entry["discovery_checks"]
                if str(check.get("query_id", "")).startswith(
                    "horizon:local-language:"
                )
            ),
            "local_horizon_resolved_candidates": sum(
                int(check.get("resolved_candidate_count", 0))
                for entry in bundle["categories"].values()
                for check in entry["discovery_checks"]
                if str(check.get("query_id", "")).startswith(
                    "horizon:local-language:"
                )
            ),
            "scoped_official_sources_configured": sum(
                bool(source.get("official_scope"))
                for category_sources in sources.values()
                for source in category_sources
                if isinstance(source, dict)
            ),
            "scoped_official_sources_observed": sum(
                check.get("slot_state") == "observed_live"
                and bool(
                    next(
                        (
                            source.get("official_scope")
                            for source in sources.get(label, [])
                            if isinstance(source, dict)
                            and source.get("url") == check.get("url")
                        ),
                        None,
                    )
                )
                for label, entry in bundle["categories"].items()
                for check in entry["source_checks"]
            ),
        },
        "evidence": str(evidence_path),
        "collection_mode": "web_evidence_plus_review",
    }


def check_exact_body_lookup():
    from unittest.mock import patch
    title = "OpenAI announces new research model"
    original = {"title": title, "url": "https://news.google.com/item",
                "publisher_url": "https://example.org", "article_body_policy": ARTICLE_BODY_POLICY_V2}
    def feed(path):
        return (f"<rss><item><title>{title}</title><link>https://example.org/{path}</link></item></rss>".encode(), "", "")
    for ready, count in ((True, 1), (False, 3)):
        responses = [None, {"full": ready}, {"full": True}]
        with patch.dict(globals(), {
                "article_search_queries": lambda *_: ["a","b","c"],
                "article_result_matches": lambda *_: True,
                "category_identity_ok": lambda *_: True,
                "candidate_matches_publisher": lambda *_: True,
                "actual_article_body": lambda x: x["full"]}), \
             patch(__name__+".request_bytes", side_effect=[feed("a"),feed("a"),feed("z")]) as search, \
             patch(__name__+".article_record_from_candidate", side_effect=responses) as fetch:
            result = enrich_discovered_record({"label":"OpenAI"}, original)
            assert result["full"] and search.call_count == count
            urls = [call.args[3] for call in fetch.call_args_list]
            assert len(urls) == len(set(urls)) == (2 if ready else 3)


def self_test() -> None:
    check_exact_body_lookup()
    horizons = [{"purpose": "horizon", "watch_topic_ids": [], "locale": {"id": lang}}
                for lang in ("en-US", "ko-KR", "ko-KR", "vi-VN")]
    outcomes = [(i, [], {"slot_state": "search_unavailable" if i else "checked"})
                for i in range(4)]
    assert discovery_gaps(horizons, outcomes, ["ko-KR", "vi-VN"]) == [1, 3]
    outcomes[2][2]["slot_state"] = "checked"
    assert discovery_gaps(horizons, outcomes, ["ko-KR"]) == []
    assert discovery_gaps(horizons, outcomes, ["vi-VN"]) == [3]

    aviation_release = "Falcon Technic Signs Agreement with Aviation Services Management at MEBAA 2026"
    aviation_card = "Falcon Technic、ASM Air向けチャレンジャー605改造とGogo HDX Wi-Fi設置契約を締結"
    assert spacex_aviation_name_collision("SpaceX", aviation_card, [aviation_release], "2026-12-11")
    assert spacex_aviation_name_collision("SpaceX", aviation_release, [aviation_release], "2026-12-11",
                                          "ASM selected Falcon Technic to modify its Challenger 605")
    aviation_search = "Falcon Technic to modify Challenger 605 and install Gogo HDX"
    assert spacex_aviation_name_collision("SpaceX", aviation_search, [aviation_search], "2026-12-11")
    assert spacex_aviation_name_collision("SpaceX", aviation_card + "（Starlink）", [aviation_release, "Unrelated SpaceX launches a Starlink mission"], "2026-12-11")
    assert spacex_aviation_name_collision("SpaceX", "Dassault Falcon 8X business jet maintenance", ["Dassault Falcon 8X business jet maintenance"], "2026-12-11")
    assert not spacex_aviation_name_collision("SpaceX", "Falcon 9が衛星を打ち上げ", ["Falcon 9 Launch"], "2026-12-11")
    assert not spacex_aviation_name_collision("SpaceX", "Falcon Technic、機内Starlink設置で契約", ["Falcon Technic signs contract to install Starlink on business jets"], "2026-12-11")
    assert not spacex_aviation_name_collision("SpaceX", aviation_card, [aviation_release], "2026-12-10")
    assert not spacex_aviation_name_collision("Honda", aviation_card, [aviation_release], "2026-12-11")
    assert known_subject_mismatch_v2("SpaceX", "FALCON署名方式の量子耐性が完全に証明され、NIST標準化への道が開かれる")
    assert known_subject_mismatch_v3("SpaceX","AWS re:InventでFalcon Cloud Securityのアップグレードを発表")
    assert not known_subject_mismatch_v3("SpaceX","SpaceXとCrowdStrikeがセキュリティ契約を締結")
    assert known_subject_mismatch_v3("Honda","Honda鈴鹿硬式野球部の選手・コーチの勇退を発表")
    assert not known_subject_mismatch_v3("Honda","Honda、インド生産初のEVを発売")
    assert known_subject_mismatch_v3("日本経済","ドイツ11月CPI速報値は前年比2.6％、予想を下回る")
    assert not known_subject_mismatch_v3("日本経済","ドイツCPI減速を受け円相場が上昇")
    assert known_subject_mismatch_v3("OpenAI","OpenAI、ChatGPT Healthを開始","TCL tablet bargain 恐竜ラボ")
    assert not known_subject_mismatch_v3("OpenAI","OpenAI、ChatGPT Healthを開始","OpenAI launches ChatGPT Health")
    assert contaminated_reader_fact_v3("Nov 29,2026 20:00 100,454 5 . Unrelated story Nov 24,2026 13:00 64,162 1 .")
    assert not contaminated_reader_fact_v3("米国企業の売上高はNov 29,2026時点で増加した")
    assert pmi_headline_mismatch_v3("中国製造業PMIが拡張圏へ回復、設備製造PMIは50.3",["中国の製造業PMIは11月に49.4となり、生産指数は50.5となった。"])
    assert not pmi_headline_mismatch_v3("中国製造業の生産指数が拡張圏へ回復",["中国の製造業PMIは11月に49.4となり、生産指数は50.5となった。"])
    assert not pmi_headline_mismatch_v3("中国製造業PMIが拡張圏へ回復",["中国製造業PMIは50.4となった。"])
    assert "Unrelated headline" not in clean_extracted_body_v2("Revenue rose 10%. Comments Leave a Reply. Unrelated headline")
    assert not known_subject_mismatch_v2("SpaceX", "Falcon 9が衛星を打ち上げ")
    assert known_subject_mismatch_v2("北米経済", "Transport Evolved Chicken and Garden Update: These Birds Are Fed Up Of Getting Cooped Up!")
    assert not known_subject_mismatch_v2("北米経済", "鳥インフルエンザで米国の鶏卵価格が上昇")
    assert known_subject_mismatch_v2("北米経済", "Fed up with drivers discarding their household trash and illegal dumping, expressway operators have announced the removal of trash bins")
    assert not known_subject_mismatch_v2("北米経済", "Fed warns of inflation from rising garbage collection costs")

    assert known_subject_mismatch_v2("日本経済", "日銀、学生向け金融教育コンテストの最優秀賞を発表")
    assert not known_subject_mismatch_v2("日本経済", "日銀、政策金利引き上げを決定")
    clean = clean_extracted_body_v2("SpaceX has pledged to use Nvidia processors. This Rare Signal Is Flashing Again. The company disclosed a contract. As the Lord Leads, Pray with Us… For wisdom for US officials.")
    assert "pledged" in clean and "disclosed a contract" in clean and "Flashing" not in clean and "For wisdom" not in clean
    assert "Login to comment" not in clean_extracted_body_v2("Article text. [Login to comment] This comment is not evidence.")
    aggregate_example_record = {
        "title": "10億ドル超のスタートアップ買収が過去最高ペース — SpaceX/Anysphereの600億ドル筆頭に、AIとバイオが2026年M&Aを席巻",
        "excerpt": "12月30日に集計記事を公開。2026年の買収件数は73件。単年最大案件はSpaceXによるAnysphereの600億ドル買収だ。",
    }
    assert aggregate_report_example_as_new_event(
        "SpaceX、AIコーディングツール「Cursor」を開発するAnysphereを600億ドルで買収",
        [aggregate_example_record])
    assert not aggregate_report_example_as_new_event(
        "2026年の大型スタートアップ買収件数が73件、総額3200億ドル超", [aggregate_example_record])
    assert not aggregate_report_example_as_new_event(
        "SpaceX、Anysphereを買収", [aggregate_example_record,
        {"title": "SpaceXがAnysphereの買収完了を発表", "excerpt": "買収完了を本日発表した。"}])
    assert not aggregate_report_example_as_new_event(
        "Honda、新工場の稼働開始を発表", [{"title": "Honda、新工場が稼働", "excerpt": "本日稼働を開始した。"}])
    assert aggregate_report_example_as_new_event(
        "Company A launches a new product", [
        {"title": "2026 annual industry trends and market trends",
         "excerpt": "For example, Company A launched a new product earlier in the year."}])
    assert not aggregate_report_example_as_new_event("Company A acquires B", [])
    assert historical_ipo_headline_v2("SpaceX、史上最大規模のIPOを実施し、約20%の株式を個人投資家に割り当て", ["The offering took place on June 11, 2026."], "2026-12-01")
    assert not historical_ipo_headline_v2("SpaceX、IPOの個人投資家への配分内訳が判明", ["The offering took place on June 11, 2026."], "2026-12-01")
    assert macro_subject_relevant("アジア経済", "オランダ首相がG20でトランプ大統領とMATCH法の対話を計画", "中国向け製造装置の規制")
    assert not macro_subject_relevant("アジア経済", "ASML、自社株買いを継続", "欧州株が上昇")
    mixed = [
        "GPT-6.2 AstraとSolは11月17日に公開された。",
        "11月26日に利用量の計算ミスを修正した。",
        "11月28日に別のプライバシー推論機能を発表した。",
    ]
    assert historical_headline_with_mixed_updates("OpenAI、GPT-6.2 AstraとSolを公開", mixed, "2026-11-29")
    assert not historical_headline_with_mixed_updates("OpenAI、GPT-6.2の利用枠を修正", mixed, "2026-11-29")
    assert not historical_headline_with_mixed_updates("OpenAI、GPT-6.2の性能を検証", mixed, "2026-11-29")
    assert historical_headline_with_mixed_updates("OpenAI、GPT-6.2 AstraとSolを公開", ["API料金を低減。"], "2026-11-29", source_facts=mixed)
    assert not historical_headline_with_mixed_updates("OpenAI、法人向けの新機能を発表", ["企業データを保護する新機能。"], "2026-11-29", source_facts=mixed)
    assert dated_prior_action(mixed[0], "2026-11-29")
    assert not dated_prior_action(mixed[1], "2026-11-29")
    assert not dated_prior_action("11月17日の公開以来、現在の利用件数は100万件に達した。", "2026-11-29")
    assert not dated_prior_action("2025年11月17日の統計を11月28日に公表した。", "2026-11-29")
    assert any("vision-leading" in q["query_id"] for q in discovery_queries(configured_category_contracts()["OpenAI"], "2026-11-29"))
    for label in ("日本経済", "アジア経済", "北米経済"):
        assert not macro_subject_relevant(label, "日本人女性初、8000メートル峰14座を制覇", "看護師。賃金や消費の関連記事")
        assert not macro_subject_relevant(label, "高配当株特集で介護士マン氏の配当生活のつくり方を紹介", "株式市場")
        assert not macro_subject_relevant(label, "ビッグマックで計算すると1ドル＝78円なのに、なぜ160円？ | ニュースな本", "為替")
    assert macro_subject_relevant("日本経済", "東京23区CPI2.9%上昇", "")
    assert macro_subject_relevant("日本経済", "日経平均株価、1211円高", "")
    assert macro_subject_relevant("日本経済", "iDeCo拠出額の上限引き上げ", "")
    assert macro_subject_relevant("日本経済", "食料品の消費税1％案の法案審議", "")
    assert macro_subject_relevant("日本経済", "中国からの輸入額が30兆円を突破", "")
    assert macro_subject_relevant("北米経済", "US payrolls rise", "")
    assert macro_subject_relevant("アジア経済", "BIS Issues Rule Addressing Remote Access to American Super Intelligence Technology", "The rule covers China.")
    assert not record_matches_macro_scope({"label": "日本経済"}, "日本人女性初、8000メートル峰14座を制覇", {"excerpt": "日本人の登山家・看護師。関連記事：雇用、消費、株式市場。"})
    assert not category_identity_ok("F1", "ホンダ、FIA道路安全指数で初の5スター評価を獲得", "Honda FIA")
    assert not category_identity_ok("F1", "マルク・マルケス、MotoGP引退を表明", "Fernando Alonso comments on retirement")
    assert not category_identity_ok("F1", "山越陽悠、F3チーム離脱", "FIA F3")
    assert not category_identity_ok("F1", "山越陽悠、2027年シーズンからファン・アメルスフォールト・レーシングを離脱", "FIA F3でポールポジションを獲得した。")
    assert not category_identity_ok("F1", "Honda unveils a new road car", "FIA Honda")
    assert not category_identity_ok("F1", "Ferrari unveils a new road car", "Ferrari")
    assert category_identity_ok("F1", "FIA issues technical directive", "F1 teams must comply with the new regulation.")
    assert f1_minor_item("FIA、Audiのピットレーン違反で罰金を科す", "500ユーロの罰金")
    assert not f1_minor_item("F1ピットレーン違反でグリッド降格", "グリッド降格")
    assert category_identity_ok("F1", "F1ウィリアムズ、予算超過で罰金と空力試験枠削減", "")
    assert category_identity_ok("F1", "F1カタールGP、予選でラッセルがポールポジション獲得", "")
    assert category_identity_ok("F1", "F2 champion signs F1 seat", "")
    f1_contract = configured_category_contracts()["F1"]
    assert derived_watch_topic(f1_contract, [{"watch_topic_ids": ["honda_aston_pu"]}], "アストンマーティン、アロンソのGP出場を確認") == "race_schedule_results"
    assert derived_watch_topic(f1_contract, [], "Honda・Aston Martinのパワーユニット開発") == "honda_aston_pu"
    assert derived_watch_topic(f1_contract, [], "F1のタイヤ使用ルール変更") == "fia_regulation_development"
    assert ai_control_material_title("ASML China servicing restrictions: Dutch PM opposes MATCH Act")
    assert ai_control_material_title("BIS issues rule addressing remote access to advanced semiconductors")
    assert ai_control_material_title("BIS Issues Rule Addressing Remote Access to American Super Intelligence Technology")
    assert not ai_control_material_title("GPU gaming benchmark")
    assert not ai_control_material_title("GPU repair service in China")
    assert category_identity_ok("アジア経済", "BIS Issues Rule Addressing Remote Access to American Super Intelligence Technology", "The rule covers companies headquartered in countries of concern.")
    assert not category_identity_ok("アジア経済", "US GPU launch", "A gaming card is launched in America.")
    assert explicitly_historical_announcement("OpenAIがGPTを公開", "高品質なモデルを提供。11月17日に公開された。", "2026-11-29")
    assert not explicitly_historical_announcement("OpenAIが新モデルを発表", "11月17日に旧モデルを公開した。11月28日に新モデルを発表した。", "2026-11-29")
    assert explicitly_historical_announcement(
        "OpenAI asks investors to avoid rivals",
        "OpenAI asked investors in October 2024 to avoid funding competitors.",
        "2026-11-29",
    )
    assert explicitly_historical_announcement(
        "OpenAIが新モデルを発表", "OpenAIは11月17日に新モデルを発表した。", "2026-11-29"
    )
    assert not explicitly_historical_announcement(
        "OpenAIが利用枠を修正", "11月17日に発表したモデルについて11月28日に修正した。", "2026-11-29"
    )
    assert not explicitly_historical_announcement(
        "OpenAIが新モデルを発表", "OpenAIは11月28日に新モデルを発表した。", "2026-11-29"
    )
    period_facts = [{
        "text": "Trade reached 116.41 billion yuan in the first three quarters of 2026.",
    }]
    assert summary_claims_supported_by_source_facts(
        "2026年1～9月の貿易額は1,164.1億元だった。", period_facts
    )
    for unsupported_period_claim in (
        "2026年1～8月の貿易額は1,164.1億元だった。",
        "2025年1～9月の貿易額は1,164.1億元だった。",
        "2026年1～9月の貿易額は1,165億元だった。",
        "2026年1～9月に9社が参加した。",
    ):
        assert not summary_claims_supported_by_source_facts(
            unsupported_period_claim, period_facts
        )
    original_urlopen = urllib.request.urlopen
    incomplete_calls = 0

    class IncompleteResponse:
        headers = {"Content-Type": "text/html; charset=utf-8"}

        def __enter__(self) -> IncompleteResponse:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def geturl(self) -> str:
            return "https://example.com/article"

        def read(self, _: int) -> bytes:
            nonlocal incomplete_calls
            incomplete_calls += 1
            partial = (
                b"<html><title>Recovered article</title><body>"
                + (b"material evidence " * incomplete_calls)
            )
            raise http.client.IncompleteRead(partial, 100)

    urllib.request.urlopen = lambda *_args, **_kwargs: IncompleteResponse()
    try:
        partial_raw, partial_type, partial_url = request_bytes(
            "https://example.com/article"
        )
    finally:
        urllib.request.urlopen = original_urlopen
    if (
        incomplete_calls != 2
        or partial_raw.count(b"material evidence") != 2
        or partial_type != "text/html; charset=utf-8"
        or partial_url != "https://example.com/article"
    ):
        fail("bounded partial HTTP recovery did not preserve the best response")

    if PUBLICATION_EVENT_RE.search("Emergency Alert Today"):
        fail("English event matching treated Emergency as a merger")
    if not PUBLICATION_EVENT_RE.search("SpaceX launches a new vehicle"):
        fail("English event matching lost a real launch")
    routine_category = {"label": "Honda"}
    if not record_is_low_importance_routine(
        routine_category,
        "Honda株のテクニカル分析、RSIから買い時を検討",
        {"excerpt": "株価チャートと目標株価を解説する。"},
        "2099-01-02",
    ):
        fail("routine investment commentary reached the Editor")
    if not record_is_low_importance_routine(
        routine_category,
        "Honda 2097年モデルの性能と価格",
        {"excerpt": "過去モデルの製品概要を紹介する。"},
        "2099-01-02",
    ):
        fail("stale product overview reached the Editor")
    if record_is_low_importance_routine(
        routine_category,
        "Hondaが新工場建設を決定、2097年計画を更新",
        {"excerpt": "投資額と稼働時期を正式決定した。"},
        "2099-01-02",
    ):
        fail("a realized material change was rejected as stale background")
    if not record_is_low_importance_routine(
        {"label": "SpaceX"},
        "STARSHIPが新アルバムを発売",
        {"excerpt": "ロックバンドが楽曲を公開した。"},
        "2099-01-02",
    ):
        fail("SpaceX entertainment-name collision reached the Editor")
    for title in ("グループ活動継続、STARSHIPと再契約", "メンバー全員がStarshipと再契約",
                  "Artists renew contracts with Starship Entertainment"):
        if not record_is_low_importance_routine({"label": "SpaceX"}, title, {}, "2099-01-02"):
            fail("agency or music contract passed as space industry news")
    if record_is_low_importance_routine({"label": "SpaceX"}, "SpaceXが衛星打ち上げを発表",
                                       {"excerpt": "芸能事務所が衛星を使った配信を計画。"}, "2099-01-02"):
        fail("concrete space context lost to an entertainment mention")
    if record_is_low_importance_routine(
        {"label": "SpaceX"},
        "SpaceXがStarshipの飛行試験を開始",
        {"excerpt": "大型ロケットを打ち上げ、軌道投入手順を確認した。"},
        "2099-01-02",
    ):
        fail("a SpaceX flight update was rejected as entertainment")
    macro_category = {"label": "日本経済"}
    if record_is_low_importance_routine(
        macro_category,
        "Example社、4〜6月期の四半期決算を発表",
        {"excerpt": "売上高と営業利益の実績を公表した。"},
        "2099-01-02",
    ):
        fail("an actual quarterly result was rejected as routine")
    for earnings_title in (
        "Example社、2098年12月期の通期決算を発表",
        "Example社、本決算を発表",
        "Example社、最終決算を発表",
    ):
        earnings_record = {
            "excerpt": "売上高、営業利益、最終利益の実績を公表した。"
        }
        if record_is_low_importance_routine(
            macro_category,
            earnings_title,
            earnings_record,
            "2099-01-02",
        ):
            fail(f"an actual annual or final result was rejected: {earnings_title}")
        if not record_title_has_material_change(
            macro_category,
            earnings_title,
            earnings_record,
        ):
            fail(f"an actual annual or final result lost materiality: {earnings_title}")
    if not record_is_low_importance_routine(
        macro_category,
        "Example社、四半期決算発表を控え今後の注目点",
        {"excerpt": "発表前に市場予想と注目点を整理した。"},
        "2099-01-02",
    ):
        fail("an earnings preview reached the Editor")
    if record_is_low_importance_routine(
        macro_category,
        "Example社、今期経常を30%上方修正",
        {"excerpt": "需要増を受けて通期業績予想を引き上げた。"},
        "2099-01-02",
    ):
        fail("a material earnings revision was rejected as routine")
    if not record_is_low_importance_routine(
        macro_category,
        "13時の日経平均は20円高",
        {"excerpt": "前場から小幅な値動きが続いた。"},
        "2099-01-02",
    ):
        fail("routine intraday market tick reached the Editor")
    if record_is_low_importance_routine(
        macro_category,
        "日経平均が急反発、一時1000円超高",
        {"excerpt": "半導体株主導で大幅に反発した。"},
        "2099-01-02",
    ):
        fail("a material market move was rejected as routine")
    wide_category = {
        "label": "CoverageTest",
        "axes": [{"id": "adjacent", "terms": ["axis-only-term"]}],
        "watch_topics": [
            {"id": f"topic-{index}", "terms": [f"term-{index}"], "event_classes": []}
            for index in range(9)
        ],
    }
    if "term-8" not in " ".join(news_queries(wide_category, "2099-01-01")):
        fail("discovery queries dropped later watch topics")
    discovery_specs = discovery_queries(wide_category, "2099-01-01")
    searched_topics = {
        topic
        for spec in discovery_specs
        if spec["purpose"] == "watch_topic"
        for topic in spec["watch_topic_ids"]
    }
    expected_topics = {topic["id"] for topic in wide_category["watch_topics"]}
    if searched_topics != expected_topics:
        fail("discovery queries did not map every watch topic")
    if not any(spec["purpose"] == "horizon" for spec in discovery_specs):
        fail("discovery queries omitted the adjacent-change horizon")
    discovered_channels = {str(spec.get("channel")) for spec in discovery_specs}
    if {"web", *INDEXED_CHANNEL_DOMAINS} - discovered_channels:
        fail("discovery queries omitted a required public information channel")
    web_locales = {
        str(spec.get("locale", {}).get("id"))
        for spec in discovery_specs
        if spec.get("channel") == "web" and isinstance(spec.get("locale"), dict)
    }
    if not {"ja-JP", "en-US"} <= web_locales:
        fail("discovery queries did not search both Japanese and English")
    missing_locale_category = {
        **wide_category,
        "required_local_horizon_locales": ["missing-locale"],
    }
    try:
        discovery_queries(missing_locale_category, "2099-01-01")
    except ValueError:
        pass
    else:
        fail("discovery configuration accepted a missing required local horizon")
    if discovery_identity_queries(
        {"label": "F1"},
        ["Formula Uno"],
        replace_with_extra=True,
    ) != ['"Formula Uno"']:
        fail("local-language horizon retained unrelated default identity terms")
    horizon_queries = " ".join(
        str(spec["query"])
        for spec in discovery_specs
        if spec["purpose"] == "horizon"
    )
    if "axis-only-term" not in horizon_queries:
        fail("discovery queries dropped an axis-only adjacent term")
    split_identity_specs = discovery_queries(
        {"label": "F1", "axes": [], "watch_topics": []},
        "2099-01-01",
    )
    split_identity_queries = " ".join(
        str(spec["query"]) for spec in split_identity_specs
    )
    if any(
        term not in split_identity_queries
        for term in category_identity_terms("F1")
    ):
        fail("bounded discovery queries dropped a later category identity")
    if not category_identity_ok(
        "F1",
        "Ferrari penalised for unsafe pit release involving Hamilton",
        "",
    ):
        fail("F1 competition entities failed the category identity boundary")
    indexed_queries = " ".join(
        str(spec["query"])
        for spec in split_identity_specs
        if spec.get("channel") in INDEXED_CHANNEL_DOMAINS
    )
    if any(term not in indexed_queries for term in DISCOVERY_CHANGE_TERMS):
        fail("indexed public-channel queries dropped a material change term")
    structured_fixture = (
        '<html><script type="application/ld+json">'
        '{"@type":"NewsArticle","headline":"Hondaが新計画を発表",'
        '"datePublished":"2099-01-02T10:00:00+09:00",'
        '"description":"Hondaは新計画の投資額と開始時期を公表した。対象地域、設備、'
        '量産工程、提携先の役割も示し、来年度から段階的に実行すると説明した。"}'
        "</script></html>"
    )
    structured = structured_article_text(structured_fixture)
    if not structured or "投資額" not in structured[1]:
        fail("structured article metadata was not extracted")
    if "2099-01-02T10:00:00" in structured[1]:
        fail("structured publication metadata leaked into article facts")
    short_metadata_fixture = (
        '<html><script type="application/ld+json">'
        '{"@type":"NewsArticle","headline":"YOASOBIが新MVを公開",'
        '"description":"YOASOBIが新しいMVを公開した。公開日は7月4日。"}'
        '</script><div id="entrybody"><p>新MVは短編小説を原作とし、3人の登場人物が'
        'それぞれの記憶と向き合う姿を描いた。ゲーム内コラボは7月21日まで開催され、'
        '全6種の限定スキンと楽曲を使ったダンス演出も提供される。</p></div></html>'
    )
    _, enriched_body = page_text(
        short_metadata_fixture.encode(),
        "text/html; charset=utf-8",
    )
    if "全6種の限定スキン" not in enriched_body:
        fail("short structured metadata was not supplemented by the article body")
    cross_domain_title = "A国首相とB国首相、経済安全保障分野での連携を強化"
    probe_terms = event_probe_terms(cross_domain_title)
    if "強化" in probe_terms or not {"a国首相", "b国首相"} <= set(probe_terms):
        fail("event probe did not preserve actors while removing generic actions")
    if article_candidate_score(
        cross_domain_title,
        "B国首相とA国首相が会談し、重要鉱物と半導体の協力を確認",
    ) <= article_candidate_score(
        cross_domain_title,
        "A国首相とB国首相が互いを愛称で呼んだ",
    ):
        fail("event enrichment preferred a side detail over the material event")
    cross_domain_category = {
        "label": "Test",
        "watch_topics": [
            {
                "id": "policy_change",
                "terms": ["政策", "安全保障"],
                "event_classes": ["decision_or_policy"],
            }
        ],
    }
    cross_domain_record = {
        "label": "Example News",
        "url": "https://example.com/cross-domain-event",
        "source_role": "independent_media_or_data",
        "channel": "web",
        "source_class": "discovered_media",
        "observed": True,
        "published_date": "2099-01-02",
        "title": cross_domain_title,
        "excerpt": (
            "両国は半導体、重要鉱物、通信基盤を優先分野とした。"
            "共同事業の工程と担当機関も公表した。"
        ),
    }
    if not publication_evidence_record(
        cross_domain_category,
        "2099-01-03",
        cross_domain_record,
    ):
        fail("a body-rich material event was lost because its action wording differed")
    headline_only_cross_domain = {
        **cross_domain_record,
        "excerpt": f"{cross_domain_title} Example News",
    }
    if enrichment_target_urls(
        cross_domain_category,
        "2099-01-03",
        [headline_only_cross_domain],
    ) != {headline_only_cross_domain["url"]}:
        fail("a material headline was not routed to evidence enrichment")
    clustered_headline = {
        **headline_only_cross_domain,
        "url": "https://example.com/cross-domain-event-copy",
    }
    if enrichment_target_urls(
        cross_domain_category,
        "2099-01-03",
        [headline_only_cross_domain, clustered_headline],
    ) != {headline_only_cross_domain["url"], clustered_headline["url"]}:
        fail("candidate clustering skipped a material URL before enrichment")
    if not article_result_matches(
        "OpenAI GPT-5.6シリーズを発表",
        "OpenAIのGPT-5.6シリーズを解説",
    ):
        fail("matching publisher article was not recognized")
    if article_result_matches(
        "OpenAI GPT-5.6シリーズを発表",
        "宇都宮ブレックスが新アリーナ計画を発表",
    ):
        fail("unrelated publisher article passed title matching")
    for original_title, wrong_page_title in (
        (
            "ホンダF1、ADUOで得た2回の権利をどう使う？",
            "Layer 2 solutions in blockchain",
        ),
        (
            "ドル円、161.47円までじり高 米雇用統計後の動き",
            "東京 - Wikipedia",
        ),
        (
            "全国12万本の消火栓標識でStarlink活用探る技術デモ",
            "Starlink - Wikipedia",
        ),
    ):
        if article_result_matches(original_title, wrong_page_title):
            fail("generic entity overlap passed discovered article title matching")
    unreadable_source_url = "https://www.example.com/item"
    cleaned_unreadable_source = sources_from_records(
        [
            {
                "label": "—",
                "url": unreadable_source_url,
                "observed": True,
            }
        ]
    )
    if cleaned_unreadable_source[0]["label"] != "example.com":
        fail("unreadable source label did not fall back to its hostname")
    music_category = {
        "label": "YOASOBI / 幾田りら",
        "watch_topics": [
            {
                "id": "music_release_chart_tieup",
                "terms": ["YOASOBI", "幾田りら", "チャート"],
                "event_classes": ["cultural_or_audience_signal"],
            }
        ],
    }
    sports_category = {
        "label": "F1",
        "allow_sports_results": True,
        "watch_topics": [],
    }
    routine_schedule_record = {
        "label": "Racing News",
        "url": "https://example.com/f1-race-schedule",
        "source_role": "independent_media_or_data",
        "channel": "web",
        "source_class": "discovered_media",
        "observed": True,
        "published_date": "2099-01-02",
        "title": "2099 F1 Belgian Grand Prix",
        "excerpt": (
            "The 2099 F1 Belgian Grand Prix timetable lists practice at 13:30, "
            "qualifying at 16:00, and the race at 15:00 local time."
        ),
    }
    if not record_is_routine_sports_schedule(
        sports_category,
        routine_schedule_record["title"],
        routine_schedule_record,
    ):
        fail("routine sports timetable was not recognized before editing")
    if publication_evidence_record(
        sports_category, "2099-01-03", routine_schedule_record
    ):
        fail("routine sports timetable reached the Editor")
    changed_schedule_record = {
        **routine_schedule_record,
        "url": "https://example.com/f1-race-postponed",
        "title": "F1 Belgian Grand Prix timetable postponed",
        "excerpt": (
            "The F1 Belgian Grand Prix timetable was postponed after a safety review; "
            "practice had been set for 13:30, qualifying for 16:00, and the race for 15:00."
        ),
    }
    if record_is_routine_sports_schedule(
        sports_category,
        changed_schedule_record["title"],
        changed_schedule_record,
    ):
        fail("material sports schedule change was treated as a routine timetable")
    if record_is_routine_sports_schedule(
        music_category,
        routine_schedule_record["title"],
        routine_schedule_record,
    ):
        fail("sports timetable filter leaked into a non-sports category")
    navigation_record = {
        "label": "Music chart index",
        "url": "https://example.com/charts/",
        "source_role": "independent_media_or_data",
        "channel": "web",
        "source_class": "specialist_media",
        "observed": True,
        "published_date": "2099-01-02",
        "title": "Music CHARTS",
        "excerpt": (
            "このページをスキップ 閉じる CHART INSIGHT MUSIC CHARTS "
            "GLOBAL BOOKS JAPAN WORLD NEWS SHOPPING CART もっと見る。"
            "YOASOBIや幾田りらに関する新曲やチャート変動の具体的事実は"
            "本文に記載されていない。"
        ),
    }
    if publication_evidence_record(music_category, "2099-01-03", navigation_record):
        fail("navigation index was treated as publication Evidence")
    navigation_prompt = category_prompt(
        music_category,
        "2099-01-03",
        [navigation_record],
    )
    if any(event["evidence"] for event in navigation_prompt["events"]):
        fail("navigation index reached the Editor prompt")
    no_update_record = {
        **navigation_record,
        "url": "https://example.com/music-daily",
        "title": "音楽チャートの6月30日更新",
        "excerpt": (
            "YOASOBIや幾田りらに関する新曲やチャート変動の具体的事実は"
            "本文に記載されていない。"
        ),
    }
    if publication_evidence_record(music_category, "2099-01-03", no_update_record):
        fail("a no-update statement was treated as an important update")
    openai_category = configured_category_contracts()["OpenAI"]
    generic_overview_record = {
        **navigation_record,
        "label": "OpenAI Guide",
        "url": "https://example.com/openai-overview",
        "source_class": "discovered_media",
        "title": "OpenAIの基本情報と提供サービス",
        "excerpt": (
            "OpenAIは人工知能研究会社であり、"
            "ChatGPTなどのサービスを提供している。"
        ),
    }
    if publication_evidence_record(
        openai_category,
        "2099-01-03",
        generic_overview_record,
    ):
        fail("a generic entity overview reached publication Evidence")
    ipo_investment_guide = {
        **generic_overview_record,
        "url": "https://example.com/how-to-invest-openai-ipo",
        "title": "OpenAI IPOへの参加方法と上場見通し",
        "excerpt": (
            "OpenAIは2098年12月8日にIPO申請を行った。"
            "プレIPOのセカンダリーマーケット、AIテーマ型ETF、"
            "IPO後の直接買い付けを解説する。"
        ),
    }
    if publication_evidence_record(
        openai_category,
        "2099-01-03",
        ipo_investment_guide,
    ):
        fail("an IPO investment guide reached publication Evidence")
    viewing_guide = {
        **generic_overview_record,
        "url": "https://example.com/how-to-watch-launch",
        "title": "SpaceX launch: how to watch live",
        "excerpt": "SpaceX will livestream its next launch; here is where to watch.",
    }
    if discovery_record_is_material(viewing_guide):
        fail("a viewing guide was treated as a material discovery event")
    headline_only_discovery = {
        **generic_overview_record,
        "label": "Top Gear Philippines",
        "publisher_url": "https://www.topgear.com.ph",
        "source_class": "discovered_media",
        "observed": True,
        "published_date": "2099-01-03",
        "title": "Is this a sign that we could soon get an S+ Shift-equipped Honda Civic?",
        "excerpt": (
            "Is this a sign that we could soon get an S+ Shift-equipped Honda Civic? "
            "Top Gear Philippines"
        ),
    }
    if discovery_record_is_material(headline_only_discovery):
        fail("headline-only RSS discovery was treated as material coverage")
    long_update = {
        **generic_overview_record,
        "title": "OpenAIが監査機能を提供開始",
        "excerpt": (
            "一般的な背景説明が続く。" * 120
            + "OpenAIは監査機能を提供開始し、対象を42社に拡大した。"
        ),
    }
    bounded_update = editor_source_text(long_update, 420)
    if "監査機能" not in bounded_update or "42社" not in bounded_update:
        fail("bounded Editor input lost a material sentence near the end")
    headline_record = {
        **navigation_record,
        "label": "音楽情報サイト",
        "url": "https://news.google.com/rss/articles/chart-update?oc=5",
        "publisher_url": "https://music.example.jp",
        "source_class": "discovered_media",
        "title": (
            "Billboard JAPAN Download Albums（1/2公開）、"
            "YOASOBI「THE BOOK for.」2週連続DLアルバム首位 "
            "長渕剛／NiziUが続く"
        ),
        "excerpt": (
            "Billboard JAPAN Download Albums（1/2公開）、"
            "YOASOBI「THE BOOK for.」2週連続DLアルバム首位 "
            "長渕剛／NiziUが続く 音楽情報サイト"
        ),
    }
    if record_evidence_depth(record_public_title(headline_record), headline_record) != "headline":
        fail("fact-rich discovery headline was not retained as headline Evidence")
    if not publication_evidence_record(
        music_category,
        "2099-01-03",
        headline_record,
    ):
        fail("fact-rich discovery headline was filtered before the Editor")
    headline_payload = category_prompt(
        music_category,
        "2099-01-03",
        [headline_record],
    )
    if headline_payload["events"][0]["evidence"][0].get("evidence_depth") != "headline":
        fail("Editor prompt lost headline Evidence depth")
    if headline_payload["events"][0]["evidence"][0].get("body"):
        fail("Editor prompt leaked unverified body text into headline Evidence")
    if not sources_from_records([headline_record]):
        fail("headline Evidence lost its clickable Google News source")
    headline_record["_editor_event_id"] = "g001"
    headline_normalized = normalize_result(
        {
            "items": [
                {
                    "information_complete": True,
                    "summary_points": [
                        {
                            "text": (
                                "1月2日公開のチャートで2週連続首位となり、"
                                "長渕剛／NiziUが続いた。"
                            ),
                            "evidence_ids": ["e001"],
                            "support_quotes": [
                                {
                                    "evidence_id": "e001",
                                    "quote": (
                                        "YOASOBI「THE BOOK for.」2週連続DLアルバム首位 "
                                        "長渕剛／NiziUが続く"
                                    ),
                                }
                            ],
                        }
                    ],
                    "watch_topic_id": "music_release_chart_tieup",
                    "event_id": "g001",
                    "title": "YOASOBI「THE BOOK for.」がDLアルバム首位を維持",
                    "topic_value_class": "cultural_or_audience_signal",
                    "priority_class": "standard",
                    "change_class": "material_update",
                }
            ],
            "excluded_events": [],
        },
        music_category,
        "2099-01-03",
        [headline_record],
    )
    if headline_normalized["coverage_complete"] or headline_normalized["items"]:
        fail("headline-only Evidence was allowed to become a public update")
    if not any(
        "insufficient_body_evidence" in rejection.get("reasons", [])
        for rejection in headline_normalized.get("rejected_items", [])
        if isinstance(rejection, dict)
    ):
        fail("headline-only rejection did not identify the missing body Evidence")
    undated_record = {
        **navigation_record,
        "url": "https://example.com/yoasobi-release",
        "published_date": None,
        "title": "YOASOBIが新曲を公開",
        "excerpt": "YOASOBIが新曲を公開し、配信を開始した。",
    }
    if publication_evidence_record(music_category, "2099-01-03", undated_record):
        fail("an undated source was allowed to invent the issue date")
    english_record = {
        **navigation_record,
        "url": "https://example.com/openai-release",
        "published_date": "2099-01-02",
        "title": "OpenAI launches a new security model",
        "excerpt": (
            "OpenAI announced the model on January 2. The release adds automated "
            "vulnerability triage for enterprise customers."
        ),
    }
    openai_category = {
        "label": "OpenAI",
        "watch_topics": [
            {
                "id": "product_release",
                "terms": ["OpenAI", "security model"],
                "event_classes": ["technical_or_product_shift"],
            }
        ],
    }
    if not publication_evidence_record(openai_category, "2099-01-03", english_record):
        fail("English primary Evidence was filtered before translation")
    topic_derivation_category = {
        "label": "OpenAI",
        "watch_topics": [
            {"id": "ipo_financing", "terms": ["IPO", "上場"]},
            {"id": "product_release", "terms": ["ChatGPT", "API"]},
        ],
    }
    if derived_watch_topic(
        topic_derivation_category,
        [{**english_record, "watch_topic_ids": []}],
        "ChatGPT広告への対応を開始",
    ) != "product_release":
        fail("horizon Evidence was not assigned to a deterministic watch topic")
    if not fact_supported_by_records(
        "OpenAIは企業向けに脆弱性の自動分類機能を追加した。",
        [english_record],
    ):
        fail("translated fact lost its English Evidence support")
    if fact_supported_by_records(
        "OpenAIは999社へ脆弱性の自動分類機能を提供した。",
        [english_record],
    ):
        fail("translated fact invented a number absent from English Evidence")
    chinese_record = {
        **english_record,
        "title": "中国新能源汽车出口量大幅增加",
        "excerpt": "中国新能源汽车出口量同比增长40%，海外市场需求持续扩大。",
    }
    if not fact_supported_by_records(
        "中国の新エネルギー車輸出は前年比40%増加し、海外需要も拡大した。",
        [chinese_record],
    ):
        fail("translated fact lost its Chinese Evidence support")
    if fact_supported_by_records(
        "中国の新エネルギー車輸出は前年比50%増加した。",
        [chinese_record],
    ):
        fail("translated fact invented a number absent from Chinese Evidence")
    korean_record = {
        **english_record,
        "title": "한국 반도체 기업이 신규 공장을 발표",
        "excerpt": "한국 반도체 기업은 부산에 신규 공장을 건설하고 2028년에 가동할 계획이다.",
    }
    if not fact_supported_by_records(
        "韓国の半導体企業は釜山に新工場を建設し、2028年の稼働を計画する。",
        [korean_record],
    ):
        fail("translated fact lost its Korean Evidence support")
    if fact_supported_by_records(
        "韓国の半導体企業は釜山に新工場を建設し、2029年の稼働を計画する。",
        [korean_record],
    ):
        fail("translated fact invented a number absent from Korean Evidence")
    localized_decimal_record = {
        **english_record,
        "title": "IMF nâng dự báo GDP Việt Nam năm 2026 lên 7,5%",
        "excerpt": "Dự báo tăng từ 7,1% thêm 0,4 điểm phần trăm.",
    }
    if not fact_supported_by_records(
        "IMFはベトナムの2026年GDP成長率予測を7.1%から0.4ポイント引き上げ、7.5%とした。",
        [localized_decimal_record],
    ):
        fail("localized decimal commas lost translated numeric support")
    if fact_supported_by_records(
        "IMFはベトナムの2026年GDP成長率予測を7.6%とした。",
        [localized_decimal_record],
    ):
        fail("localized decimal commas accepted a different number")
    if numeric_claims("7,5%と1,491,932件") != {7.5, 1491932.0}:
        fail("decimal-comma normalization altered a thousands separator")
    if numeric_claims("Rs 5.12 lakh") != numeric_claims("51万2000ルピー"):
        fail("Indian price did not match its Japanese rendering")
    if numeric_claims("2 crores and 4 lakhs") != {20000000.0, 400000.0}:
        fail("Indian scale words lost their place values")
    if numeric_claims("対象は103万3632台") != {1033632.0}:
        fail("Japanese vehicle count split at the ten-thousand unit")
    if numeric_claims("103万台、3632台") != {1030000.0, 3632.0}:
        fail("independent counts were incorrectly joined")
    article_with_links = {"title": "渡辺氏インタビュー", "excerpt": (
        "渡辺氏インタビュー 今季の技術開発と体制を振り返った。"
        "【関連リンク】安田氏が社長に就任へ。"
    )}
    window = article_source_window(article_with_links)
    if "技術開発" not in window or "安田氏" in window:
        fail("related-link text contaminated article-body evidence")
    score_feed = (
        '<a href="https://example.invalid/game?id=1&amp;tab=4">'
        '<span>HOME</span><strong>2026.11.18</strong>'
        '<span class="c-win">98</span> - 71'
        '<span class="p-stats__club"><img alt="対戦相手"></span></a>'
    )
    score_source = {
        "url": "https://team.example.invalid/stats/",
        "result_team": "テストチーム",
        "result_detail_host": "example.invalid",
    }
    score_records = parse_completed_score_cards(score_feed.encode(), score_source, "2026-11-20")
    if len(score_records) != 1 or "98対71で勝利" not in score_records[0]["excerpt"]:
        fail("official completed result was lost or its score changed")
    if not score_records[0]["url"].endswith("?id=1&tab=4"):
        fail("HTML-escaped query parameters corrupted the official result link")
    for wrong_score in ("69", "71"):
        if parse_completed_score_cards(score_feed.replace("98", wrong_score).encode(), score_source, "2026-11-20"):
            fail("inconsistent or tied data was recorded as an official win")
    if parse_completed_score_cards(score_feed.encode(), score_source, "2026-11-21"):
        fail("old completed result was reintroduced after the issue window")
    market_widget = "（了） 時事通信 最近見た銘柄 ヘッドライン マーケット指標"
    if not ARTICLE_REQUIRED_FACT_TAIL_RE.search(market_widget):
        fail("market widget after the article footer became required summary content")
    if ARTICLE_REQUIRED_FACT_TAIL_RE.search("外為市場のマーケット指標が上昇した。"):
        fail("market news body was mistaken for a market widget")
    short_year_record = {
        **english_record,
        "title": "世帯平均所得は25年調査で増加",
        "excerpt": (
            "厚生労働省が公表した2025年調査によると、24年の世帯平均所得は"
            "前年比7.3%増の575万2000円だった。額は94年のピークを下回る。"
        ),
    }
    if not fact_supported_by_records(
        "2024年の世帯平均所得は前年比7.3%増の575万2000円だった。",
        [short_year_record],
    ):
        fail("two-digit Japanese source years lost full-year fact support")
    if fact_supported_by_records(
        "2023年の世帯平均所得は前年比7.3%増の575万2000円だった。",
        [short_year_record],
    ):
        fail("two-digit Japanese source years supported a different year")
    bilingual_record = {
        **english_record,
        "title": "SpaceXがIPOを計画",
        "excerpt": "SpaceX is preparing for a potential $75 billion IPO.",
    }
    if not fact_supported_by_records(
        "SpaceXは約750億ドル規模のIPOを計画している。",
        [bilingual_record],
    ):
        fail("translated billion-to-億 amount lost source support")
    million_record = {
        **english_record,
        "title": "Bank of America provides OpenAI a $520 million credit line",
        "excerpt": "The bank provided OpenAI with a $520 million credit facility.",
    }
    if not fact_supported_by_records(
        "バンク・オブ・アメリカはOpenAIに5億2,000万ドルの信用枠を提供した。",
        [million_record],
    ):
        fail("translated million-to-億万 amount lost source support")
    if fact_supported_by_records(
        "バンク・オブ・アメリカはOpenAIに5億3,000万ドルの信用枠を提供した。",
        [million_record],
    ):
        fail("financial amount normalization accepted a different amount")
    yen_record = {
        **english_record,
        "title": "Honda raises operating profit outlook",
        "excerpt": "Honda raised its fiscal 2027 operating-profit forecast to 780 billion yen from 650 billion yen.",
    }
    if not fact_supported_by_records(
        "Hondaは2027年度の営業利益見通しを6,500億円から7,800億円へ引き上げた。",
        [yen_record],
    ):
        fail("translated English yen amounts lost source support")
    if fact_supported_by_records(
        "Hondaは2027年度の営業利益見通しを6,500億円から7,900億円へ引き上げた。",
        [yen_record],
    ):
        fail("English yen normalization accepted a different amount")
    plain_currency_record = {
        **english_record,
        "title": "America stopped selling new cars under $20,000",
        "excerpt": "Every new vehicle sold in the US now starts above $20,000.",
    }
    if not fact_supported_by_records(
        "米国では2万ドル未満の新車がなくなった。",
        [plain_currency_record],
    ):
        fail("plain dollar amount lost Japanese ten-thousand support")
    if fact_supported_by_records(
        "米国では2万1,000ドル未満の新車がなくなった。",
        [plain_currency_record],
    ):
        fail("plain currency normalization accepted a different amount")
    if normalized_financial_amounts("株価は68.95ドルだった。")[0] != [
        ("USD", 68.95)
    ]:
        fail("plain Japanese decimal currency amount was not normalized")
    population_record = {
        **english_record,
        "title": "Sichuan economy ranks sixth in China",
        "excerpt": (
            "Sichuan has the sixth-largest provincial economy in China "
            "and a population of more than 80 million."
        ),
    }
    if not fact_supported_by_records(
        "Sichuan（四川省）は人口8000万人超で、中国第6位の省経済規模を持つ。",
        [population_record],
    ):
        fail("non-financial English million quantity lost Japanese support")
    if not {4.3, 5.9}.issubset(numeric_claims("GDPは4．3％から5．9％へ上昇")):
        fail("full-width decimal points lost numeric support")
    if not {1.0, 44.361}.issubset(numeric_claims("首位タイムは1分44秒361")):
        fail("Japanese lap time lost source-compatible numeric support")
    fiscal_period_record = {
        **english_record,
        "title": "Ｓａｎｓａｎ、今期経常は125億～145億円、2.5円増配へ",
        "excerpt": "今期予想 2027.05 経常利益125億～145億円、年間配当5円。",
    }
    if not fact_supported_by_records(
        "Ｓａｎｓａｎ、2027年5月期に経常利益125億～145億円、配当を2.5円増配へ",
        [fiscal_period_record],
    ):
        fail("numeric period notation lost Japanese fiscal-year support")
    if fact_supported_by_records(
        "Ｓａｎｓａｎ、2028年5月期に経常利益125億～145億円、配当を2.5円増配へ",
        [fiscal_period_record],
    ):
        fail("numeric period notation accepted a different fiscal year")
    localized_count_record = {
        **english_record,
        "title": "Honda Pakistan offers Rs 200,000 off the HR-V VTI-S",
        "excerpt": (
            "Honda Pakistan launched a limited promotion with Rs 200,000 off "
            "the HR-V VTI-S and free registration."
        ),
    }
    if not fact_supported_by_records(
        "ホンダパキスタンはHR-V VTI-Sを20万ルピー割り引き、無料登録も付ける。",
        [localized_count_record],
    ):
        fail("Japanese ten-thousand notation lost source numeric support")
    if fact_supported_by_records(
        "ホンダパキスタンはHR-V VTI-Sを21万ルピー割り引く。",
        [localized_count_record],
    ):
        fail("Japanese ten-thousand notation accepted a different amount")
    rounded_count_record = {
        **english_record,
        "title": "Honda recalls 325,588 Odyssey minivans",
        "excerpt": "Honda recalled 325,588 Odyssey minivans over a rear-camera fault.",
    }
    if not fact_supported_by_records(
        "ホンダはオデッセイ約32万5千台を後方カメラ不具合でリコールした。",
        [rounded_count_record],
    ):
        fail("Explicitly approximate Japanese count lost rounded source support")
    if fact_supported_by_records(
        "ホンダはオデッセイ30万台を後方カメラ不具合でリコールした。",
        [rounded_count_record],
    ):
        fail("Exact Japanese count accepted a different source number")
    number_word_record = {
        **english_record,
        "title": "How an eight-year-old became Formula 1's tiniest team principal",
        "excerpt": "Eight-year-old George won the Formula 1 fan competition.",
    }
    if not fact_supported_by_records(
        "8歳のジョージがF1ファン向けコンテストで選出された。",
        [number_word_record],
    ):
        fail("English number word lost Japanese numeric support")
    if fact_supported_by_records(
        "9歳のジョージがF1ファン向けコンテストで選出された。",
        [number_word_record],
    ):
        fail("English number word accepted a different Japanese number")
    ordinal_record = {
        **english_record,
        "title": "Genesis leads at the fourth FIA WEC race weekend",
        "excerpt": "Genesis set the pace during the fourth race weekend.",
    }
    if not fact_supported_by_records(
        "ジェネシスがFIA WEC第4戦で先頭に立った。",
        [ordinal_record],
    ):
        fail("English ordinal lost Japanese numeric support")
    if fact_supported_by_records(
        "ジェネシスがFIA WEC第5戦で先頭に立った。",
        [ordinal_record],
    ):
        fail("English ordinal accepted a different Japanese number")
    _, parsed_body = page_text(
        (
            "<html><head><title>Example</title></head><body>"
            "<nav>HOME MENU NEWS SHOPPING CART</nav>"
            "<article>YOASOBIが新曲を6月30日に発売した。</article>"
            "</body></html>"
        ).encode(),
        "text/html; charset=utf-8",
    )
    if "SHOPPING CART" in parsed_body or "新曲を6月30日に発売" not in parsed_body:
        fail("HTML extraction did not separate navigation from article text")
    _, cp51932_body = page_text(
        (
            "<html><head><title>文字コード検証</title></head><body>"
            "<article>ホンダが新技術の提供条件を公表した。</article>"
            "</body></html>"
        ).encode("euc_jp"),
        "text/html; charset=cp51932",
    )
    if "ホンダが新技術の提供条件を公表" not in cp51932_body:
        fail("cp51932 publisher response was not decoded as Japanese EUC")
    unknown_charset_text = decode_http_text(
        "OpenAIが新機能を公表した。".encode("utf-8"),
        'text/plain; charset="x-unknown-publisher-codec"',
    )
    if "OpenAIが新機能を公表" not in unknown_charset_text:
        fail("unknown publisher charset did not use a safe text fallback")
    corrupted_visual_record = {
        **english_record,
        "title": "Previewing a next-generation model",
        "excerpt": (
            "Title: Previewing a next-generation model URL Source: http://example.com "
            "Markdown Content: Skip to main content Research Products Business "
            + "0 . 5 6 . 55 0 . " * 180
        ),
    }
    if record_has_material_body(
        corrupted_visual_record["title"], corrupted_visual_record
    ):
        fail("numeric rendering noise was accepted as a material article body")
    metadata_only_record = {
        **english_record,
        "title": "Publishers seek sanctions over OpenAI evidence dispute",
        "excerpt": (
            "Title: Publishers seek sanctions over OpenAI evidence dispute "
            "URL Source: http:// Published Time: 2099-01-02 "
            "Warning: This page may not yet be fully loaded. Markdown Content:"
        ),
    }
    if record_has_material_body(
        metadata_only_record["title"], metadata_only_record
    ):
        fail("extraction metadata was accepted as a material article body")
    newsletter_shell_record = {
        **english_record,
        "title": "OpenAI CFO proposes useful intelligence per dollar metric",
        "excerpt": (
            "OpenAI CFO proposes useful intelligence per dollar metric. "
            "Sign up for our newsletter. Accept all cookies. Subscribe to read "
            "more. Privacy policy. Already a subscriber? Log in."
        ),
    }
    if record_has_material_body(
        newsletter_shell_record["title"], newsletter_shell_record
    ):
        fail("headline plus newsletter shell was accepted as article body")
    rich_article_record = {
        **english_record,
        "title": "Thinking MachinesがAIモデルInklingを公開",
        "excerpt": (
            "印刷機能のご利用には会員登録が必要です。ログイン。トップページ。"
            "AI・生成AI | タグをもっとみる "
            "Thinking Machinesは2099年1月2日、AIモデルInklingを公開した。"
            "Apache 2.0でHugging Faceから重みを提供する。"
            "テキスト、画像、音声、動画の45兆トークンで事前学習した。"
            "MoE方式で総9750億、推論時は410億パラメータを使う。"
            "最大100万トークンのコンテキストを備える。"
            "軽量版Inkling-Smallは総2760億、稼働120億である。"
            "Tinkerで独自データによる微調整に対応する。"
            "TogetherAI、Fireworks、Databricks、NVIDIA NIM、Unslothと連携する。"
            "人間の判断を拡張するAIを企業ミッションとして掲げている。"
            "AI・生成AIのおすすめコンテンツ OpenAIの関連記事を読む。"
        ),
    }
    rich_article_facts = editor_article_facts(rich_article_record)
    rich_article_text = " ".join(rich_article_facts)
    for anchor in (
        "Apache 2.0",
        "45兆トークン",
        "9750億",
        "410億",
        "100万トークン",
        "Inkling-Small",
        "Tinker",
        "NVIDIA NIM",
        "Unsloth",
    ):
        if anchor not in rich_article_text:
            fail(f"article fact inventory omitted a material source fact: {anchor}")
    if any(
        marker in rich_article_text
        for marker in ("会員登録", "おすすめコンテンツ", "企業ミッション")
    ):
        fail("article fact inventory retained page chrome or generic padding")
    salary_record = {
        **english_record,
        "title": "OpenAI hires an applied AI banking specialist",
        "excerpt": (
            "OpenAI is hiring an applied AI banking specialist in San Francisco. "
            "The role pays $185,000-$205,000 plus equity and requires at least "
            "two years of live transaction experience."
        ),
    }
    if not fact_supported_by_records(
        "基本給は18万5,000～20万5,000ドルで、株式報酬も付く。",
        [salary_record],
    ):
        fail("localized Japanese currency range lost valid source support")
    if fact_supported_by_records(
        "基本給は18万5,000～21万5,000ドルで、株式報酬も付く。",
        [salary_record],
    ):
        fail("localized Japanese currency range accepted a different amount")
    multi_source_records = [
        {
            **english_record,
            "label": "Official",
            "source_class": "official",
            "source_role": "primary_or_official",
            "url": "https://official.example/event",
            "publisher_url": "https://official.example/",
            "title": "OpenAI launches a new security model",
        },
        {
            **english_record,
            "label": "Security Specialist",
            "source_class": "specialist_media",
            "url": "https://specialist.example/event-analysis",
            "publisher_url": "https://specialist.example/",
            "title": "OpenAI launches a new security model",
            "excerpt": (
                "OpenAI launched the security model for enterprise customers. "
                "Independent testing found faster vulnerability triage and "
                "documented the deployment conditions."
            ),
        },
    ]
    retained_sources = select_clustered_evidence(openai_category, multi_source_records)
    if len(retained_sources) != 2:
        fail("event clustering discarded a distinct official or specialist source")
    analysis_fixture = {
        "inference": (
            "公式発表と専門媒体の検証結果は、企業向け脆弱性対応の"
            "自動化が実運用へ進む兆しを示唆する。"
        ),
        "counterargument": (
            "単一製品の導入結果だけでは市場全体への波及を確認できない。"
        ),
        "remaining_uncertainty": (
            "他社環境での再現性と長期運用時の誤検知率は未確認である。"
        ),
        "confidence": "medium",
        "evidence_ids": ["e001", "e002"],
    }
    normalized_analysis, analysis_errors = normalize_analysis_block(
        analysis_fixture,
        {"e001": multi_source_records[0], "e002": multi_source_records[1]},
    )
    if analysis_errors or not normalized_analysis:
        fail("valid multi-source analysis did not pass the separate analysis contract")
    _, thin_analysis_errors = normalize_analysis_block(
        {**analysis_fixture, "evidence_ids": ["e001"]},
        {"e001": multi_source_records[0]},
    )
    if "analysis_requires_two_independent_sources" not in thin_analysis_errors:
        fail("single-source text was accepted as multi-source analysis")
    category = {
        "label": "Test",
        "watch_topics": [
            {"id": "topic", "terms": [], "event_classes": []},
        ],
    }
    records = [
        {
            "label": "Official",
            "url": "https://example.com/item",
            "source_role": "primary_or_official",
            "channel": "web",
            "observed": True,
            "published_date": "2099-01-02",
            "title": "OpenAIが開発者向け機能を更新",
            "excerpt": (
                "OpenAIは開発者向け機能を更新し、対象機能と提供条件を公表した。"
                "既存サービスからの移行手順と利用開始日も示した。"
            ),
            "evidence": "verified",
            "_editor_event_id": "g001",
        }
    ]
    facts = [
        "更新対象となる機能と提供条件が公表された。",
        "既存サービスからの移行手順と利用開始日が示された。",
    ]
    raw = {
        "items": [
            {
                "watch_topic_id": "topic",
                "event_id": "g001",
                "title": "OpenAIが開発者向け機能を更新",
                "topic_value_class": "decision_or_policy",
                "priority_class": "priority",
                "change_class": "material_update",
                "information_complete": True,
                "summary_points": [
                    {
                        "text": fact,
                        "evidence_ids": ["e001"],
                        "support_quotes": [
                            {"evidence_id": "e001", "quote": records[0]["excerpt"]}
                        ],
                    }
                    for fact in facts
                ],
            }
        ]
    }
    normalized = normalize_result(raw, category, "2099-01-03", records)
    if len(normalized["items"]) != 1 or not normalized["coverage_complete"]:
        fail("canonical normalization lost a valid evidence-backed summary")
    strict_raw = json.loads(json.dumps(raw, ensure_ascii=False))
    required_fixture_facts = editor_required_source_facts(
        editor_evidence_records(category, "2099-01-03", records)
    )["g001"]
    if len(required_fixture_facts) != 2:
        fail("source fact inventory did not preserve both fixture facts")
    for point, source_fact in zip(
        strict_raw["items"][0]["summary_points"],
        required_fixture_facts,
    ):
        point["source_fact_ids"] = [source_fact["id"]]
    strict_normalized = normalize_result(
        strict_raw,
        category,
        "2099-01-03",
        records,
        require_source_fact_coverage=True,
    )
    if len(strict_normalized["items"]) != 1 or not strict_normalized["coverage_complete"]:
        fail("source-to-summary fact recall rejected complete coverage")
    translated_source_facts = [
        {
            "id": "e001:f01",
            "text": (
                "The 3-trillion-parameter model is scheduled for release on July 27."
            ),
            "evidence_id": "e001",
        }
    ]
    if not summary_claims_supported_by_source_facts(
        "3兆パラメータのモデルは7月27日に公開予定だ。",
        translated_source_facts,
    ):
        fail("translated source-fact validation rejected supported numbers")
    if summary_claims_supported_by_source_facts(
        "4兆パラメータのモデルは7月27日に公開予定だ。",
        translated_source_facts,
    ):
        fail("translated source-fact validation accepted an invented number")
    misassigned_fact_raw = json.loads(json.dumps(strict_raw, ensure_ascii=False))
    misassigned_fact_raw["items"][0]["summary_points"][0]["source_fact_ids"] = [
        required_fixture_facts[1]["id"]
    ]
    misassigned_fact_raw["items"][0]["summary_points"][1]["source_fact_ids"] = [
        required_fixture_facts[0]["id"]
    ]
    misassigned_fact = normalize_result(
        misassigned_fact_raw,
        category,
        "2099-01-03",
        records,
        require_source_fact_coverage=True,
    )
    if len(misassigned_fact["items"]) != 1 or not misassigned_fact[
        "coverage_complete"
    ]:
        fail("event-wide fact recall rejected complete copy with misassigned ids")
    omitted_fact_raw = json.loads(json.dumps(strict_raw, ensure_ascii=False))
    omitted_fact_raw["items"][0]["summary_points"] = omitted_fact_raw["items"][0][
        "summary_points"
    ][:1]
    omitted_fact = normalize_result(
        omitted_fact_raw,
        category,
        "2099-01-03",
        records,
        require_source_fact_coverage=True,
    )
    if omitted_fact["coverage_complete"] or omitted_fact[
        "missing_source_fact_ids_by_event"
    ] != {"g001": [required_fixture_facts[1]["id"]]}:
        fail("source-to-summary fact recall accepted an omitted source fact")
    incomplete_raw = json.loads(json.dumps(raw, ensure_ascii=False))
    incomplete_raw["items"][0]["information_complete"] = False
    incomplete = normalize_result(
        incomplete_raw,
        category,
        "2099-01-03",
        records,
    )
    if incomplete["items"] or not any(
        "information_incomplete" in rejection.get("reasons", [])
        for rejection in incomplete.get("rejected_items", [])
        if isinstance(rejection, dict)
    ):
        fail("normalization accepted an item without information completeness")
    normalized_item = normalized["items"][0]
    if normalized_item["event_id"] != "g001":
        fail("normalization lost the event boundary needed for checkpointing")
    if normalized_item["summary"] != " ".join(facts):
        fail("normalization did not reuse the canonical summary points")
    if normalized_item["source_published_date"] != "2099-01-02":
        fail("normalization did not derive the source date from Evidence")
    if normalized_item["sources"][0]["url"] != "https://example.com/item":
        fail("normalization did not derive the source URL from Evidence")
    separate_event_records = [
        {**records[0], "_editor_event_id": "g001"},
        {
            **records[0],
            "_editor_event_id": "g002",
            "url": "https://example.com/pricing",
            "title": "OpenAIがAPI価格を改定",
            "excerpt": (
                "OpenAIはAPI価格を改定し、新料金の適用日を公表した。"
                "企業向けプランの対象範囲と移行手順も示した。"
            ),
            "watch_topic_ids": ["topic"],
        },
    ]
    mixed_event_raw = json.loads(json.dumps(raw))
    mixed_event_raw["items"][0]["event_id"] = "g001"
    mixed_event_raw["items"][0]["summary_points"] = [
        {
            "text": "対象機能と提供条件に加え、APIの新料金と適用日が公表された。",
            "evidence_ids": ["e001", "e002"],
            "support_quotes": [
                {"evidence_id": "e001", "quote": separate_event_records[0]["excerpt"]},
                {"evidence_id": "e002", "quote": separate_event_records[1]["excerpt"]},
            ],
        }
    ]
    if normalize_result(
        mixed_event_raw,
        category,
        "2099-01-03",
        separate_event_records,
    )["items"]:
        fail("normalization accepted a summary spanning separate event boundaries")
    omitted = normalize_result({"items": []}, category, "2099-01-03", records)
    if omitted["coverage_complete"] or omitted["missing_event_ids"] != ["g001"]:
        fail("normalization accepted an omitted publishable event")
    excluded = normalize_result(
        {
            "items": [],
            "excluded_events": [
                {"event_id": "g001", "reason": "wrong_entity_or_category"}
            ],
        },
        category,
        "2099-01-03",
        records,
    )
    if not excluded["coverage_complete"]:
        fail("normalization rejected an explicitly reviewed event exclusion")
    wrong_category_record = {
        **records[0],
        "title": "NBCC子会社が教育インフラ契約を獲得",
        "excerpt": (
            "NBCC子会社が教育インフラの管理契約4件を獲得した。"
            "契約総額は約159億ルピーとなる。"
            "関連記事一覧にはSoftBank Groupの株価情報も掲載されている。"
        ),
    }
    wrong_category_raw = json.loads(json.dumps(raw))
    wrong_category_raw["items"][0]["title"] = wrong_category_record["title"]
    wrong_category_raw["items"][0]["summary_points"] = [
        {
            "text": "契約は4件で、総額は約159億ルピーとなる。",
            "evidence_ids": ["e001"],
        }
    ]
    wrong_category = normalize_result(
        wrong_category_raw,
        {**category, "label": "SoftBank"},
        "2099-01-03",
        [wrong_category_record],
    )
    if (
        wrong_category["coverage_complete"]
        or wrong_category["items"]
        or not any(
            "category_identity" in rejection.get("reasons", [])
            for rejection in wrong_category["rejected_items"]
        )
        or wrong_category["deterministic_wrong_category_ids"]
    ):
        fail("normalization silently discarded a reviewed category disagreement")
    padded_raw = json.loads(json.dumps(raw))
    padded_raw["items"][0]["summary_points"].append(
        {
            "text": "市場全体の競争が激化するとみられる。",
            "evidence_ids": ["e001"],
            "support_quotes": [
                {"evidence_id": "e001", "quote": records[0]["excerpt"]}
            ],
        }
    )
    padded_result = normalize_result(padded_raw, category, "2099-01-03", records)
    if padded_result["items"] or not any(
        "unsupported_summary_point" in rejection.get("reasons", [])
        for rejection in padded_result.get("rejected_items", [])
        if isinstance(rejection, dict)
    ):
        fail("normalization silently removed an unsupported padding claim")
    repeated_raw = json.loads(json.dumps(raw))
    repeated_raw["items"][0]["summary_points"].append(
        repeated_raw["items"][0]["summary_points"][0]
    )
    repeated_result = normalize_result(
        repeated_raw, category, "2099-01-03", records
    )
    if len(repeated_result["items"]) != 1 or len(
        repeated_result["items"][0]["confirmed_facts"]
    ) != len(facts):
        fail("normalization did not remove repeated summary points")
    long_record = {
        **records[0],
        "url": "https://example.com/long-item",
        "excerpt": records[0]["excerpt"]
        + " ".join(
            f"追加条件{index}では対象機能{index}の適用範囲と開始手順を定めた。"
            for index in range(1, 41)
        ),
    }
    prompt = category_prompt(category, "2099-01-03", [long_record])
    prompt_evidence = prompt["events"][0]["evidence"][0]
    if (
        prompt_evidence["article_fact_count"] <= MAX_EDITOR_SOURCE_FACTS
        or prompt_evidence["source_fact_overflow_count"] != 0
        or len(re.findall(r"\[e\d+:f\d+\]", prompt_evidence["body"])) != prompt_evidence["article_fact_count"]
    ):
        fail("editor prompt did not expose its bounded long-source fact selection")
    tail_record = {
        **records[0],
        "url": "https://example.com/article-with-related-links",
        "title": "OpenAIが開発者向け機能の提供条件を公表",
        "excerpt": (
            "OpenAIは対象機能の提供条件と利用開始日を公表した。"
            "Recent Published TOP STORIES Another company announced an unrelated merger. "
            "A separate unrelated market article followed."
        ),
    }
    tail_required = editor_required_source_facts(
        editor_evidence_records(category, "2099-01-03", [tail_record])
    )["g001"]
    if len(tail_required) != 1 or "unrelated" in tail_required[0]["text"]:
        fail("publisher related-story tail was made mandatory summary content")
    qualifier_record = {
        **records[0],
        "url": "https://example.com/conditional-investment",
        "title": "TSMCがAnthropicとOpenAIへの投資を承認",
        "excerpt": (
            "TSMCはAnthropicとOpenAIにそれぞれ最大5億ドルの投資を承認した。"
            "Anthropicの普通株はIPO価格で、OpenAIの優先株は別途取得する条件だ。"
            "関連する3件の投資承認額は計15億ドルとなる。"
            "TSMCの四半期売上高は1兆4942億台湾ドル、純利益は7630億台湾ドルだった。"
        ),
    }
    qualifier_facts = editor_required_source_facts(
        [("e001", {**qualifier_record, "_editor_event_id": "g001"})]
    )["g001"]
    if not any("IPO価格" in fact["text"] and "優先株" in fact["text"] for fact in qualifier_facts):
        fail("material investment conditions were omitted from required source facts")
    embedded_chrome_record = {
        **records[0],
        "url": "https://example.com/article-with-embedded-chrome",
        "title": "OpenAIが開発者向け機能の提供条件を公表",
        "excerpt": (
            "OpenAIは対象機能の提供条件と利用開始日を公表した。"
            "実験的な機能のため、記事本文と併せてご確認ください。"
            "指標は完了した重要業務と総費用を比較する。"
            "Download the Example App."
            "Related Articles: An unrelated company changed its strategy."
        ),
    }
    embedded_required_by_event = editor_required_source_facts(
        editor_evidence_records(category, "2099-01-03", [embedded_chrome_record])
    )
    embedded_required = next(iter(embedded_required_by_event.values()))
    embedded_text = " ".join(fact["text"] for fact in embedded_required)
    if (
        "重要業務" not in embedded_text
        or "実験的な機能" in embedded_text
        or "Download" in embedded_text
        or "unrelated" in embedded_text
    ):
        fail(
            "embedded publisher chrome changed the mandatory article facts: "
            + embedded_text
        )
    noisy_required_record = {
        **records[0],
        "url": "https://example.com/article-with-contact-chrome",
        "title": "OpenAIが企業向け管理機能を公開",
        "excerpt": (
            "OpenAIは企業向け管理機能を公開し、権限と監査条件を追加した。"
            "[Image 1: product screenshot](https://example.com/image) "
            "Contact this reporter via email at reporter@example.com. "
            "対象企業は7月27日から新機能を利用できる。"
        ),
    }
    noisy_inventory = editor_source_fact_inventory("e001", noisy_required_record)
    noisy_required = editor_required_source_facts(
        [("e001", {**noisy_required_record, "_editor_event_id": "g001"})]
    )["g001"]
    noisy_text = " ".join(fact["text"] for fact in noisy_required)
    if (
        "管理機能" not in noisy_text
        or "7月27日" not in noisy_text
        or "Image 1" in noisy_text
        or "Contact this reporter" in noisy_text
        or [fact["id"] for fact in noisy_inventory]
        != [
            f"e001:f{index:02d}"
            for index in range(1, len(noisy_inventory) + 1)
        ]
    ):
        fail("publisher chrome filtering changed fact ids or mandatory facts")
    if set(prompt_evidence) != {
        "id",
        "watch_topic_ids",
        "date",
        "source",
        "source_class",
        "title",
        "evidence_depth",
        "body",
        "required_fact_ids",
        "article_fact_count",
        "source_fact_overflow_count",
    }:
        fail("editor prompt retained redundant evidence metadata")
    if set(prompt["events"][0]["novelty_context"]) != {
        "known_since",
        "explicit_event_dates",
    }:
        fail("editor prompt omitted compact event novelty context")
    large_prompt_records = [
        {
            **long_record,
            "url": f"https://example.com/large-item-{index}",
            "title": f"OpenAIが開発者向け機能{index}を更新",
        }
        for index in range(80)
    ]
    large_prompt = category_prompt(category, "2099-01-03", large_prompt_records)
    large_prompt_size = len(
        json.dumps(large_prompt, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
    )
    large_prompt_evidence = [
        item
        for event in large_prompt["events"]
        for item in event["evidence"]
    ]
    if large_prompt_size <= 64_000 or len(large_prompt_evidence) != 80:
        fail("editor prompt silently shortened rich Evidence instead of leaving chunking to Editor")
    if (
        not any(item["required_fact_ids"] for item in large_prompt_evidence)
        or any(not item["body"] for item in large_prompt_evidence)
        or any(
            any(
            f"[{source_fact_id}]" not in item["body"]
            for source_fact_id in item["required_fact_ids"]
            )
            for item in large_prompt_evidence
        )
    ):
        fail("editor prompt lost required source facts before request chunking")
    summary_cases = [
        (
            "ジグザグ台湾とW2、越境EC支援で業務提携を発表",
            (
                "ジグザグ台湾は、越境EC支援サービスWorldShopping BIZを展開する"
                "ジグザグの台湾子会社である。国内事業者はWorldShopping BIZを1行の"
                "JavaScriptタグで導入し、海外販売を始められる。W2 Commerce Asiaが"
                "テスト販売、現地PR、台湾向けECとCRMを担い、両社は共同提案と"
                "セミナーを行う。"
            ),
            [
                "ジグザグ台湾は、越境EC支援サービスWorldShopping BIZを展開するジグザグの台湾子会社である。",
                "国内事業者はWorldShopping BIZを1行のJavaScriptタグで導入し、海外販売を始められる。",
                "W2 Commerce Asiaがテスト販売、現地PR、台湾向けECとCRMを担い、両社は共同提案とセミナーを行う。",
            ],
            ("台湾子会社", "1行", "CRM", "共同提案"),
        ),
        (
            "Hondaが2026年5月の生産・販売・輸出実績を公表",
            (
                "Hondaの2026年5月の世界生産は27万1,204台だった。"
                "中国生産は前年同月比18.4%減、国内販売は5万2,410台で同8.2%減となった。"
            ),
            [
                "Hondaの2026年5月の世界生産は27万1,204台だった。",
                "中国生産は前年同月比18.4%減、国内販売は5万2,410台で同8.2%減となった。",
            ],
            ("27万1,204台", "18.4%減", "5万2,410台", "8.2%減"),
        ),
        (
            "FPTとDataCamp、AI人材育成で戦略提携を発表",
            (
                "ベトナムIT大手FPTは米国のAI教育企業DataCampと戦略提携した。"
                "両社は日本企業向けにAI研修、スキル評価、人材変革プログラムを共同提供する。"
            ),
            [
                "ベトナムIT大手FPTは米国のAI教育企業DataCampと戦略提携した。",
                "両社は日本企業向けにAI研修、スキル評価、人材変革プログラムを共同提供する。",
            ],
            ("ベトナムIT大手", "米国のAI教育企業", "スキル評価", "日本企業向け"),
        ),
    ]
    for case_index, (case_title, case_body, case_points, required_terms) in enumerate(
        summary_cases,
        start=1,
    ):
        case_record = {
            **records[0],
            "_editor_event_id": "g001",
            "url": f"https://example.com/summary-case-{case_index}",
            "title": case_title,
            "excerpt": case_body,
        }
        case_raw = {
            "items": [
                {
                    "watch_topic_id": "topic",
                    "event_id": "g001",
                    "title": case_title,
                    "topic_value_class": "decision_or_policy",
                    "priority_class": "priority",
                    "change_class": "new_event",
                    "information_complete": True,
                    "summary_points": [
                        {
                            "text": point,
                            "evidence_ids": ["e001"],
                            "support_quotes": [
                                {"evidence_id": "e001", "quote": case_body}
                            ],
                        }
                        for point in case_points
                    ],
                }
            ]
        }
        case_result = normalize_result(
            case_raw,
            category,
            "2099-01-03",
            [case_record],
        )
        if len(case_result["items"]) != 1 or not case_result["coverage_complete"]:
            fail(f"cross-category summary case {case_index} was rejected")
        case_summary = case_result["items"][0]["summary"]
        if not all(term in case_summary for term in required_terms):
            fail(f"cross-category summary case {case_index} lost material information")
    if reader_facing_text("収集方針を説明する。") != "関連情報を説明する。":
        fail("public-copy normalization kept research procedure wording")
    if state_contract.public_copy_violations(
        reader_facing_text("この発表の位置づけと競争軸を確認して説明する。"),
        kind="summary",
    ):
        fail("public-copy normalization kept a forbidden reader-facing term")
    fallback_name = source_search_fallback.__name__
    if fallback_name != "source_search_fallback":
        fail("source-search fallback is unavailable")
    past_checked_at = collection_checked_at("2000-01-01")
    if not past_checked_at.startswith("2000-01-01T23:59:59+09:00"):
        fail("past-date recovery timestamp escaped the requested issue date")
    cleaned_model_title = reader_facing_text(
        "OpenAIがGPT-5.5-Cyberを更新 - MSN"
    )
    if "GPT-5.5-Cyber" not in cleaned_model_title or "MSN" in cleaned_model_title:
        fail("public cleanup confused a model version with a publisher domain")
    cleaned_yahoo_title = record_public_title(
        {
            "title": (
                "YOASOBIが『THE BOOK for,』を発売（音楽ナタリー）"
                " - Yahoo!ニュース"
            ),
            "label": "Yahoo!ニュース",
        }
    )
    if "Yahoo" in cleaned_yahoo_title or "音楽ナタリー" in cleaned_yahoo_title:
        fail("record title cleanup kept publisher credits")
    discovered_reuters = {
        "url": "https://www.reuters.com/technology/example",
        "publisher_url": "https://www.reuters.com",
        "source_class": "discovered_media",
        "source_role": "independent_media_or_data",
    }
    if effective_source_class(discovered_reuters) != "major_media":
        fail("configured publisher authority was lost on a discovered article")
    delayed_recap = {
        "url": "https://unregistered.example/openai-release",
        "publisher_url": "https://unregistered.example",
        "source_class": "discovered_media",
        "source_role": "independent_media_or_data",
        "title": "OpenAIが新しい業務機能を発表",
        "excerpt": "OpenAIは2099年1月5日、新しい業務機能を発表した。",
    }
    if not record_is_delayed_untrusted_recap(delayed_recap, "2099-01-10"):
        fail("late untrusted retelling passed as a current event")
    if record_is_delayed_untrusted_recap(
        {**delayed_recap, "url": "https://openai.com/news/example"},
        "2099-01-10",
    ):
        fail("official event evidence was removed as a secondary recap")
    if record_is_delayed_untrusted_recap(
        {**delayed_recap, "title": "OpenAIが2099年度通期決算を発表"},
        "2099-01-10",
    ):
        fail("a final earnings event was removed as a routine recap")
    if not same_material_event(
        "ソフトバンクG株がOpenAIのIPO延期報道で急落",
        "OpenAIがIPOを延期、ソフトバンク株は反落",
    ):
        fail("semantic clustering missed a duplicate material event")
    if same_material_event(
        "ソフトバンクG株がOpenAIのIPO延期報道で急落",
        "ソフトバンクがフィジカルAIロボットの量産を開始",
    ):
        fail("semantic clustering merged distinct material events")
    if same_material_event(
        "OpenAI",
        "New York Times-led group asks court to sanction OpenAI in copyright dispute",
    ):
        fail("generic entity title bridged a distinct material event")
    if same_material_event(
        "Claude（クロード）とは？料金や使い方、ChatGPTとの違いを徹底解説",
        "ChatGPT Workとは？機能・料金・使い方、Codexとの違いを徹底解説",
    ):
        fail("shared explainer boilerplate merged different subjects")
    if same_material_event(
        "OpenAIがGPT-5.6搭載のChatGPT WorkとCodex統合アプリを発表",
        "GPT-5.6正式発表、OpenAIとAnthropicのモデル競争が激化",
    ):
        fail("shared model version merged distinct product announcements")
    if not same_material_event(
        "Starship's Thirteenth Flight Test",
        "SpaceX targets July 16 for Starship Flight 13",
    ):
        fail("English ordinal and numeric event titles did not cluster")
    title_only_candidate = {
        "observed": True,
        "source_class": "discovered_media",
        "title": "Starship's Thirteenth Flight Test",
        "excerpt": "Starship's Thirteenth Flight Test",
    }
    body_peer = {
        "observed": True,
        "source_class": "discovered_media",
        "title": "SpaceX targets July 16 for Starship Flight 13",
        "excerpt": (
            "SpaceX set July 16 as the target and plans to deploy "
            "20 Starlink V3 satellites during the test."
        ),
    }
    if not material_candidate_has_resolved_peer(
        title_only_candidate,
        [title_only_candidate, body_peer],
    ):
        fail("body-rich peer did not resolve a title-only discovery URL")
    unrelated_peer = {
        **body_peer,
        "title": "SpaceX expands a ground-station network in South Africa",
    }
    if material_candidate_has_resolved_peer(
        title_only_candidate,
        [title_only_candidate, unrelated_peer],
    ):
        fail("unrelated body source resolved a distinct discovery event")
    if category_identity_ok(
        "SoftBank",
        "ソフトバンク×阪神の試合速報・結果",
        "福岡ソフトバンクホークスが阪神と対戦した。",
    ):
        fail("non-sports category accepted an ambiguous sports result")
    if category_identity_ok(
        "OpenAI",
        "国産生成AIモデルを企業向けに提供開始",
        "日本語対応の生成AI基盤を公開した。",
    ):
        fail("OpenAI category accepted a generic AI update")
    routine_scope_checks = (
        (
            "OpenAI",
            "Kenya establishes a National Codex Committee",
            "The new committee coordinates food standards.",
        ),
        (
            "Honda",
            "Keisuke Honda linked with South Korea manager role",
            "本田圭佑氏の代表監督就任を報じた。",
        ),
        (
            "F1",
            "FIA 2026: Embraer and Anduril develop C-390 missile capability",
            "The aerospace companies signed a cruise missile launch agreement.",
        ),
        (
            "SpaceX",
            "Falcon breeders auction to be launched on Aug. 5",
            "Breeders will offer falcons at auction.",
        ),
    )
    for scope_category, scope_title, scope_excerpt in routine_scope_checks:
        if not record_is_low_importance_routine(
            configured_category_contracts()[scope_category],
            scope_title,
            {"excerpt": scope_excerpt, "source_class": "discovered_media"},
            "2099-07-24",
        ):
            fail(f"{scope_category} category accepted an unrelated identity")
    if category_identity_ok(
        "宇都宮ブレックス",
        "川崎ブレイブサンダースが新アリーナ施策を発表",
        "Bリーグでの取り組みを開始する。",
    ):
        fail("Brex category accepted another B.LEAGUE club")
    if editor_candidate_boundary(
        "Honda",
        "Hondaの夏休み体験授業でF1を特別展示",
        "Hondaは夏休み体験授業でF1を特別展示する。",
    ):
        fail("a non-material activity announcement reached the Editor")
    if not editor_candidate_boundary(
        "Honda",
        "2026年5月の生産・販売・輸出実績",
        "世界生産と国内販売の地域別実績を公表した。",
        source_label="Honda News",
    ):
        fail("configured official source identity did not preserve a generic title")
    duplicate_record = {
        "label": "Technology News",
        "url": "https://example.com/openai-codex",
        "source_role": "independent_media_or_data",
        "channel": "web",
        "source_class": "discovered_media",
        "observed": True,
        "published_date": "2099-01-02",
        "title": "OpenAIがCodex Securityのアップグレードを公開",
        "excerpt": "OpenAIがCodex Securityのアップグレードを公開。",
    }
    openai_category = {
        "label": "OpenAI",
        "watch_topics": [
            {
                "id": "openai_security",
                "terms": ["OpenAI", "Codex", "security"],
                "event_classes": ["technical_or_product_shift"],
            }
        ],
    }
    if publication_evidence_record(openai_category, "2099-01-03", duplicate_record):
        fail("headline-only record was accepted as publication Evidence")
    duplicated_feed_headline = {
        **duplicate_record,
        "label": "Example News",
        "publisher_url": "https://example.com",
        "excerpt": (
            "OpenAIがCodex Securityのアップグレードを公開 Example News "
            "OpenAIがCodex Securityのアップグレードを公開"
        ),
    }
    if not record_has_only_headline(
        duplicated_feed_headline["title"],
        duplicated_feed_headline,
    ):
        fail("duplicated feed headline was mistaken for article body")
    listing_shell_record = {
        **duplicate_record,
        "label": "Finance News",
        "title": "225オプション・プット（期近・7月13日・権利行使価格6万6500円）",
        "excerpt": (
            "225オプション・プット（期近・7月13日・権利行使価格6万6500円）。"
            "ニューストップ ヘッドライン 新着 市況・概況 関連ニュース。"
            "情報提供会社のリンクは外部サイトへ移動します。"
            "投資判断はご自身の判断で行ってください。"
        ),
    }
    if publication_evidence_record(
        {"label": "日本経済", "watch_topics": []},
        "2099-01-03",
        listing_shell_record,
    ):
        fail("headline plus page shell was accepted as substantive Evidence")
    aggregate_digest = {
        **duplicate_record,
        "title": "Example社：今の株価の理由は？値動きの背景をAIが解説",
        "excerpt": (
            "株価動向をまとめる。情報源を見る ニュース - 製品更新。"
            "情報源を見る ニュース - 人事変更。情報源を見る ニュース - 決算発表。"
        ),
    }
    if not record_is_aggregate_digest(
        aggregate_digest["title"],
        aggregate_digest,
    ):
        fail("multi-event digest page was accepted as one publication event")
    body_rich_record = {
        **duplicate_record,
        "excerpt": (
            "Codex Securityでは脆弱性検出後の修正支援が更新された。"
            "企業向け提供の対象範囲も拡大された。"
        ),
    }
    if not publication_evidence_record(openai_category, "2099-01-03", body_rich_record):
        fail("body-rich record was rejected as publication Evidence")
    year_only_headline = {
        **duplicate_record,
        "title": "OpenAI explains strategy after tough start to 2026 campaign",
        "excerpt": "OpenAI explains strategy after tough start to 2026 campaign",
    }
    if headline_supports_distinct_summary(year_only_headline["title"]):
        fail("calendar year alone made a headline look summary-rich")
    if publication_evidence_record(openai_category, "2099-01-03", year_only_headline):
        fail("year-only headline repetition was accepted as publication Evidence")
    relational_headline = "OpenAI partners with Example Corp to launch a service"
    if not headline_supports_distinct_summary(relational_headline):
        fail("multi-party headline lost its distinct summary detail")
    honda_category = {
        "label": "Honda",
        "watch_topics": [
            {
                "id": "production_sales",
                "terms": ["Honda", "生産", "販売"],
                "event_classes": ["operational_status_change"],
            }
        ],
    }
    evidence_counterexamples = [
        (
            "short-official-release",
            True,
            "Hondaが5月の生産・販売実績を発表",
            "Hondaの国内販売は5万2,410台で、前年同月比8.2%減だった。",
        ),
        (
            "table-centered-release",
            True,
            "Hondaが5月の世界生産実績を公表",
            "生産実績表では世界生産が27万1,204台、中国生産が前年同月比18.4%減となった。",
        ),
        (
            "headline-only",
            False,
            "Hondaが5月の生産・販売実績を発表",
            "Hondaが5月の生産・販売実績を発表した。",
        ),
        (
            "headline-plus-publisher",
            False,
            "Hondaが5月の生産・販売実績を発表",
            "Hondaが5月の生産・販売実績を発表 Honda公式サイト。",
        ),
        (
            "wrong-category",
            False,
            "三菱自動車が5月の生産実績を発表",
            "三菱自動車の世界生産は前年同月比8.2%減となった。",
        ),
        (
            "semantic-background-for-editor",
            False,
            "Honda 株価履歴と過去データ",
            "Honda designs, manufactures and launches vehicles worldwide. Stock Price and News.",
        ),
    ]
    for name, expected, title, excerpt in evidence_counterexamples:
        record = {
            "label": "Official",
            "url": f"https://example.com/{name}",
            "source_role": "primary_or_official",
            "channel": "web",
            "source_class": "official",
            "observed": True,
            "published_date": "2099-01-02",
            "title": title,
            "excerpt": excerpt,
        }
        if publication_evidence_record(honda_category, "2099-01-03", record) != expected:
            fail(f"Evidence counterexample failed: {name}")
    fpt_headline = "【ベトナム】FPTと米AI教育企業、人材育成で提携"
    fpt_result = (
        "FPT、DataCampと戦略的パートナーシップを締結。"
        "日本企業向けのAI教育と人材変革を共同展開する。"
    )
    if not article_result_matches(fpt_headline, fpt_result):
        fail("article enrichment could not match a body-rich primary source")
    if candidate_matches_publisher(
        {"publisher_url": "https://example.jp"},
        "https://unrelated.example.com/article",
    ):
        fail("article enrichment crossed publisher domains")
    if not candidate_matches_publisher(
        {"publisher_url": "https://example.jp"},
        "https://news.example.jp/article",
    ):
        fail("article enrichment rejected a publisher subdomain")
    if not reader_resolved_discovery_url(
        "https://news.google.com/rss/articles/example?oc=5",
        "https://r.jina.ai/http://news.google.com/rss/articles/example?oc=5",
    ):
        fail("Google News Reader resolution was not recognized")
    original_request_bytes = request_bytes
    original_post_form_bytes = post_form_bytes
    original_google_news_decoding_params = google_news_decoding_params
    decoded_headline = "OpenAIが米政府への5％株式譲渡案を協議"
    encoded_google_url = "https://news.google.com/rss/articles/decode-example?oc=5"

    def fake_decode_request(url: str, timeout: int = 15, **kwargs) -> tuple[bytes, str, str]:
        if url.startswith("https://news.google.com/articles/decode-example"):
            page = (
                '<c-wiz><div jscontroller="article" '
                'data-n-a-id="decode-example" data-n-a-ts="123" '
                'data-n-a-sg="signature"></div></c-wiz>'
            )
            return page.encode(), "text/html; charset=utf-8", url
        if url == "https://example.com/openai-government-stake":
            body = (
                f"Title: {decoded_headline}\n"
                "Published Time: 2099-01-02T12:00:00+09:00\n"
                "Markdown Content: OpenAIは米政府に株式5％を譲渡する案を協議した。"
                "評価額に基づく持分額と議会承認の可能性も報じられた。"
            )
            return body.encode(), "text/plain; charset=utf-8", url
        raise urllib.error.URLError(f"unexpected URL: {url}")

    def fake_decode_post(
        url: str,
        values: dict[str, str],
        timeout: int = 15,
    ) -> tuple[bytes, str, str]:
        if "decode-example" not in values.get("f.req", ""):
            raise urllib.error.URLError("article id missing from decode request")
        inner = json.dumps(
            ["garturlres", "https://example.com/openai-government-stake", 1],
            separators=(",", ":"),
        )
        response = [["wrb.fr", "Fbv4je", inner, None, None, None, ""]]
        return (
            (")]}'\n\n" + json.dumps(response, separators=(",", ":"))).encode(),
            "application/json; charset=utf-8",
            url,
        )

    globals()["request_bytes"] = fake_decode_request
    globals()["post_form_bytes"] = fake_decode_post
    globals()["google_news_decoding_params"] = lambda _: (
        "decode-example",
        "123",
        "signature",
    )
    try:
        decoded_record = article_record_from_candidate(
            "OpenAI",
            {
                "label": "Example News",
                "url": encoded_google_url,
                "publisher_url": "https://example.com",
                "source_class": "discovered_media",
                "observed": True,
                "published_date": "2099-01-02",
                "title": decoded_headline,
                "excerpt": decoded_headline,
            },
            decoded_headline,
            encoded_google_url,
            decoded_headline,
            decoded_headline,
        )
    finally:
        globals()["request_bytes"] = original_request_bytes
        globals()["post_form_bytes"] = original_post_form_bytes
        globals()["google_news_decoding_params"] = original_google_news_decoding_params
    if (
        not decoded_record
        or decoded_record.get("url")
        != "https://example.com/openai-government-stake"
        or not record_has_material_body(decoded_headline, decoded_record)
    ):
        fail("Google News URL was not resolved to body-rich publisher Evidence")
    original_decode_once = _google_news_publisher_url_once
    retry_results = iter([None, "https://example.com/retried-article"])
    globals()["_google_news_publisher_url_once"] = lambda _: next(retry_results)
    try:
        retried_url = google_news_publisher_url(encoded_google_url)
    finally:
        globals()["_google_news_publisher_url_once"] = original_decode_once
    if retried_url != "https://example.com/retried-article":
        fail("Google News URL resolution did not retry a transient failure once")
    original_request_bytes = request_bytes
    original_google_news_decoding_params = google_news_decoding_params
    reader_headline = "OpenAIが米政府への5％株式譲渡案を協議"
    reader_google_url = "https://news.google.com/rss/articles/example?oc=5"

    def fake_reader_request(url: str, timeout: int = 15, **kwargs) -> tuple[bytes, str, str]:
        if "r.jina.ai" not in url:
            raise urllib.error.URLError("direct Google News fetch unavailable")
        body = (
            f"Title: {reader_headline}\n"
            "URL Source: http://news.google.com/rss/articles/example?oc=5\n"
            "Published Time: 2099-01-02T12:00:00+09:00\n"
            "Markdown Content: OpenAIは米政府に株式5％を譲渡する案を協議した。"
            "評価額に基づく持分額と議会承認の可能性も報じられた。"
        )
        return body.encode(), "text/plain; charset=utf-8", jina_url(reader_google_url)

    globals()["request_bytes"] = fake_reader_request
    globals()["google_news_decoding_params"] = lambda _: None
    try:
        reader_record = article_record_from_candidate(
            "OpenAI",
            {
                "label": "Example News",
                "url": reader_google_url,
                "publisher_url": "https://example.com",
                "source_class": "discovered_media",
                "observed": True,
                "published_date": "2099-01-02",
                "title": reader_headline,
                "excerpt": reader_headline,
            },
            reader_headline,
            reader_google_url,
            reader_headline,
            reader_headline,
        )
    finally:
        globals()["request_bytes"] = original_request_bytes
        globals()["google_news_decoding_params"] = original_google_news_decoding_params
    if not reader_record or not record_has_material_body(reader_headline, reader_record):
        fail("Google News Reader body was not retained as publication Evidence")
    if event_probe_query(fpt_headline) not in article_search_queries({}, fpt_headline):
        fail("article enrichment omitted the bounded event probe query")
    stale_pdf_record = {
        "published_date": "2099-07-02",
        "title": "日銀短観（6月調査）の結果を公表",
        "url": "https://example.com/2098/12/old-report.pdf",
        "excerpt": (
            "Title: 日銀短観（2098年12月調査）結果 URL Source: https://example.com "
            "Published Time: Mon, 15 Dec 2098 08:06:30 GMT Number of Pages: 5 "
            "Markdown Content: お問い合わせ 調査部 E-mail: report@example.com TEL: 03-0000-0000"
        ),
    }
    for stale_plan in (
        "6月25日の株主総会と7月1日の取締役会を経て正式決定する。",
        "製品を7月1日に発売する。",
        "制度を7月1日に施行する予定。",
    ):
        if not expired_plan_claim(stale_plan, "2026-11-20"):
            fail("an expired plan passed as a current statement")
    for current_update in (
        "7月1日に発売した製品を11月20日に改良した。",
        "7月1日に発売予定だった製品を12月1日に発売する。",
        "製品を12月1日に発売する。",
    ):
        if expired_plan_claim(current_update, "2026-11-20"):
            fail("historical context or a future plan was incorrectly blocked")
    appointment = {
        "title": "アステモ、新社長にホンダ四輪本部長の井上勝史氏",
        "excerpt": "6月25日の定時株主総会と7月1日の臨時取締役会を経て正式決定する。",
        "published_date": "2026-11-18",
    }
    if record_document_is_current(appointment, "2026-11-20"):
        fail("expired appointment approvals passed on a refreshed article date")
    if not record_document_is_current(
        {**appointment, "excerpt": "12月1日の株主総会と12月2日の取締役会を経て正式決定する。"},
        "2026-11-20",
    ):
        fail("upcoming appointment approvals were treated as expired")
    if record_document_is_current(stale_pdf_record, "2099-07-02"):
        fail("stale embedded document date passed current Evidence validation")
    stale_rebroadcast = {
        "published_date": "2099-07-08",
        "title": "【リーグ情報】選手契約継続ほか 6月18日号 ライブ配信",
        "url": "https://example.com/rebroadcast",
        "excerpt": "【リーグ情報】選手契約継続ほか 6月18日号 ライブ配信",
    }
    if record_document_is_current(stale_rebroadcast, "2099-07-10"):
        fail("stale rebroadcast event date passed current Evidence validation")
    for current_title in (
        "チャート（7/8公開）で2週連続首位",
        "展覧会を7月24日から開催",
        "Event announced July 8",
    ):
        if not record_document_is_current(
            {**stale_rebroadcast, "title": current_title},
            "2099-07-10",
        ):
            fail(f"current or upcoming title date was rejected: {current_title}")
    if record_document_is_current(
        {
            "source_class": "discovered_media",
            "url": "https://example.com/2099/06/09/old-story/",
            "title": "企業が新計画を発表",
            "excerpt": "企業は新計画の詳細を発表した。",
        },
        "2099-07-02",
    ):
        fail("stale URL date passed current Evidence validation")
    if document_matches_discovery(
        stale_pdf_record,
        stale_pdf_record["url"],
        "日銀短観（2098年12月調査）結果",
        stale_pdf_record["excerpt"],
    ):
        fail("mismatched report month passed discovered-page validation")
    fresh_pdf_record = {
        **stale_pdf_record,
        "published_date": "2099-07-02",
        "title": "日銀短観（6月調査）の結果を公表",
        "url": "https://example.com/2099/07/current-report.pdf",
        "excerpt": "2099年7月2日 経済レポート 日銀短観（6月調査）の結果を公表した。",
    }
    if not record_document_is_current(fresh_pdf_record, "2099-07-02"):
        fail("current report was rejected by document-date validation")
    if discovery_record_is_material(headline_only_cross_domain):
        fail("headline-only discovery was treated as resolved body Evidence")
    if not discovery_record_needs_resolution(headline_only_cross_domain):
        fail("headline-only material discovery was discarded before enrichment")
    publisher_portfolio = configured_discovery_publishers()
    required_publishers = {
        "Reuters",
        "Kyodo News",
        "NHK News",
        "Financial Times",
        "Bloomberg",
        "The Wall Street Journal",
        "Nikkei",
        "The Information",
        "MIT Technology Review",
        "IEEE Spectrum",
        "Semafor",
        "TechCrunch",
        "The Register",
    }
    configured_publishers = {
        str(publisher.get("label"))
        for publishers in publisher_portfolio.values()
        for publisher in publishers
    }
    if not required_publishers <= configured_publishers:
        fail("publisher portfolio omitted a required broad or technology source")
    softbank_domestic_publishers = {
        str(publisher.get("label"))
        for publisher in discovery_publishers_for_topic(
            "SoftBank", "domestic_services"
        )
    }
    if not {"Business Network", "ITmedia Mobile", "K-tai Watch"} <= (
        softbank_domestic_publishers
    ):
        fail("topic-specific recovery omitted Japanese telecom specialists")
    if "Financial Times" in softbank_domestic_publishers:
        fail("topic-specific recovery fell back to unrelated broad publishers")
    yoasobi_depth_publishers = {
        str(publisher.get("label"))
        for publisher in discovery_publishers_for_topic(
            "YOASOBI / 幾田りら", "music_release_chart_tieup"
        )
    }
    if not {"Billboard Japan", "Natalie Music", "ORICON NEWS"} <= (
        yoasobi_depth_publishers
    ):
        fail("registered music specialists were omitted from depth discovery")
    asia_depth_publishers = discovery_publishers_for_topic(
        "アジア経済", "china_macro_policy"
    )
    if not asia_depth_publishers or asia_depth_publishers[0].get(
        "source_class"
    ) != "specialist_media":
        fail("regional macro depth discovery did not prioritize specialists")
    f1_depth_specs = depth_recovery_queries(
        configured_category_contracts()["F1"],
        "2099-07-02",
        [],
    )
    if not f1_depth_specs or not any(
        spec.get("target_source_class") == "specialist_media"
        and spec.get("allowed_hosts")
        for spec in f1_depth_specs
    ):
        fail("depth recovery did not target a vetted category specialist")
    if len(f1_depth_specs) > 6:
        fail("depth recovery exceeded its bounded query budget")
    if any(
        len(spec.get("allowed_hosts", [])) != 1
        or str(spec.get("query", "")).count("site:") != 1
        for spec in f1_depth_specs
        if spec.get("allowed_hosts")
    ):
        fail("targeted depth recovery did not isolate one publisher domain")
    if any(
        spec.get("fallback_provider") != "google_news_rss"
        for spec in f1_depth_specs
    ):
        fail("targeted depth recovery omitted its bounded search fallback")
    original_request_bytes = request_bytes

    def unavailable_search(
        url: str,
        timeout: int = 15,
    ) -> tuple[bytes, str, str]:
        raise urllib.error.URLError("self-test search outage")

    globals()["request_bytes"] = unavailable_search
    try:
        _, fallback_check = fetch_discovery_spec(
            configured_category_contracts()["F1"],
            "2099-07-02",
            f1_depth_specs[0],
        )
    finally:
        globals()["request_bytes"] = original_request_bytes
    if (
        not fallback_check.get("fallback_attempted")
        or fallback_check.get("fallback_from_provider") != "bing_rss"
        or fallback_check.get("provider") != "google_news_rss"
    ):
        fail("targeted depth recovery did not execute its one bounded fallback")
    if record_matches_allowed_hosts(
        {
            "url": "https://en.wikipedia.org/wiki/Formula_One",
            "publisher_url": "https://en.wikipedia.org/",
        },
        ["racefans.net"],
    ):
        fail("off-domain search noise passed a targeted publisher boundary")
    if not record_matches_allowed_hosts(
        {
            "url": "https://www.racefans.net/2099/07/report/",
            "publisher_url": "https://www.racefans.net/",
        },
        ["racefans.net"],
    ):
        fail("a valid targeted publisher result failed its domain boundary")
    print("NIGHT SIGNAL CORE SELF-TEST PASSED")
