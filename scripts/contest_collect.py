#!/usr/bin/env python3
"""Deterministic collector for open Korean AI/SW/data contests (no LLM).

stdlib + curl subprocess (cron interpreter has no bs4/PySocks); JS/WAF 사이트는 별도 headless Chromium 프로세스(CDP, 전용 임시 프로필/포트)로 폴백.
stdout: site status block + one line per item (hard-capped ~25k chars).
State: ./contest_seen.json  {normalized_title: {first_seen, title}}
"""
import html as htmllib
import json
import os
import re
import socket
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, quote

KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
TODAY = NOW.date()
T0 = time.time()
PROXY = "127.0.0.1:1080"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0.0.0 Safari/537.36")
STATE = os.environ.get("CONTEST_STATE") or os.path.expanduser("./contest_seen.json")
OUT_CAP = 25000
MAX_DETAIL = 40
TOTAL_BUDGET_S = 540

USE_PROXY = False
_last_req = 0.0

KW = re.compile(
    r"(?<![A-Za-z])(AI|A\.I|LLM|GPT|RAG|MCP|SW|CTF|API|IoT|XR)(?![a-z])"
    r"|인공지능|생성형|에이전트|해커톤|hackathon|datathon|데이터|소프트웨어|코딩|바이브|앱\s*(개발|공모|아이디어)|어플|"
    r"(서비스|웹|앱|SW|AI|소프트웨어|게임|플랫폼)\s*개발|프로그래밍|알고리즘|머신러닝|딥러닝|빅데이터|보안|로봇|메타버스|"
    r"게임|프롬프|클라우드|블록체인|오픈소스|아이디어|공공데이터|(?-i:(?<![A-Za-z])IT(?![A-Za-z]))|사이버|드론|반도체|코드",
    re.I)

SITES = []  # (name, func)
STATUS = {}  # name -> (count, reason)
ITEMS = []   # dict(title, host, dl, src, url, cat)


def site(name):
    def deco(f):
        SITES.append((name, f))
        return f
    return deco


# ---------------------------------------------------------------- network
def probe_proxy():
    try:
        s = socket.create_connection(("127.0.0.1", 1080), timeout=3)
        s.close()
        r = subprocess.run(
            [os.environ.get("RELAY_CURL","/usr/bin/curl"), "-s", "-m", "12", "--socks5-hostname", PROXY, "-o", "/dev/null",
             "-w", "%{http_code}", "-A", UA, "https://www.wevity.com/"],
            capture_output=True, text=True, timeout=20)
        return r.stdout.strip().startswith("2")
    except Exception:
        return False


def fetch(url, referer=None, delay=True, timeout=20, extra=None):
    global _last_req
    if delay:
        wait = 1.2 - (time.time() - _last_req)
        if wait > 0:
            time.sleep(wait)
    cmd = [os.environ.get("RELAY_CURL","/usr/bin/curl"), "-q", "--proto", "=https,http", "-g", "-s", "-L", "--compressed", "-m", str(timeout), "-A", UA,
           "-H", "Accept-Language: ko-KR,ko;q=0.9,en;q=0.5",
           "-H", "Accept: text/html,application/xhtml+xml,*/*;q=0.8",
           "-o", "-", "-w", "\n__HTTP__%{http_code}"]
    if USE_PROXY:
        cmd += ["--socks5-hostname", PROXY]
    if referer:
        cmd += ["-e", referer]
    for h in (extra or []):
        cmd += ["-H", h]
    cmd.extend(["--",url])
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout + 8)
    finally:
        _last_req = time.time()
    out = r.stdout.decode("utf-8", "replace")
    body, _, code = out.rpartition("\n__HTTP__")
    if r.returncode != 0:
        raise RuntimeError("curl rc=%d" % r.returncode)
    if not code.startswith("2") or code in ("202", "204"):
        raise RuntimeError("HTTP %s" % code)
    if not body.strip():
        raise RuntimeError("빈 응답")
    return body


# ---------------------------------------------------------------- headless browser (fallback)
CHROME = os.environ.get("RELAY_CHROMIUM", "/usr/bin/chromium")
SITE_TIMEOUT = 45


