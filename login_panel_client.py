"""
login_panel_client.py — "Login Panel" connections.

Instead of an SMPP bind, RTX logs into ANOTHER provider's web panel with the
username/password saved in the admin panel, and reads the SMS/OTP rows from
its CDR page.

Only three things are taken from the remote panel:
      NUMBER  ·  CLI  ·  SMS (full message text)
Range, payout/rate, agent/client and IP always come from OUR own data —
the remote panel's values for those are ignored on purpose.

Standard library only (urllib + http.cookiejar + re) so nothing extra has to
be installed on the VPS.
"""

import gzip
import html
import io
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.cookiejar import CookieJar

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE          # these panels often have bad certs


# ── tiny HTML helpers (no BeautifulSoup dependency) ──────────────────────
def strip_tags(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _attr(tag, name):
    m = re.search(r"""%s\s*=\s*("([^"]*)"|'([^']*)'|([^\s>]+))""" % name, tag, re.I)
    if not m:
        return ""
    return html.unescape(m.group(2) or m.group(3) or m.group(4) or "")


def solve_captcha(text):
    """'12 + 8 = ?' -> '20'. Supports + - * / x × ÷."""
    if not text:
        return None
    t = html.unescape(str(text)).replace("×", "*").replace("÷", "/").replace("−", "-")
    t = re.sub(r"\bx\b", "*", t, flags=re.I)
    m = re.search(r"(-?\d+)\s*([+\-*/])\s*(-?\d+)", t)
    if not m:
        return None
    a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
    if op == "+":
        return str(a + b)
    if op == "-":
        return str(a - b)
    if op == "*":
        return str(a * b)
    if op == "/" and b:
        return str(a // b)
    return None


class PanelSession:
    """One logged-in session against a remote panel."""

    def __init__(self, login_url, username, password, timeout=20):
        self.login_url = login_url
        self.username = username
        self.password = password
        self.timeout = timeout
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            urllib.request.HTTPSHandler(context=_SSL))
        self.opener.addheaders = [
            ("User-Agent", UA),
            ("Accept", "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"),
            ("Accept-Language", "en-US,en;q=0.9"),
        ]
        self.logged_in = False

    # ── low level ────────────────────────────────────────────────────
    def open(self, url, data=None, referer=None, ajax=False):
        headers = {}
        if referer:
            headers["Referer"] = referer
        if ajax:
            headers["X-Requested-With"] = "XMLHttpRequest"
        body = urllib.parse.urlencode(data).encode() if data else None
        req = urllib.request.Request(url, data=body, headers=headers)
        with self.opener.open(req, timeout=self.timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
            return r.geturl(), raw.decode("utf-8", "replace")

    # ── login ────────────────────────────────────────────────────────
    def login(self):
        url, page = self.open(self.login_url)

        forms = re.findall(r"(?is)<form[^>]*>.*?</form>", page)
        form = max(forms, key=len) if forms else page
        inputs = re.findall(r"(?i)<input[^>]*>", form)

        data, user_f, pass_f, capt_f = {}, None, None, None
        for tag in inputs:
            name = _attr(tag, "name") or _attr(tag, "id")
            if not name:
                continue
            itype = (_attr(tag, "type") or "text").lower()
            blob = f"{name} {_attr(tag, 'id')} {_attr(tag, 'placeholder')}".lower()
            if itype == "password" or "pass" in blob:
                pass_f = pass_f or name
            elif re.search(r"capt|answer|secur|math|sum", blob):
                capt_f = capt_f or name
            elif re.search(r"user|login|email|uname|account", blob):
                user_f = user_f or name
            elif itype in ("hidden", "submit"):
                data[name] = _attr(tag, "value")
            elif itype in ("text", "") and not user_f:
                user_f = name

        data[user_f or "username"] = self.username
        data[pass_f or "password"] = self.password

        if capt_f:
            answer = solve_captcha(self._captcha_question(form, page, capt_f))
            if answer is None:
                raise RuntimeError("could not read the captcha question on the login page")
            data[capt_f] = answer

        action = _attr(form, "action") if forms else ""
        post_url = urllib.parse.urljoin(url, action) if action else url
        final_url, resp = self.open(post_url, data=data, referer=url)

        low = resp.lower()
        if re.search(r"""(?i)<input[^>]+type=["']?password""", resp) or \
                any(w in low for w in ("invalid", "incorrect", "wrong captcha", "authentication failed")):
            raise RuntimeError(self._error_text(resp))

        self.logged_in = True
        return True

    @staticmethod
    def _captcha_question(form, page, field):
        expr = re.compile(r"-?\d+\s*(?:[+\-*/]|x|×|÷)\s*-?\d+", re.I)
        # look just before the captcha input first — that is where the label is
        idx = form.find(field)
        if idx > 0:
            near = strip_tags(form[max(0, idx - 400):idx])
            m = expr.search(near)
            if m:
                return m.group(0)
        m = expr.search(strip_tags(form) or "")
        if m:
            return m.group(0)
        m = expr.search(strip_tags(page) or "")
        return m.group(0) if m else None

    @staticmethod
    def _error_text(resp):
        for chunk in re.findall(r"(?is)<(?:div|span|p|td|b|strong|font)[^>]*>(.*?)</", resp):
            txt = strip_tags(chunk)
            if txt and len(txt) < 120 and re.search(
                    r"invalid|incorrect|wrong|failed|expired|blocked|try again", txt, re.I):
                return txt
        return "panel rejected the login (check username / password / captcha)"

    # ── data ─────────────────────────────────────────────────────────
    def fetch_rows(self, data_url, limit=200):
        """Rows only — see fetch_table() if you also want the header names."""
        return self.fetch_table(data_url, limit)[1]

    def fetch_table(self, data_url, limit=200):
        """Return (headers, rows). headers are the remote table's column names."""
        if not self.logged_in:
            self.login()

        url, page = self.open(data_url, referer=self.login_url)
        if re.search(r"""(?i)<input[^>]+type=["']?password""", page):
            self.logged_in = False
            raise PermissionError("session expired — the panel returned its login page")

        headers = _table_headers(page)

        # METHOD 1 — DataTable feed (sAjaxSource)
        m = (re.search(r"""["']?sAjaxSource["']?\s*:\s*["']([^"']+)["']""", page) or
             re.search(r"""["']?ajax["']?\s*:\s*["']([^"']+)["']""", page))
        if m:
            src = urllib.parse.urljoin(url, html.unescape(m.group(1)))
            try:
                _, body = self.open(src + ("&" if "?" in src else "?") +
                                    urllib.parse.urlencode(self._dt_params(src, limit)),
                                    referer=url, ajax=True)
                payload = json.loads(body)
                rows = payload.get("aaData") or payload.get("data") or []
                if rows:
                    return headers, [[strip_tags(str(c)) for c in row] for row in rows[:limit]
                                     if isinstance(row, (list, tuple))]
            except (ValueError, urllib.error.URLError, urllib.error.HTTPError):
                pass                                   # fall through to the HTML table

        # METHOD 2 — plain HTML table (use the biggest one on the page)
        best = []
        for table in re.findall(r"(?is)<table[^>]*>.*?</table>", page):
            body = re.search(r"(?is)<tbody[^>]*>(.*?)</tbody>", table)
            trs = re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", body.group(1) if body else table)
            rows = []
            for tr in trs:
                cells = re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)
                if cells:
                    rows.append([strip_tags(c) for c in cells])
            if len(rows) > len(best):
                best = rows
        return headers, best[:limit]

    @staticmethod
    def _dt_params(url, limit):
        today = datetime.now().strftime("%Y-%m-%d")
        p = {"sEcho": 1, "iColumns": 9, "iDisplayStart": 0, "iDisplayLength": limit,
             "iSortCol_0": 0, "sSortDir_0": "desc", "iSortingCols": 1,
             "_": int(time.time() * 1000)}
        if "cdr" in url.lower() or "sms" in url.lower():
            p.update({"fdate1": f"{today} 00:00:00", "fdate2": f"{today} 23:59:59",
                      "frange": "", "fnum": "", "fcli": "", "fclient": "",
                      "fgdate": "", "fgmonth": "", "fgrange": "", "fgnumber": "",
                      "fgcli": "", "fg": 0})
        return p


def _table_headers(page):
    """Column names from the biggest table's <thead> on the page."""
    best = []
    for table in re.findall(r"(?is)<table[^>]*>.*?</table>", page):
        head = re.search(r"(?is)<thead[^>]*>(.*?)</thead>", table)
        if head:
            chunk = head.group(1)
        else:                                   # no <thead> — use the first row
            first = re.search(r"(?is)<tr[^>]*>(.*?)</tr>", table)
            chunk = first.group(1) if first else ""
        cells = re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", chunk)
        names = [strip_tags(c).lower() for c in cells]
        if len(names) > len(best):
            best = names
    return best


def map_by_headers(headers):
    """{'number': 3, 'cli': 4, 'message': 5, 'date': 0} from the remote header row."""
    mapping = {}
    for i, h in enumerate(headers or []):
        h = re.sub(r"[^a-z ]", "", h or "").strip()
        if not h:
            continue
        if "number" in h and "number" not in mapping:
            mapping["number"] = i
        elif h in ("cli", "sender", "sender id", "senderid", "from") and "cli" not in mapping:
            mapping["cli"] = i
        elif h in ("sms", "message", "text", "sms text", "content") and "message" not in mapping:
            mapping["message"] = i
        elif ("date" in h or "time" in h) and "date" not in mapping:
            mapping["date"] = i
    return mapping


# ── picking number / CLI / SMS out of a row ──────────────────────────────
_DIGITS = re.compile(r"^\+?\d[\d\s\-()]{6,}$")


def pick_fields(row, mapping=None):
    """
    Return {"number", "cli", "message", "date"} for one row.

    `mapping` (optional) = {"number": 1, "cli": 3, "message": 4, "date": 0}.
    Without it the columns are detected by shape, so panels whose column
    order differs still work.
    """
    cells = [str(c or "").strip() for c in row]
    out = {"number": "", "cli": "", "message": "", "date": ""}

    if mapping:
        for key, idx in mapping.items():
            if key in out and isinstance(idx, int) and 0 <= idx < len(cells):
                out[key] = cells[idx]
        if out["number"] or out["message"]:
            return out

    for c in cells:
        if not out["date"] and re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", c):
            out["date"] = c
        elif not out["number"] and _DIGITS.match(c) and len(re.sub(r"\D", "", c)) >= 8:
            out["number"] = re.sub(r"[^\d+]", "", c)
        elif " " in c and len(c) > max(12, len(out["message"])):
            out["message"] = c
    return out


def extract_otp(text):
    """Best-effort OTP out of a message body."""
    if not text:
        return ""
    patterns = [
        r"(?:verification\s*(?:code|pin)?|verify\s*code)\D{0,12}(\d[\d\s\-]{2,9}\d)",
        r"(?:otp|o\.t\.p)\D{0,12}(\d[\d\s\-]{2,9}\d)",
        r"(?:code|pin|password|passcode)\s*(?:is|:|=)?\D{0,6}(\d[\d\s\-]{2,9}\d)",
        r"\bG-(\d{4,8})\b",
        r"\b(\d{2,4}[\s\-]\d{2,4}(?:[\s\-]\d{2,4})?)\b",
        r"\b(\d{4,8})\b",
    ]
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            digits = re.sub(r"\D", "", m.group(1))
            if 4 <= len(digits) <= 8:
                return digits
    return ""
