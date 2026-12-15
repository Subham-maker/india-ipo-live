from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler
from html.parser import HTMLParser
import http.cookiejar
import json
import re
import time
import urllib.request

_CACHE = {"ts": 0, "data": None}
CACHE_TTL = 900  # 15 minutes
IST = timezone(timedelta(hours=5, minutes=30))

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_table = False
        self.in_tr = False
        self.in_cell = False
        self.tables = []
        self.curr_table = []
        self.curr_row = []
        self.curr_cell = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.in_table = True
            self.curr_table = []
        elif tag == "tr" and self.in_table:
            self.in_tr = True
            self.curr_row = []
        elif tag in ("td", "th") and self.in_tr:
            self.in_cell = True
            self.curr_cell = []

    def handle_data(self, data):
        if self.in_cell:
            self.curr_cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.in_cell:
            self.in_cell = False
            self.curr_row.append(" ".join("".join(self.curr_cell).split()))
        elif tag == "tr" and self.in_tr:
            self.in_tr = False
            if self.curr_row:
                self.curr_table.append(self.curr_row)
        elif tag == "table" and self.in_table:
            self.in_table = False
            if self.curr_table:
                self.tables.append(self.curr_table)


def _num(text, default=0.0):
    nums = re.findall(r"\d+(?:\.\d+)?", str(text or "").replace(",", ""))
    return float(nums[-1]) if nums else default


def _parse_ipo_date(s, default_year):
    if not s:
        return None
    s_clean = re.sub(r"[,'\-/]", " ", str(s).strip().lower())
    m = re.search(r"(\d{1,2})\s+([a-z]{3,9})(?:\s+(\d{2,4}))?", s_clean)
    if m:
        day = int(m.group(1))
        mon = MONTHS.get(m.group(2)[:3])
        yr_raw = m.group(3)
        yr = int(yr_raw) + (2000 if yr_raw and len(yr_raw) == 2 else 0) if yr_raw else default_year
        if mon:
            try:
                return date(yr, mon, day)
            except ValueError:
                return None
    m2 = re.search(r"([a-z]{3,9})\s+(\d{1,2})(?:\s+(\d{2,4}))?", s_clean)
    if m2:
        mon = MONTHS.get(m2.group(1)[:3])
        day = int(m2.group(2))
        yr_raw = m2.group(3)
        yr = int(yr_raw) + (2000 if yr_raw and len(yr_raw) == 2 else 0) if yr_raw else default_year
        if mon:
            try:
                return date(yr, mon, day)
            except ValueError:
                return None
    m3 = re.search(r"(\d{1,2})\s+(\d{1,2})\s+(\d{2,4})", s_clean)
    if m3:
        day, mon, yr_raw = int(m3.group(1)), int(m3.group(2)), m3.group(3)
        yr = int(yr_raw) + (2000 if len(yr_raw) == 2 else 0)
        try:
            return date(yr, mon, day)
        except ValueError:
            return None
    return None


def fetch_nse_ipos():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    headers = dict(BROWSER_HEADERS)
    headers["Referer"] = "https://www.nseindia.com/market-data/all-upcoming-issues-ipo"
    opener.addheaders = list(headers.items())

    opener.open("https://www.nseindia.com", timeout=5).read()

    def get_json(url):
        resp = opener.open(url, timeout=5)
        return json.loads(resp.read().decode("utf-8"))

    current_raw = get_json("https://www.nseindia.com/api/ipo-current-issue")
    upcoming_raw = get_json("https://www.nseindia.com/api/ipo-upcoming-issues")
    past_raw = get_json("https://www.nseindia.com/api/ipo-past-issues")

    return {
        "source": "NSE India Live API",
        "updatedAt": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "current": current_raw if isinstance(current_raw, list) else current_raw.get("data", []),
        "upcoming": upcoming_raw if isinstance(upcoming_raw, list) else upcoming_raw.get("data", []),
        "past": past_raw if isinstance(past_raw, list) else past_raw.get("data", []),
    }


