#!/usr/bin/env python3
"""Compare scoped reader claims with cells in a hash-bound official table.

Read-only pilot. A reviewed adapter provides the title scope, issuer-table
boundary, exact row, column, measurement semantics and claim grammar.
Never search the whole source for a number or mutate the edition.
"""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import unicodedata


def normalized(s):
    return unicodedata.normalize("NFKC", s).translate(str.maketrans("−–—▲△", "-----"))


def compact(s):
    return re.sub(r"\s+", "", normalized(s))


def bound_card(issue, protocol):
    cards = [
        c for c in issue["cards"]
        if c.get("category") == protocol["category"]
        and re.search(protocol["title_pattern"], normalized(c.get("title", "")))
    ]
    if len(cards) != 1:
        raise ValueError(f"expected one bound card, got {len(cards)}")
    return cards[0]


def audit(issue, protocol, raw):
    if issue.get("issue_date") != protocol["issue_date"]:
        raise ValueError("issue date does not match primary-table binding")
    if hashlib.sha256(raw).hexdigest() != protocol["source_text_sha256"]:
        raise ValueError("primary capture hash mismatch")
    text = compact(raw.decode("utf-8"))
    start = tuple(re.finditer(re.escape(compact(protocol["table_start"])), text))
    if len(start) != 1:
        raise ValueError("cannot identify the exact official table")
    # Key markers are literal and unique within this table's declared boundary.
    stop = text.find(compact(protocol["table_end"]), start[0].end())
    if stop < 0:
        raise ValueError("official table end not found")
    table = text[start[0].end():stop]
    card = bound_card(issue, protocol)
    # Include title and reader detail, not just index copy.
    passages = [card.get("title", ""), card.get("summary", ""),
                card.get("detail", {}).get("summary", "")]
    checked, problems = set(), set()
    for spec in protocol["cells"]:
        key = tuple(spec[k] for k in ("metric", "period", "basis", "unit", "vintage"))
        values = re.findall(spec["row_pattern"], table)
        if len(values) != 1 or not isinstance(values[0], tuple):
            raise ValueError(f"cannot identify exactly one official row: {key}")
        expected = Decimal(values[0][spec["column"]])
        for content in passages:
            if not isinstance(content, str):
                raise ValueError(f"invalid reader text: {key}")
            passage = normalized(content)
            matches = tuple(re.finditer(spec["claim_pattern"], passage))
            for match in matches:
                actual = Decimal(match["value"])
                if match.groupdict().get("change") == "減":
                    actual = -abs(actual)
                if actual != expected:
                    problems.add(f"{'/'.join(key)}: draft {actual}, official {expected}")
                checked.add(key)
        if key not in checked:
            problems.add(f"{'/'.join(key)}: no unambiguous claim found")
    return len(checked), sorted(problems)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("issue", type=Path)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    try:
        n, errors = audit(json.loads(args.issue.read_bytes()),
                          json.loads(args.protocol.read_bytes()), args.capture.read_bytes())
    except (ValueError, KeyError, IndexError, OSError) as exc:
        parser.exit(2, f"PRIMARY TABLE AUDIT BLOCKED: {exc}\n")
    if errors:
        parser.exit(1, "PRIMARY TABLE AUDIT REJECTED:\n" + "\n".join(errors) + "\n")
    print(f"PRIMARY TABLE AUDIT PASSED: {n} bound metrics")


if __name__ == "__main__":
    main()
