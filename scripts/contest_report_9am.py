#!/usr/bin/env python3
"""08:00 delivery of the 05:00 contest crawl (job 41dff5b62ad9).

Prints the Response section of today's crawl output; the no-agent cron
job delivers stdout verbatim to the configured topic.
"""
import datetime, os
import pathlib
import re

OUT = pathlib.Path.cwd() / "output/41dff5b62ad9"
today = os.getenv("JOB_DATE") or datetime.datetime.now().strftime("%Y-%m-%d")
files = sorted(OUT.glob(f"{today}_*.md"))

if not files:
    print(f"⚠️ 오늘({today}) 5시 대회 크롤링 결과가 아직 없어. 실행이 늦어지거나 실패했을 수 있어.")
    raise SystemExit

text = files[-1].read_text(encoding="utf-8")
m = re.search(r"^## Response\s*\n(.*)\Z", text, re.S | re.M)
body = (m.group(1) if m else "").strip()
if not body:
    print(f"⚠️ 오늘({today}) 크롤링은 돌았는데 보고 내용이 비어 있어. 로그 확인이 필요해.")
else:
    print(body)