def fetch_investorgain_ipos():
    today = datetime.now(IST).date()
    req = urllib.request.Request(
        f"https://www.investorgain.com/report/current-ipo/394/all/?year={today.year}",
        headers=BROWSER_HEADERS,
    )
    html = urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore")
    parser = TableParser()
    parser.feed(html)

    current, upcoming_dated, upcoming_undated, past = [], [], [], []
    for table in parser.tables:
        if len(table) < 2:
            continue
        headers = [h.lower() for h in table[0]]
        if not any("ipo" in h for h in headers):
            continue

        def col(row, keyword):
            for i, h in enumerate(headers):
                if keyword in h and i < len(row):
                    return row[i]
            return ""

        for row in table[1:]:
            name = col(row, "ipo")
            if not name:
                continue
            status = col(row, "status").lower()
            exch = col(row, "exchange") or "Mainboard"
            price_str = col(row, "price")
            price = _num(price_str, 100)
            lot = int(_num(col(row, "lot"), max(1, round(14500 / max(price, 1)))))
            size = _num(col(row, "size"), 500)
            open_dt_str = col(row, "open")
            close_dt_str = col(row, "close")

            open_d = _parse_ipo_date(open_dt_str, today.year)
            close_d = _parse_ipo_date(close_dt_str, today.year)

            item = {
                "companyName": name,
                "series": "SME" if "sme" in exch.lower() else "Mainboard",
                "issueStartDate": open_dt_str or "TBA",
                "issueEndDate": close_dt_str or "TBA",
                "issuePrice": price,
                "priceBand": price_str or str(price),
                "lotSize": lot,
                "issueSize": size,
                "noOfTimeOfSubscription": 1.0,
            }

            if close_d and close_d < today:
                past.append(item)
            elif open_d and close_d and open_d <= today <= close_d:
                current.append(item)
            elif open_d and open_d > today:
                upcoming_dated.append((open_d, item))
            elif "open" in status:
                current.append(item)
            elif "upcoming" in status and not close_d:
                upcoming_undated.append(item)
            elif status.startswith("l@") or "close" in status:
                past.append(item)

    upcoming_dated.sort(key=lambda x: x[0])
    upcoming = [x[1] for x in upcoming_dated[:20]] if upcoming_dated else upcoming_undated[:15]

    if not (current or upcoming or past):
        raise ValueError("No IPO rows parsed from InvestorGain")

    return {
        "source": "InvestorGain Live Feed",
        "updatedAt": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "current": current,
        "upcoming": upcoming,
        "past": past[:25],
    }


def fetch_bse_ipos():
    headers = dict(BROWSER_HEADERS)
    headers["Referer"] = "https://www.bseindia.com/"
    req = urllib.request.Request(
        "https://api.bseindia.com/BseIndiaAPI/api/IPODates/w",
        headers=headers,
    )
    raw = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8"))
    rows = raw if isinstance(raw, list) else raw.get("Table", [])
    current, upcoming = [], []
    for r in rows[:25]:
        name = r.get("Scrip_Name") or r.get("Company_Name") or ""
        if not name:
            continue
        item = {
            "companyName": name,
            "series": "SME" if "SME" in str(r.get("Category", "")).upper() else "Mainboard",
            "issueStartDate": r.get("Start_Dt", ""),
            "issueEndDate": r.get("End_Dt", ""),
            "issuePrice": _num(r.get("Offer_Price") or r.get("Price_Band"), 100),
            "priceBand": str(r.get("Price_Band") or "TBA"),
            "lotSize": int(_num(r.get("Bid_Lot"), 15)),
            "issueSize": _num(r.get("Issue_Size"), 500),
            "noOfTimeOfSubscription": 1.0,
        }
        status = str(r.get("Status", "")).lower()
        if "open" in status:
            current.append(item)
        else:
            upcoming.append(item)

    if not (current or upcoming):
        raise ValueError("Empty BSE IPO response")

    return {
        "source": "BSE India Live API",
        "updatedAt": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "current": current,
        "upcoming": upcoming,
        "past": [],
    }


def fetch_live_ipos():
    errors = []
    for fetcher in (fetch_nse_ipos, fetch_investorgain_ipos, fetch_bse_ipos):
        try:
            return fetcher()
        except Exception as exc:
            errors.append(f"{fetcher.__name__}: {exc}")
    raise RuntimeError(" | ".join(errors))


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        now = time.time()
        try:
            if _CACHE["data"] and (now - _CACHE["ts"] < CACHE_TTL):
                payload = _CACHE["data"]
            else:
                payload = fetch_live_ipos()
                _CACHE["data"] = payload
                _CACHE["ts"] = now

            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "s-maxage=900, stale-while-revalidate=300")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode("utf-8"))
        except Exception as exc:
            self.send_response(502)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(exc)}).encode("utf-8"))  