def render(url, expr, settle=5, timeout=SITE_TIMEOUT):
    """Headless Chromium을 별도 프로세스/임시 프로필/임의 포트로 띄워 url 로드 후 expr(JS) 결과 반환.
    기존 browser_exec/VNC 브라우저와 무관. 종료 시 프로세스 그룹 SIGKILL + 프로필 삭제."""
    import asyncio
    import shutil
    import signal
    import urllib.request
    if not os.path.exists(CHROME):
        raise RuntimeError("headless 브라우저 바이너리 없음")
    try:
        import websockets
    except Exception:
        raise RuntimeError("websockets 모듈 없음")
    sk = socket.socket()
    sk.bind(("127.0.0.1", 0))
    port = sk.getsockname()[1]
    sk.close()
    prof = os.path.expanduser("~/scratch/cc_prof_%d" % port)
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--disable-dev-shm-usage",
           "--user-data-dir=" + prof, "--remote-debugging-port=%d" % port,
           "--no-first-run", "--disable-background-networking", "--user-agent=" + UA, "--lang=ko-KR",
           "--window-size=1366,2000"]
    if USE_PROXY:
        cmd.append("--proxy-server=socks5://" + PROXY)
    cmd.append("about:blank")
    pr = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.time() + timeout
    try:
        ws_url = None
        while time.time() < deadline and not ws_url:
            try:
                tabs = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=2))
                ws_url = next((t["webSocketDebuggerUrl"] for t in tabs if t.get("type") == "page"), None)
            except Exception:
                time.sleep(0.4)
        if not ws_url:
            raise RuntimeError("브라우저 기동 실패")

        async def run():
            async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
                n = 0

                async def call(m, **kw):
                    nonlocal n
                    n += 1
                    my = n
                    await ws.send(json.dumps({"id": my, "method": m, "params": kw}))
                    while True:
                        r = json.loads(await ws.recv())
                        if r.get("id") == my:
                            if "error" in r:
                                raise RuntimeError(str(r["error"])[:80])
                            return r.get("result", {})
                await call("Page.enable")
                await call("Page.navigate", url=url)
                t_end = time.time() + 25
                while time.time() < t_end:
                    await asyncio.sleep(1)
                    r = await call("Runtime.evaluate", expression="document.readyState")
                    if r.get("result", {}).get("value") == "complete":
                        break
                await asyncio.sleep(settle)
                r = await call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
                if r.get("exceptionDetails"):
                    raise RuntimeError("JS 평가 오류")
                return r.get("result", {}).get("value")
        return asyncio.run(asyncio.wait_for(run(), max(5, deadline - time.time())))
    except asyncio.TimeoutError:
        raise RuntimeError("headless timeout")
    finally:
        try:
            os.killpg(pr.pid, signal.SIGKILL)
        except Exception:
            pass
        try:
            pr.wait(timeout=5)
        except Exception:
            pass
        shutil.rmtree(prof, ignore_errors=True)


def json_via_curl_or_browser(page_url, api_url):
    """공개 JSON API: curl 우선, 실패 시 headless 브라우저에서 같은 origin fetch."""
    try:
        return json.loads(fetch(api_url, extra=["Accept: application/json"]))
    except Exception:
        pass
    path = api_url.split("/", 3)[3]
    v = render(page_url, "fetch('/%s').then(r=>r.text())" % path, settle=3)
    return json.loads(v)


def kst_date(iso):
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KST)
        return d.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return parse_dl(iso)


