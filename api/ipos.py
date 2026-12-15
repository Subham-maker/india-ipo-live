from http.server import BaseHTTPRequestHandler
import json
import time
import urllib.request
import http.cookiejar

# Simple 15-minute in-memory cache per warm serverless instance
_CACHE = {"ts": 0, "data": None}
CACHE_TTL = 900  # seconds

NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/market-data/all-upcoming-issues-ipo",
}


def fetch_nse_ipos():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = list(NSE_HEADERS.items())

    # 1. Warm up cookies from NSE homepage
    opener.open("https://www.nseindia.com", timeout=10).read()

    def get_json(url):
        resp = opener.open(url, timeout=10)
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


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        now = time.time()
        try:
            if _CACHE["data"] and (now - _CACHE["ts"] < CACHE_TTL):
                payload = _CACHE["data"]
            else:
                payload = fetch_nse_ipos()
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