# ---------------------------------------------------------------- helpers
def clean(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = htmllib.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def strip_scripts(t):
    return re.sub(r"<(script|style)[\s\S]*?</\1>", "", t)


def infer_date(m, d):
    best = None
    for y in (TODAY.year - 1, TODAY.year, TODAY.year + 1):
        try:
            c = date(y, m, d)
        except ValueError:
            continue
        diff = (c - TODAY).days
        if -90 <= diff <= 275:
            best = c
    return best


def parse_dl(s):
    """Return 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' or None."""
    if not s:
        return None
    s = htmllib.unescape(s)
    m = re.search(r"(20\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", s)
    if m:
        try:
            d = date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
        tm = re.search(r"(\d{1,2}):(\d{2})", s[m.end():m.end() + 20])
        return d.isoformat() + (" %02d:%s" % (int(tm[1]), tm[2]) if tm else "")
    m = re.search(r"(\d{1,2})\s*[./월]\s*(\d{1,2})", s)
    if m:
        d = infer_date(int(m[1]), int(m[2]))
        if d:
            return d.isoformat()
    return None


def title_dl(title):
    m = re.search(r"~\s*(\d{1,2})\s*[/.]\s*(\d{1,2})", title)
    if m:
        d = infer_date(int(m[1]), int(m[2]))
        if d:
            return d.isoformat()
    return None


def norm(t):
    t = htmllib.unescape(t).lower()
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】|「|」", " ", t) if len(t) > 14 else t
    t = re.sub(r"[^0-9a-z가-힣]+", "", t)
    return t


def add(src, title, url, dl=None, host="", cat="", force=False):
    title = clean(title)
    if not title or len(title) < 3:
        return
    if not force and not KW.search(title + " " + cat):
        return
    if dl is None:
        dl = title_dl(title)
    ITEMS.append(dict(title=title, host=clean(host), dl=dl, src=src, url=url, cat=cat))
    STATUS[src][0] += 1


def dday_to_date(txt):
    m = re.search(r"D\s*-\s*(\d+)", txt)
    if m:
        return (TODAY + timedelta(days=int(m[1]))).isoformat()
    if re.search(r"D\s*-?\s*day", txt, re.I):
        return TODAY.isoformat()
    return None


# ---------------------------------------------------------------- sites
@site("hackon.kr")
def s_hackon():
    n = "hackon.kr"
    for path in ("/hackathons", "/"):
        t = fetch("https://hackon.kr" + path)
        for blk in re.findall(r'application/ld\+json">([\s\S]*?)</script>', t):
            try:
                d = json.loads(blk)
            except Exception:
                continue
            els = d.get("itemListElement", []) if isinstance(d, dict) else []
            for e in els:
                if not isinstance(e, dict):
                    continue
                it = e.get("item") if isinstance(e.get("item"), dict) else e
                nm = it.get("name") or e.get("name")
                url = it.get("url") or e.get("url")
                if not nm or not url:
                    continue
                org = (it.get("organizer") or {}).get("name", "") if isinstance(it.get("organizer"), dict) else ""
                add(n, nm, url, parse_dl(it.get("endDate", "")), org, "hackathon", force=True)
        for m in re.finditer(r'<div class="t"><a href="(/e/[^"]+)">([^<]+)</a></div><div class="m">([^<]*)</div>[\s\S]*?<span class="n">([^<]*)</span>', t):
            rng = m[4].split("-")[-1]
            add(n, m[2], "https://hackon.kr" + m[1], parse_dl(rng) or None, m[3], "hackathon", force=True)


@site("linkareer.com")
def s_linkareer():
    n = "linkareer.com"
    for page in (1, 2, 3):
        t = fetch("https://linkareer.com/list/contest?filterBy_activityTypeID=3&filterBy_status=OPEN"
                  "&orderBy_direction=DESC&orderBy_field=RECENT&page=%d" % page)
        m = re.search(r'__NEXT_DATA__[^>]*>([\s\S]*?)</script>', t)
        if not m:
            raise RuntimeError("NEXT_DATA 없음")
        d = json.loads(m[1])
        found = 0
        for key, v in _walk_apollo(d):
            found += 1
            ts = v.get("recruitCloseAt")
            dl = None
            if ts:
                dl = datetime.fromtimestamp(ts / 1000, KST).strftime("%Y-%m-%d %H:%M")
            add(n, v["title"], "https://linkareer.com/activity/%s" % v["id"], dl,
                v.get("organizationName", ""), "contest")
        if not found:
            break


def _walk_apollo(d):
    res = []
    def rec(o):
        if isinstance(o, dict):
            if o.get("__typename") == "Activity" and o.get("title"):
                res.append((o.get("id"), o))
            for v in o.values():
                rec(v)
        elif isinstance(o, list):
            for v in o:
                rec(v)
    rec(d)
    return res


@site("wevity.com")
def s_wevity():
    n = "wevity.com"
    for cidx, pages in ((20, 2), (21, 2), (1, 2)):
        for gp in range(1, pages + 1):
            t = fetch("https://www.wevity.com/?c=find&s=1&gub=1&cidx=%d&gp=%d" % (cidx, gp))
            for li in t.split('<div class="tit">')[1:]:
                m = re.search(r'<a href="(\?c=find[^"]*ix=\d+)[^"]*">([\s\S]*?)</a>', li)
                if not m:
                    continue
                title = re.sub(r"\b(SPECIAL|IDEA)\b", "", clean(m[2]))
                cat = clean((re.search(r'sub-tit">([\s\S]*?)</div>', li) or [0, ""])[1])
                host = clean((re.search(r'class="organ">([\s\S]*?)</div>', li) or [0, ""])[1])
                dd = clean((re.search(r'class="day">([\s\S]*?)</div>', li) or [0, ""])[1])
                if "마감" in dd and "임박" not in dd and "D-" not in dd:
                    continue
                dl = dday_to_date(dd)
                it_cat = cidx != 1 or KW.search(title + cat)
                if it_cat:
                    add(n, title, urljoin("https://www.wevity.com/", m[1]), dl, host, cat, force=True)


@site("thehack.team")
def s_thehack():
    n = "thehack.team"
    t = fetch("https://thehack.team/events/")
    for m in re.finditer(r'<a class="entry" href="([^"]+)"><span class="entry-no">\d+</span>'
                         r'<time class="entry-date" datetime="([^"]+)">[^<]*</time>'
                         r'<div class="entry-title"><h3>([\s\S]*?)</h3><small>([\s\S]*?)</small></div>'
                         r'<span class="entry-when">([\s\S]*?)</span>', t):
        small, when = clean(m[4]), clean(m[5])
        dl = m[2] if ("마감" in small or "마감" in when) else None
        host = small.split(" · 접수")[0].split(" · 모집")[0]
        add(n, m[3], urljoin("https://thehack.team", m[1]), dl, host, "해커톤/AI", force=True)


@site("dacon.io")
def s_dacon():
    n = "dacon.io"
    # curl은 WAF(202 빈 응답) -> headless 렌더. 홈의 대회 카드에서 종료/연습 제외
    v = render("https://dacon.io/", "JSON.stringify([...document.querySelectorAll('a[href*=\"/competitions/official/\"]')]"
               ".map(a=>[a.getAttribute('href'),a.innerText.trim().replace(/\\n+/g,' | ')]))")
    rows = json.loads(v or "[]")
    if not rows:
        raise RuntimeError("대회 목록 렌더링 실패")
    for href, txt in rows:
        parts = [p.strip() for p in txt.split("|")]
        if any(p in ("종료", "연습") for p in parts):
            continue
        title = next((p for p in parts if len(p) > 6 and not re.search(r"참여중|^상금|구독권|^\d{4}\.\d", p)), "")
        add(n, title, urljoin("https://dacon.io", href), None, "", " ".join(parts[-4:]))


@site("daker.ai")
def s_daker():
    n = "daker.ai"
    d = json_via_curl_or_browser("https://daker.ai/", "https://daker.ai/api/hackathons/public-list?limit=50")
    if not isinstance(d, list):
        raise RuntimeError("목록 형식 오류")
    for h in d:
        dl = kst_date(h.get("registrationDeadline") or h.get("endDate") or "")
        if dl and dl_date(dl) and dl_date(dl) < TODAY:
            continue
        add(n, h.get("title", ""), "https://daker.ai/public/hackathons/" + str(h.get("slug")), dl,
            h.get("organizerName") or "", "해커톤", force=True)


@site("thinkcontest.com")
def s_think():
    n = "thinkcontest.com"
    v = render("https://www.thinkcontest.com/thinkgood/user/contest/index.do", "document.getElementById('dataList').outerHTML")
    cnt = 0
    for m in re.finditer(r'<tr class="contentitem (\w+)"[^>]*data-reg_type="(\w+)" data-contest_pk="(\d+)">([\s\S]*?)</tr>', v or ""):
        if m[2] != "contest" or m[1] == "end":
            continue
        tds = re.findall(r"<td[^>]*>([\s\S]*?)</td>", m[4])
        if len(tds) < 6:
            continue
        title = clean((re.search(r'class="tit[^"]*">([\s\S]*?)</div>', tds[0]) or [0, ""])[1])
        cat = clean((re.search(r"<p>([\s\S]*?)</p>\s*</div>\s*</div>\s*$", tds[0].strip()) or [0, ""])[1])
        rng = clean(tds[4])
        dl = parse_dl(rng.split("~")[-1]) if "~" in rng else None
        cnt += 1
        add(n, title, "https://www.thinkcontest.com/thinkgood/user/contest/view.do?contest_pk=" + m[3], dl, clean(tds[2]), cat)
    if not cnt:
        raise RuntimeError("목록 행 없음(렌더링 실패)")


@site("gonggo.oaksoo.com")
def s_oaksoo():
    n = "gonggo.oaksoo.com"
    for path, cat in (("/c/hackathon/", "해커톤"), ("/c/contest/", "공모전")):
        t = fetch("https://gonggo.oaksoo.com" + path)
        for m in re.finditer(r'<li data-row-deadline="([^"]*)"([^>]*)>\s*<a class="row" href="([^"]+)">[\s\S]*?<b>([\s\S]*?)</b><span>([\s\S]*?)</span>', t):
            dl = m[1] or None
            tm = re.search(r'data-row-time="([^"]+)"', m[2])
            if dl and tm:
                dl += " " + tm[1]
            if "해외" in m[2]:
                continue
            sub = clean(m[5])
            host = sub.split("·")[0].strip() if "·" in sub else ""
            if "마감" in host:
                host = ""
            if not re.search(r"[가-힣]", clean(m[4]) + host):
                continue  # 해외(영문) 대회 제외
            add(n, m[4], urljoin("https://gonggo.oaksoo.com", m[3]), dl, host, "")


@site("yoill.com")
def s_yoill():
    n = "yoill.com"
    t = fetch("https://yoill.com/")
    for m in re.finditer(r'<a class="yq-latest-link" href="([^"]+)"[\s\S]*?yq-latest-field">([^<]*)</span>[\s\S]*?yq-latest-name">([\s\S]*?)</h3><p class="yq-latest-host"[^>]*>([\s\S]*?)</p><time class="yq-latest-date" datetime="([^"]+)"', t):
        add(n, m[3], m[1], parse_dl(m[5]), m[4], clean(m[2]))
    t = fetch("https://yoill.com/contests/")
    for m in re.finditer(r'<h2><a href="([^"]+)">([\s\S]*?)</a></h2><time>([^<]+)</time>', t):
        title = clean(m[2]).split(" | ")[0]
        add(n, title, m[1], parse_dl(m[3]), "", clean(m[2]))


@site("suto.co.kr")
def s_suto():
    # 서버가 자동수집 감지 시 접속제한(403, 약관상 자동 수집 금지)을 거는 사이트 -> 우회 시도하지 않음
    raise RuntimeError("unsupported: 자동수집 금지·접속제한(403, 약관 제11조) - 우회 안 함")


@site("ssgsag.kr")
def s_ssgsag():
    n = "ssgsag.kr"
    t = fetch("https://www.ssgsag.kr/")
    seen = set()
    for m in re.finditer(r'aria-label="([^"]+)" class="absolute inset-0[^"]*" href="(/posters/\d+)"(?:(?!href="/posters/)[\s\S]){0,2500}?>(공모전|대외활동|교육|채용|행사)</span>', t):
        if m[2] in seen:
            continue
        seen.add(m[2])
        if m[3] != "공모전":
            continue
        add(n, m[1], "https://www.ssgsag.kr" + m[2], None, "", m[3])


@site("koreahackathons.com")
def s_khack():
    try:
        fetch("https://koreahackathons.com/")
    except RuntimeError as e:
        if "rc=60" in str(e):
            raise RuntimeError("unsupported: TLS 인증서 불일치(CN=api.leadgenpro.tech), 도메인 방치/오설정")
        raise
    raise RuntimeError("unsupported: 목록 없음(API 상태 JSON만 응답)")


@site("aifactory.space")
def s_aif():
    n = "aifactory.space"
    t = fetch("https://aifactory.space/")
    seen = set()
    for m in re.finditer(r'href="(/ko/competitions/(\d+))">([\s\S]*?)<p class="text-lg font-bold[^"]*">([\s\S]*?)</p>', t):
        if m[2] in seen or len(m[3]) > 4000:
            continue
        seen.add(m[2])
        add(n, m[4], "https://aifactory.space" + m[1], None, "", "AI 경진대회", force=True)
    if not seen:
        raise RuntimeError("목록 파싱 실패(JS 렌더링)")


@site("contestkorea.com")
def s_ck():
    n = "contestkorea.com"
    for page in (1, 2):
        t = fetch("https://www.contestkorea.com/sub/list.php?int_gbn=1&Txt_code1[0]=30&page=%d" % page)
        for li in t.split('<div class="title">')[1:]:
            m = re.search(r'href="(view\.php[^"]+)"[\s\S]*?class="category">([^<]*)</span>[\s\S]*?class="txt">([\s\S]*?)</span>', li)
            if not m:
                continue
            host = clean((re.search(r'<strong>주최</strong>\s*\.([\s\S]*?)</li>', li) or [0, ""])[1])
            step = re.search(r"<em>접수</em>\s*([\d.]+)\s*~\s*([\d.]+)", li)
            dl = parse_dl(step[2]) if step else None
            add(n, m[3], urljoin("https://www.contestkorea.com/sub/", m[1].replace("&amp;", "&")), dl, host, clean(m[2]))


@site("campuspick.com")
def s_campus():
    n = "campuspick.com"
    t = fetch("https://www.campuspick.com/contest")
    m = re.search(r'"@type":"ItemList"[\s\S]*?</script>', t)
    if not m:
        raise RuntimeError("목록 JSON 없음")
    for e in re.finditer(r'"url":"([^"]+)","name":"((?:[^"\\]|\\.)*)"', m[0]):
        add(n, json.loads('"%s"' % e[2]), e[1], None, "", "")


@site("allforyoung.com")
def s_afy():
    n = "allforyoung.com"
    v = render("https://www.allforyoung.com/posts/contest",
               "JSON.stringify([...document.querySelectorAll('a[href]')].filter(a=>/^\\/posts\\/\\d+/.test(a.getAttribute('href')))"
               ".map(a=>[a.getAttribute('href'),a.innerText.trim().replace(/\\n+/g,' | ')]))")
    rows = json.loads(v or "[]")
    if not rows:
        raise RuntimeError("카드 목록 없음(렌더링 실패)")
    seen = set()
    for href, txt in rows:
        if href in seen:
            continue
        seen.add(href)
        parts = [p.strip() for p in txt.split("|") if p.strip()]
        parts = [p for p in parts if p not in ("AD", "마감임박")]
        if len(parts) < 3:
            continue
        dd = parts[0] if re.search(r"D\s*-\s*\d+|D\s*-?\s*day|오늘\s*마감", parts[0]) else ""
        rest = parts[1:] if dd else parts
        rest = [p for p in rest if p != "AD"]
        if len(rest) < 2:
            continue
        cat, title = rest[0], rest[1]
        host = rest[2] if len(rest) > 2 else ""
        dl = TODAY.isoformat() if "오늘" in dd else (dday_to_date(dd) if dd else None)
        add(n, title, urljoin("https://www.allforyoung.com", href), dl, host, cat)


@site("detizen.com")
def s_detizen():
    n = "detizen.com"
    d = json_via_curl_or_browser("https://www.detizen.com/", "https://www.detizen.com/api/contests/all")
    if not isinstance(d, list) or not d:
        raise RuntimeError("목록 형식 오류")
    for c in d:
        add(n, c.get("title", ""), "https://www.detizen.com/contests/" + str(c.get("slug")), parse_dl(c.get("end_date") or ""), "", "")


def _univ(name, url, ref):
    t = fetch(url, referer=ref)
    base = "https://" + url.split("/")[2]
    cnt = 0
    for tr in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", t):
        m = re.search(r'<a href="(/bbs/[^"]+artclView\.do)"[^>]*>\s*<strong>([\s\S]*?)</strong>', tr)
        if not m:
            continue
        dm = re.search(r'td-date">\s*(20\d\d\.\d\d\.\d\d)', tr)
        posted = dm[1] if dm else ""
        if posted:
            pd = datetime.strptime(posted, "%Y.%m.%d").date()
            if (TODAY - pd).days > 45:
                continue
        cnt += 1
        add(name, m[2], base + m[1], None, "게시 " + posted, "", force=False)


@site("univ(공지)")
def s_hs1():
    _univ("univ(공지)", "https://example.ac.kr/",
             "https://example.ac.kr/")


@site("univ(CSE)")
def s_hs2():
    _univ("univ(CSE)", "https://example.ac.kr/",
             "https://example.ac.kr/")


# ---------------------------------------------------------------- detail
DETAIL_SITES = {"ssgsag.kr", "aifactory.space", "campuspick.com"}


def detail_deadline(it):
    t = strip_scripts(fetch(it["url"], timeout=20))
    txt = clean(t)
    if it["src"] == "aifactory.space":
        m = re.search(r"참가\s*접수\s*[\d.\s:]*~\s*(20\d\d\.\d\d\.\d\d\s*\d{1,2}:\d{2})", txt)
        if m:
            return parse_dl(m[1])
        m = re.search(r"기간\s*20\d\d\.\d\d\.\d\d\s*[-~]\s*(20\d\d\.\d\d\.\d\d)", txt)
        return parse_dl(m[1]) if m else None
    m = re.search(r"마감\s*(20\d\d[.\-]\d\d[.\-]\d\d)", txt)
    if m:
        return parse_dl(m[1])
    m = re.search(r"(?:모집\s*기간|접수\s*기간|기간)[^~]{0,40}~\s*(20\d\d[.\-]\d{1,2}[.\-]\d{1,2})", txt)
    if m:
        return parse_dl(m[1])
    m = re.search(r"~\s*(20\d\d[.\-]\d{1,2}[.\-]\d{1,2})", txt)
    return parse_dl(m[1]) if m else None


# ---------------------------------------------------------------- main
def dl_date(dl):
    try:
        return date.fromisoformat(dl[:10])
    except Exception:
        return None


# ---- 출력 축소용 사전 제외 (보수적: 애매하면 유지) ----
_HANGUL = re.compile(r"[가-힣]")
_KOREA = re.compile(r"korea|seoul|한국|서울|국내|부산|대구|인천|광주|대전|울산|세종|경기|강원|충[남북청]|전[남북라]|경[남북상]|제주|온라인", re.I)
_OVERSEAS = re.compile(
    r"buenos aires|tokyo|osaka|kyoto|japan|singapore|san francisco|silicon valley|\bSF\b|"
    r"new york|austin|boston|seattle|chicago|miami|london|berlin|munich|paris|amsterdam|zurich|"
    r"barcelona|madrid|rome|milan|stockholm|dublin|europe|\bUK\b|\bUSA\b|germany|france|"
    r"bangalore|bengaluru|mumbai|dubai|IIT |jain univ|india|vietnam|jakarta|indonesia|bangkok|"
    r"thailand|malaysia|kuala lumpur|manila|philippines|taiwan|taipei|hong kong|china|shanghai|"
    r"beijing|sydney|melbourne|australia|toronto|vancouver|montreal|canada|nairobi|lagos|cairo|"
    r"istanbul|mexico|brazil|sao paulo|tel aviv|israel|"
    r"해외|일본|도쿄|오사카|중국|상하이|베이징|대만|타이베이|홍콩|싱가포르|미국|실리콘밸리|"
    r"샌프란시스코|뉴욕|보스턴|시애틀|유럽|영국|런던|독일|베를린|뮌헨|프랑스|파리|호주|시드니|"
    r"캐나다|토론토|베트남|태국|인도네시아|말레이시아|필리핀",
    re.I,
)
_STRONG = re.compile(r"(?<![A-Za-z])(AI|A\.I|LLM|GPT|RAG|MCP|SW|CTF|API|IoT|XR|IT)(?![a-z])|인공지능|생성형|에이전트|해커톤|hackathon|datathon|데이터|소프트웨어|코딩|바이브|개발|프로그래밍|알고리즘|머신러닝|딥러닝|로봇|드론|앱|어플|보안|jam|프롬프|창업|서비스기획|게임|메타버스|블록체인|클라우드", re.I)
_DESIGN = re.compile(
    r"디자인|사진|포스터|캐릭터|수기|에세이|로고|레터링|명칭|건축|미술|단편영화|보드게임|원고|출판|"
    r"(?<![가-힣])시\s*(공모|대회)|웹툰|슬로건|네이밍|논문|PR\s*아이디어|"
    r"영상\s*(공모|콘테스트|제)|숏폼|UCC|브이로그|vlog|카드뉴스|인스타툰|이모티콘|굿즈|표어|백일장|"
    r"독후감|수필|웹소설|만화|일러스트|캘리그라피|작곡|음원",
    re.I,
)
_IDEA = re.compile(r"아이디어|정책\s*제안|안전제안|제안\s*공모|명칭")
_EVENT = re.compile(r"컨퍼런스|conference|박람회|세미나|강연|부트캠프|아카데미|입주기업|교정\s*서비스|이벤트|사업자\s*모집|배분사업|설명회|특강|워크숍|오리엔테이션")
_CONTESTW = re.compile(r"공모|대회|경진|해커톤|챌린지|hackathon|콘테스트|어워드|jam", re.I)
_OTHERUNI_TITLE = re.compile(r"(?!예시)[가-힣]{2,}(?:대학교|대학|대)\s*(?:재학생|학부생|학생)\s*(?:전용|대상|만)?|(?!예시)[가-힣]{2,}(?:대학교|대)\s*(?:재학생|학부생|교내)")
_OTHERUNI_HOST = re.compile(r"(?!예시)[가-힣]{2,}(?:대학교|대학)")


def drop_reason(it):
    t, h = it["title"], it.get("host") or ""
    th = t + " " + h
    if _OVERSEAS.search(th) and not re.search(r"korea|seoul|한국|서울|국내", t, re.I):
        return "해외"
    if "univ" in it["src"] or "예시" in t or "예시" in h:
        return "행사·교육" if _EVENT.search(t) and not _CONTESTW.search(t) else None
    if _OTHERUNI_TITLE.search(t):
        return "타학교전용"
    if _OTHERUNI_HOST.search(h) and re.search(r"교내|재학생|학부생|학생\s*(?:전용|대상)", t):
        return "타학교전용"
    if not _HANGUL.search(th) and not _KOREA.search(th) and not re.search(r"hack:?on|AI Builders|dev korea|해커온", th, re.I):
        return "해외"
    if _EVENT.search(t) and not _CONTESTW.search(t):
        return "행사·교육"
    if (_DESIGN.search(t) or _IDEA.search(t)) and not _STRONG.search(t):
        return "비AI디자인"
    return None


def short_url(u):
    u = re.sub(r"([?&])(utm_[a-z]+|fbclid|gclid|ref|source|trk)=[^&#]*", r"\1", u)
    u = re.sub(r"[?&]+(?=&|#|$)", "", u).replace("?&", "?")
    return u


def main():
    global USE_PROXY
    warn = None
    if probe_proxy():
        USE_PROXY = True
    else:
        warn = "경고: SOCKS5 프록시(127.0.0.1:1080) 불가 -> 직접 연결로 폴백 (한국 IP 제한 사이트 실패 가능)"

    for name, fn in SITES:
        STATUS[name] = [0, None]
        if time.time() - T0 > TOTAL_BUDGET_S:
            STATUS[name][1] = "시간예산 초과로 건너뜀"
            continue
        try:
            fn()
        except Exception as e:
            msg = str(e).strip().splitlines()[0][:70] if str(e).strip() else type(e).__name__
            STATUS[name][1] = msg if not isinstance(e, subprocess.TimeoutExpired) else "timeout"

    # drop expired
    kept = []
    for it in ITEMS:
        d = dl_date(it["dl"]) if it["dl"] else None
        if d and d < TODAY:
            continue
        kept.append(it)
    # dedupe by normalized title (prefer one with deadline)
    by = {}
    for it in kept:
        k = norm(it["title"])
        if not k:
            continue
        if k in by:
            cur = by[k]
            if not cur["dl"] and it["dl"]:
                it["alt"] = cur.get("alt", [])
                by[k] = it
            if not cur.get("host") and it.get("host"):
                by[k]["host"] = it["host"]
            by[k].setdefault("srcs", set()).add(it["src"])
            by[k]["srcs"].add(cur["src"])
        else:
            it["srcs"] = {it["src"]}
            by[k] = it

    # state
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    try:
        with open(STATE, encoding="utf-8") as f:
            state = json.load(f)
        if not isinstance(state, dict):
            state = {}
    except Exception:
        state = {}
    today_s = TODAY.isoformat()
    for k, it in by.items():
        if k not in state:
            state[k] = {"first_seen": today_s, "title": it["title"][:80]}
        it["new"] = state[k]["first_seen"] == today_s

    # detail fetch for NEW items lacking deadline
    nd = 0
    for k, it in by.items():
        if nd >= MAX_DETAIL or time.time() - T0 > TOTAL_BUDGET_S:
            break
        if it["new"] and not it["dl"] and it["src"] in DETAIL_SITES:
            nd += 1
            try:
                it["dl"] = detail_deadline(it)
            except Exception:
                pass
    # re-drop expired after detail
    final = {}
    for k, it in by.items():
        d = dl_date(it["dl"]) if it["dl"] else None
        if d and d < TODAY:
            continue
        final[k] = it

    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=0)
    os.replace(tmp, STATE)

    items = sorted(final.values(), key=lambda i: (i["dl"] is None, i["dl"] or "", i["title"]))

    lines = ["# 공모전 수집 %s KST (프록시 %s, %.0fs)" % (NOW.strftime("%Y-%m-%d %H:%M"),
                                                       "사용" if USE_PROXY else "미사용", time.time() - T0)]
    if warn:
        lines.append(warn)
    lines.append("## 사이트 상태")
    for name, _ in SITES:
        c, why = STATUS[name]
        if why and c == 0:
            lines.append("%s | 실패/미지원 | %s" % (name, why))
        elif why:
            lines.append("%s | ok %d건 | 일부 실패: %s" % (name, c, why))
        else:
            lines.append("%s | ok %d건 | -" % (name, c))
    DROPS = {}
    _kept = []
    DROPPED = []
    for i in items:
        r = drop_reason(i)
        if r:
            DROPS[r] = DROPS.get(r, 0) + 1
        if r in ("해외", "비AI디자인", "타학교전용"):
            DROPPED.append((r, i["title"]))
        else:
            i["tag"] = ("[%s]" % r) if r else ""
            _kept.append(i)
    items = _kept
    if os.environ.get("CONTEST_DROPLOG"):
        with open(os.environ["CONTEST_DROPLOG"], "w", encoding="utf-8") as f:
            json.dump(DROPPED, f, ensure_ascii=False)
    nn = sum(1 for i in items if i["new"])
    lines.append("## 항목 %d건 (NEW %d / SEEN %d), 마감 오름차순, 상세조회 %d회" % (len(items), nn, len(items) - nn, nd))
    lines.append("제외(사전필터): " + ", ".join("%s %d" % (k, DROPS.get(k, 0)) for k in ("해외", "비AI디자인", "타학교전용")) + " / 표시만(제목 앞 태그): " + ", ".join("%s %d" % (k, DROPS.get(k, 0)) for k in ("행사·교육",)))
    head = "\n".join(lines)
    body = []
    for it in items:
        dl = it["dl"] or "미상"
        srcs = "+".join(sorted(it["srcs"])) if len(it.get("srcs", ())) > 1 else it["src"]
        if it["new"]:
            body.append("[NEW]%s %s | %s | 마감 %s | %s | %s" % (
                it.get("tag", ""), it["title"][:110], it["host"][:40] or "-", dl, srcs, short_url(it["url"])))
        else:
            body.append("[SEEN]%s %s | %s" % (it.get("tag", ""), it["title"][:110], dl))
    budget = OUT_CAP - len(head) - 120
    keep = [True] * len(items)
    total = sum(len(b) + 1 for b in body)
    # 초과 시 마감이 먼 SEEN부터, 그다음 먼 NEW부터 제외
    for want_new in (False, True):
        for idx in range(len(items) - 1, -1, -1):
            if total <= budget:
                break
            if keep[idx] and items[idx]["new"] == want_new:
                keep[idx] = False
                total -= len(body[idx]) + 1
    shown_lines = [b for b, k in zip(body, keep) if k]
    out = head + "".join("\n" + b for b in shown_lines)
    if len(shown_lines) < len(body):
        out += "\n... (출력 상한으로 마감 먼 %d건 생략)" % (len(body) - len(shown_lines))
    print(out)


if __name__ == "__main__":
    main()
