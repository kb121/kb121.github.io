#!/usr/bin/env python3
"""Generate kitzski.html: KitzSki weather, snow and lift/piste status (daily, via GitHub Actions).

Sources (read-only, public):
  - Open-Meteo forecast API (valley ~760 m, mountain ~1900 m)
  - kitzski.at snow report page (server-rendered HTML)
  - kitzski.at live-data and facility endpoints used by its own status pages
Fields that cannot be read are shown as "未获取". Nothing is invented.
Stops updating after TRIP_DATE.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
TRIP_DATE = dt.date(2026, 12, 22)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT_HTML = os.path.join(ROOT, "kitzski.html")
FORECAST_HISTORY = os.path.join(HERE, "forecast_history.json")
WEATHER_CACHE = os.path.join(HERE, "weather_cache.json")
NA = "未获取"
UA = "Mozilla/5.0 (compatible; kitzski-daily-page/1.0; +https://www.hzhuang.org/)"

LAT, LON = 47.446, 12.392
OM_URL = "https://api.open-meteo.com/v1/forecast"
KS = "https://www.kitzski.at"
SNOW_REPORT = KS + "/en/current-info/kitzski-snow-report.html"
LIVEDATA = KS + "/webapi/ski/livedata"
FACILITIES = KS + "/webapi/micadoweb"

WMO = {
    0: "晴", 1: "大致晴", 2: "多云", 3: "阴", 45: "雾", 48: "冻雾",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨", 56: "冻毛毛雨", 57: "强冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪",
    80: "小阵雨", 81: "阵雨", 82: "强阵雨", 85: "小阵雪", 86: "大阵雪",
    95: "雷暴", 96: "雷暴伴冰雹", 99: "强雷暴伴冰雹",
}
WEEK = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
QUALITY = {
    "pulverschnee": "粉雪", "griffig": "抓地好", "hart": "硬雪", "firn": "春季粒雪",
    "nassschnee": "湿雪", "sulz": "融冻雪", "kunstschnee": "人造雪", "eisig": "结冰",
    "pulver": "粉雪", "frühjahrsschnee": "春雪", "pistenschnee": "压实雪道雪",
}
AVALANCHE = {1: "低 Low", 2: "中等 Moderate", 3: "显著 Significant", 4: "高 High", 5: "极高 Very high"}


def now_berlin():
    return dt.datetime.now(TZ)


def fetch(url, params=None, timeout=30, retries=4):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en,de;q=0.8"})
    wait = 20
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == retries - 1:
                raise
        except urllib.error.URLError:
            if attempt == retries - 1:
                raise
        print(f"retry {url.split('?')[0]} in {wait}s")
        time.sleep(wait)
        wait *= 2


def stamp():
    return now_berlin().strftime("%Y-%m-%d %H:%M")


# ---------- Open-Meteo ----------
TARGET_DAYS = [TRIP_DATE - dt.timedelta(days=n) for n in (3, 2, 1, 0)]  # 19, 20, 21, 22 Dec


def get_weather_both(today):
    """One request for valley (760 m) and mountain (1900 m): last 3 days + forecast up to the trip day."""
    fdays = max(3, min(16, (TRIP_DATE - today).days + 1))
    params = {
        "latitude": f"{LAT},{LAT}", "longitude": f"{LON},{LON}", "elevation": "760,1900",
        "past_days": 3, "forecast_days": fdays, "timezone": "Europe/Berlin",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,"
                 "wind_speed_10m_max,wind_gusts_10m_max,precipitation_probability_max",
        "hourly": "snow_depth,freezing_level_height",
    }
    data = json.loads(fetch(OM_URL, params))
    if isinstance(data, dict):
        data = [data]
    read = stamp()
    return [parse_weather(j, read) for j in data]


def _daily_get(d, key, i):
    arr = d.get(key)
    return arr[i] if arr and i < len(arr) else None


def parse_weather(j, read):
    d = j["daily"]
    h = j.get("hourly") or {}
    noon_depth, fz = {}, {}
    for idx, t in enumerate(h.get("time", [])):
        day, hour = t[:10], int(t[11:13])
        if hour == 12 and h.get("snow_depth"):
            noon_depth[day] = h["snow_depth"][idx]
        if 9 <= hour <= 15 and h.get("freezing_level_height"):
            v = h["freezing_level_height"][idx]
            if v is not None:
                fz.setdefault(day, []).append(v)
    days = {}
    for i, day in enumerate(d["time"]):
        days[day] = {
            "date": day,
            "code": _daily_get(d, "weather_code", i),
            "tmax": _daily_get(d, "temperature_2m_max", i),
            "tmin": _daily_get(d, "temperature_2m_min", i),
            "precip": _daily_get(d, "precipitation_sum", i),
            "pprob": _daily_get(d, "precipitation_probability_max", i),
            "snow": _daily_get(d, "snowfall_sum", i),
            "wind": _daily_get(d, "wind_speed_10m_max", i),
            "gust": _daily_get(d, "wind_gusts_10m_max", i),
            "depth": noon_depth.get(day),
            "freeze": round(sum(fz[day]) / len(fz[day])) if fz.get(day) else None,
        }
    return {"days": days, "read": read}


def html_tokens(page):
    text = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    text = re.sub(r"<(script|style)\b.*?</\1>", "", text, flags=re.S | re.I)
    parts = re.split(r"<[^>]+>", text)
    return [html.unescape(p).strip() for p in parts if html.unescape(p).strip()]


def parse_snow_report(page):
    toks = html_tokens(page)
    try:
        start = next(i for i, t in enumerate(toks) if t.lower() == "current snow report")
    except StopIteration:
        start = 0
    toks = toks[start:start + 80]
    labels = {
        "quality": "quality of the slopes",
        "last_snowfall": "last snowfall",
        "slope_mtn": "slope snow depth mountain",
        "slope_valley": "slope snow depth valley",
        "nature_mtn": "nature snow level mountain",
        "town": "snow depth town",
        "temp_mtn": "temperature mountain",
        "temp_valley": "temperature valley",
        "new_snow": "new snow",
    }
    out = {}
    for key, lab in labels.items():
        for i, t in enumerate(toks):
            if t.lower() == lab and i + 1 < len(toks):
                out[key] = toks[i + 1]
                break
    for k in ("slope_mtn", "slope_valley", "nature_mtn", "town", "new_snow", "temp_mtn", "temp_valley"):
        if k in out:
            m = re.match(r"^\s*([-−]?\d+(?:[.,]\d+)?)\s*(?:cm|°\s*C)?\s*$", out[k])
            out[k] = m.group(1).replace(",", ".").replace("−", "-") if m else None
    if "last_snowfall" in out and not re.match(r"^\d{1,2}\.\d{1,2}\.\d{4}$", out["last_snowfall"]):
        out["last_snowfall"] = None
    m = re.search(r"Today\s*(?:</[^>]+>\s*<[^>]+>\s*)*(\d{2}\.\d{2}\.\d{4})", page, flags=re.I)
    if m:
        out["page_date"] = m.group(1)
    return {k: v for k, v in out.items() if v}


def get_snow_report():
    return parse_snow_report(fetch(SNOW_REPORT))


# ---------- kitzski.at live data / facilities (JSON) ----------
def get_livedata():
    j = json.loads(fetch(LIVEDATA, {"client": "https://sgm.kitzski.at", "lang": "de", "region": "KitzSki", "umbMessageType": "4"}))
    return {
        "avalanche": j.get("avalancheLevel"),
        "lifts_open": (j.get("lift") or {}).get("open"),
        "lifts_total": (j.get("lift") or {}).get("total"),
        "pistes_open": (j.get("pists") or {}).get("open"),
        "pistes_total": (j.get("pists") or {}).get("total"),
        "snow_height": j.get("snowHeight"),
    }


def get_facilities(kind):
    j = json.loads(fetch(FACILITIES, {
        "api": "SkigebieteManager/Micado.SkigebieteManager.Plugin.FacilityApi/ListFacilities.api",
        "extensions": "o", "client": "https://sgm.kitzski.at", "lang": "en", "location": "",
        "omitClosed": "0", "region": "kitzski", "season": "winter", "type": kind,
    }))
    return j.get("count") or {}, j.get("facilities") or []


def get_status():
    res = {"read": stamp()}
    errors = []
    try:
        res.update({k: v for k, v in get_livedata().items() if v is not None})
    except Exception as e:  # noqa: BLE001
        errors.append(f"livedata: {e}")
    try:
        cnt, fac = get_facilities("lift")
        res["lift_count"] = cnt
        res["lifts_closed"] = [
            {"name": f.get("title") or f.get("identifier") or "?",
             "from": (f.get("operatingDateFrom") or "")[:10]}
            for f in fac if f.get("status") != 1
        ]
    except Exception as e:  # noqa: BLE001
        errors.append(f"lifts: {e}")
    try:
        cnt, fac = get_facilities("piste")
        res["piste_count"] = cnt
        by = {}
        for f in fac:
            t = f.get("typename") or f.get("type") or "?"
            o, a = by.get(t, (0, 0))
            by[t] = (o + (1 if f.get("status") == 1 else 0), a + 1)
        res["piste_by_type"] = by
    except Exception as e:  # noqa: BLE001
        errors.append(f"pistes: {e}")
    res["errors"] = errors
    return res


# ---------- rendering ----------
def esc(x):
    return html.escape(str(x))


def num(v, nd=1, unit=""):
    if v is None:
        return NA
    try:
        f = float(v)
    except (TypeError, ValueError):
        return NA
    s = f"{f:.{nd}f}" if nd else f"{round(f):d}"
    return s.replace("-", "−") + unit


def cm_from_m(v):
    return NA if v is None else f"{round(v * 100):d}"


def weekday(d):
    return WEEK[(d if isinstance(d, dt.date) else dt.date.fromisoformat(d)).weekday()]


def stat(k, v, extra=""):
    return f'<div class="stat"><div class="k">{k}</div><div class="v">{v}</div>{extra}</div>'


def pct(o, t):
    try:
        return max(0.0, min(100.0, 100.0 * float(o) / float(t)))
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


TYPE_ZH = {"beginner": "初级", "intermediate": "中级", "expert": "高级", "ski route": "野雪路线",
           "easy-piste": "初级", "medium-piste": "中级", "difficult-piste2": "高级", "skiroute": "野雪路线"}


def day_label(d, today):
    s = f"{d.month}-{d.day:02d} {weekday(d)}"
    if d < today:
        return s + "（已过，模型实况）"
    if d == today:
        return s + "（今天）"
    return s + f"（还有 {(d - today).days} 天）"


RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82}


def rate_day(x, prev):
    """Ski rating 1–5 for one day from the mountain (~1900 m) forecast. Returns (stars, reasons)."""
    if not x:
        return None, []
    score, why = 3.0, []
    fresh = (x.get("snow") or 0) + ((prev or {}).get("snow") or 0)
    if fresh >= 20:
        score += 1.5; why.append(f"前一天+当天新雪 {fresh:.0f} cm")
    elif fresh >= 8:
        score += 1; why.append(f"前一天+当天新雪 {fresh:.0f} cm")
    elif fresh >= 3:
        score += 0.5; why.append(f"少量新雪 {fresh:.0f} cm")
    code = x.get("code")
    if code in (0, 1):
        score += 1; why.append("晴")
    elif code == 2:
        score += 0.5; why.append("少云")
    elif code in (45, 48):
        score -= 1; why.append("有雾，能见度差")
    elif code in (75, 86):
        score -= 1; why.append("大雪，能见度差")
    elif code in (73, 85):
        score -= 0.5; why.append("下雪，能见度一般")
    elif code in RAIN_CODES:
        score -= 1.5; why.append("山上下雨")
    elif code is not None and code >= 95:
        score -= 2; why.append("雷暴")
    gust = x.get("gust")
    if gust is not None:
        if gust >= 70:
            score -= 2; why.append(f"阵风 {gust:.0f} km/h，缆车可能停")
        elif gust >= 50:
            score -= 1; why.append(f"阵风 {gust:.0f} km/h，风大")
    tmax, tmin = x.get("tmax"), x.get("tmin")
    if tmax is not None and tmax > 4:
        score -= 1; why.append(f"偏暖（最高 {tmax:.0f} °C），雪会变软变湿")
    elif tmax is not None and tmax > 1:
        score -= 0.5; why.append(f"最高 {tmax:.0f} °C，下午雪会软")
    if tmin is not None and tmin < -15:
        score -= 0.5; why.append(f"很冷（最低 {tmin:.0f} °C）")
    fz, pr = x.get("freeze"), x.get("precip")
    if fz is not None and fz > 2000 and (pr or 0) >= 1 and code not in RAIN_CODES:
        score -= 1; why.append(f"冻结高度约 {fz:.0f} m，可能雨夹雪")
    score = max(1.0, min(5.0, round(score * 2) / 2))
    return score, why


def stars_html(score, big=False):
    if score is None:
        return NA
    cls = "stars big" if big else "stars"
    return (f'<span class="{cls}" title="{score:g} / 5"><span class="on" style="width:{score / 5 * 100:.0f}%">★★★★★</span>'
            f'★★★★★</span> <small>{score:g}</small>')


def prev_of(w, d):
    return w["days"].get((d - dt.timedelta(days=1)).isoformat()) if w else None


def trip_card(wv, wm, today):
    """Highlight card for 22 Dec."""
    key = TRIP_DATE.isoformat()
    v = (wv or {}).get("days", {}).get(key)
    m = (wm or {}).get("days", {}).get(key)
    if not v and not m:
        return f'<section class="trip"><h2>12 月 22 日（周二）滑雪日预报</h2><div class="v">{NA}</div></section>'
    def g(x, k):
        return x.get(k) if x else None
    code = g(m, "code") if g(m, "code") is not None else g(v, "code")
    sc, why = rate_day(m, prev_of(wm, TRIP_DATE))
    rating = (f'<div class="rating">滑雪推荐 {stars_html(sc, big=True)}'
              f'<div class="k">{esc("；".join(why) if why else "条件一般，没有明显加分或扣分项")}</div></div>')
    grid = rating + '<div class="grid">'
    grid += stat("天气（山上）", esc(WMO.get(code, NA)),
                 f'<div class="k">降水概率 {num(g(m, "pprob"), 0, "%")}</div>')
    grid += stat("山上 约 1900 m", f'{num(g(m, "tmax"))} <small>/ {num(g(m, "tmin"))} °C</small>')
    grid += stat("山谷 约 760 m", f'{num(g(v, "tmax"))} <small>/ {num(g(v, "tmin"))} °C</small>')
    grid += stat("当天降雪（山上 / 山谷）", f'{num(g(m, "snow"))} <small>/ {num(g(v, "snow"))} cm</small>')
    grid += stat("当天降水（山上 / 山谷）", f'{num(g(m, "precip"))} <small>/ {num(g(v, "precip"))} mm</small>')
    grid += stat("冻结高度（白天平均）", f'{num(g(m, "freeze"), 0)} <small>m</small>' if g(m, "freeze") is not None else NA,
                 '<div class="k">低于约 1900 m 时山上偏冷、下雪</div>')
    grid += stat("山上风速 / 阵风", f'{num(g(m, "wind"), 0)} <small>/ {num(g(m, "gust"), 0)} km/h</small>')
    grid += stat("预计自然雪深（山上 / 山谷）", f'{cm_from_m(g(m, "depth"))} <small>/ {cm_from_m(g(v, "depth"))} cm</small>',
                 '<div class="k">模型估算，不是雪道雪深</div>')
    grid += "</div>"
    lead = (TRIP_DATE - today).days
    warn = "这是今天当天的短期预报。" if lead <= 0 else f"距今 {lead} 天的预报，越远越不准，7 天以上只看趋势。"
    return (f'<section class="trip"><h2>12 月 22 日（周二）滑雪日预报</h2>{grid}'
            f'<div class="src">{warn}</div></section>')


def forecast_table(w, today, with_rating=False):
    if not w:
        return NA
    rows = []
    for d in TARGET_DAYS:
        x = w["days"].get(d.isoformat())
        cls = "trip-row" if d == TRIP_DATE else ""
        rate_td = ""
        if with_rating:
            sc, _ = rate_day(x, prev_of(w, d))
            rate_td = f"<td>{stars_html(sc)}</td>"
        if not x:
            rows.append(f'<tr class="{cls}"><td>{esc(day_label(d, today))}</td>{rate_td}' + f"<td>{NA}</td>" * 7 + "</tr>")
            continue
        rows.append(
            f'<tr class="{cls}"><td>{esc(day_label(d, today))}</td>{rate_td}<td>{esc(WMO.get(x["code"], NA))}</td>'
            f'<td>{num(x["tmax"])} / {num(x["tmin"])}</td><td>{num(x["precip"])}'
            f'{"" if x["pprob"] is None else " <small>(" + num(x["pprob"], 0) + "%)</small>"}</td>'
            f'<td>{num(x["snow"])}</td><td>{num(x["freeze"], 0)}</td>'
            f'<td>{num(x["wind"], 0)} / {num(x["gust"], 0)}</td><td>{cm_from_m(x["depth"])}</td></tr>'
        )
    head = ("<tr><th>日期</th>" + ("<th>推荐</th>" if with_rating else "") + "<th>天气</th><th>最高/最低 °C</th>"
            "<th>降水 mm（概率）</th><th>降雪 cm</th><th>冻结高度 m</th><th>风/阵风 km/h</th><th>雪深 cm*</th></tr>")
    return '<div class="scroll"><table>' + head + "".join(rows) + "</table></div>"


def rating_list(wm):
    if not wm:
        return NA
    items = []
    for d in TARGET_DAYS:
        x = wm["days"].get(d.isoformat())
        sc, why = rate_day(x, prev_of(wm, d))
        items.append(f'<li><b>{d.month}-{d.day:02d} {weekday(d)}</b> {stars_html(sc)} '
                     f'<span class="k">{esc("；".join(why) if why else "条件一般")}</span></li>')
    return '<ul class="ratings">' + "".join(items) + "</ul>"


def past_strip(wm, today):
    if not wm:
        return NA
    parts = []
    for n in (3, 2, 1):
        d = today - dt.timedelta(days=n)
        x = wm["days"].get(d.isoformat())
        if x:
            parts.append(f'{d.month}-{d.day:02d} {esc(WMO.get(x["code"], ""))} {num(x["tmax"])}/{num(x["tmin"])} °C，雪 {num(x["snow"])} cm')
    return " · ".join(parts) if parts else NA


def change_table(fhist):
    """How the 22 Dec forecast (mountain) changed run by run, plus 19–22 total snowfall."""
    key = TRIP_DATE.isoformat()
    rows = []
    for run in sorted(fhist, reverse=True)[:10]:
        snap = fhist[run]
        m = (snap.get("mountain") or {}).get(key) or {}
        v = (snap.get("valley") or {}).get(key) or {}
        tot = [((snap.get("mountain") or {}).get(d.isoformat()) or {}).get("snow") for d in TARGET_DAYS]
        total = NA if any(t is None for t in tot) else num(sum(tot))
        prev = (snap.get("mountain") or {}).get((TRIP_DATE - dt.timedelta(days=1)).isoformat())
        sc, _ = rate_day(m, prev) if m else (None, [])
        rows.append(
            f'<tr><td>{esc(run[5:])}</td><td>{stars_html(sc)}</td><td>{esc(WMO.get(m.get("code"), NA))}</td>'
            f'<td>{num(m.get("tmax"))} / {num(m.get("tmin"))}</td><td>{num(m.get("snow"))}</td>'
            f'<td>{num(v.get("precip"))}</td><td>{num(m.get("freeze"), 0)}</td><td>{total}</td></tr>'
        )
    head = ("<tr><th>哪天的预报</th><th>22 日推荐</th><th>22 日天气</th><th>22 日山上 °C</th><th>22 日山上降雪 cm</th>"
            "<th>22 日山谷降水 mm</th><th>22 日冻结高度 m</th><th>19–22 日山上降雪合计 cm</th></tr>")
    return '<div class="scroll"><table>' + head + "".join(rows) + "</table></div>"


def current_block(snow, status, today):
    def cm(k):
        v = snow.get(k)
        return f"{esc(v)} cm" if v is not None else NA
    q = snow.get("quality")
    qhtml = NA if not q else f'{esc(QUALITY.get(q.lower(), q))} <small>{esc(q)}</small>'
    av = status.get("avalanche")
    lc = status.get("lift_count") or {}
    pc = status.get("piste_count") or {}
    lo = status.get("lifts_open", lc.get("open"))
    lt = status.get("lifts_total", lc.get("total"))
    po = status.get("pistes_open", pc.get("open"))
    ptot = status.get("pistes_total", pc.get("total"))
    km_open, km_total = pc.get("lengthOpen"), pc.get("length")
    km = NA if not km_open else (f'{float(km_open) / 1000:.1f} <small>/ {float(km_total) / 1000:.1f} km</small>'
                                 if km_total else f"{float(km_open) / 1000:.1f} km")
    g = '<div class="grid small">'
    g += stat("雪道雪深 山上 / 山谷", f'{cm("slope_mtn")} <small>/ {cm("slope_valley")}</small>')
    g += stat("自然雪深 山上", cm("nature_mtn"))
    g += stat("雪道状况", qhtml)
    g += stat("最近降雪", esc(snow["last_snowfall"]) if snow.get("last_snowfall") else NA)
    g += stat("缆车开放", NA if lo is None else f"{esc(lo)} <small>/ {esc(lt)}</small>",
              f'<div class="bar"><span style="width:{pct(lo, lt):.1f}%"></span></div>' if lo is not None else "")
    g += stat("雪道开放（条）", NA if po is None else f"{esc(po)} <small>/ {esc(ptot)}</small>",
              f'<div class="bar"><span style="width:{pct(po, ptot):.1f}%"></span></div>' if po is not None else "")
    g += stat("开放雪道长度", km)
    g += stat("雪崩等级", f"{esc(av)} <small>/ 5 {esc(AVALANCHE.get(av, ''))}</small>" if av else NA)
    g += "</div>"
    by = status.get("piste_by_type") or {}
    if by:
        g += '<div class="note">雪道分难度开放：' + esc(" · ".join(f"{TYPE_ZH.get(t, t)} {o}/{a}" for t, (o, a) in by.items())) + "</div>"
    closed = status.get("lifts_closed")
    if closed:
        upcoming = [c for c in closed if c["from"] and c["from"] > today]
        if upcoming:
            g += ('<div class="note">还没开季的缆车：' + " · ".join(
                esc(c["name"]) + f' ({esc(c["from"][5:])} 起)' for c in upcoming) + "</div>")
    return g


def render(now, wv, wm, snow, status, fhist, weather_err, snow_err):
    today = now.date()
    days_left = (TRIP_DATE - today).days
    countdown = "今天就是滑雪日" if days_left == 0 else f"距 12 月 22 日（周二）滑雪还有 {days_left} 天"
    wread = (wm or wv or {}).get("read", NA)
    if wv or wm:
        wsrc = f"来源：Open-Meteo 预报接口（{LAT} N, {LON} E，最佳模型组合），预报读取于 {wread}。"
        if (wm or {}).get("stale"):
            wsrc = f"本次读取 Open-Meteo 失败（{esc(wm['stale'])}），显示的是 {wread} 读到的预报。" + wsrc
    else:
        wsrc = f"Open-Meteo 未获取（{esc(weather_err)}）。"
    if snow or status.get("lifts_open") is not None:
        csrc = (f"来源：kitzski.at 雪况页和缆车/雪道状态（官网数据接口），读取于 {esc(status.get('read', NA))}。"
                "这些是当下状态，没有预报。")
    else:
        csrc = f"kitzski.at 未获取（{esc(snow_err)}）。"

    tpl = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    return (tpl
            .replace("{{UPDATED}}", esc(now.strftime("%Y-%m-%d %H:%M")))
            .replace("{{COUNTDOWN}}", esc(countdown))
            .replace("{{TRIP}}", trip_card(wv, wm, today))
            .replace("{{MTN_TABLE}}", forecast_table(wm, today, with_rating=True))
            .replace("{{RATINGS}}", rating_list(wm))
            .replace("{{VALLEY_TABLE}}", forecast_table(wv, today))
            .replace("{{WEATHER_SRC}}", wsrc)
            .replace("{{CHANGES}}", change_table(fhist) if fhist else NA)
            .replace("{{PAST}}", past_strip(wm, today))
            .replace("{{CURRENT}}", current_block(snow, status, today.isoformat()))
            .replace("{{CURRENT_SRC}}", csrc))


def main():
    now = now_berlin()
    if now.date() > TRIP_DATE and "--force" not in sys.argv:
        print(f"{now.date()} is after {TRIP_DATE}; not updating.")
        return 0
    errs = []
    wv = wm = None
    weather_err = snow_err = ""
    fresh = False
    try:
        wv, wm = get_weather_both(now.date())
        fresh = True
        with open(WEATHER_CACHE, "w", encoding="utf-8") as f:
            json.dump({"valley": wv, "mountain": wm}, f, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        weather_err = str(e)[:120]
        errs.append("weather: " + weather_err)
        if os.path.exists(WEATHER_CACHE):
            with open(WEATHER_CACHE, encoding="utf-8") as f:
                cache = json.load(f)
            m = cache.get("mountain") or {}
            if isinstance(m.get("days"), dict) and m.get("read", "")[:10] >= (now.date() - dt.timedelta(days=1)).isoformat():
                wv, wm = cache["valley"], m
                wv["stale"] = wm["stale"] = weather_err
    try:
        snow = get_snow_report()
        if not snow:
            snow_err = "页面结构变了，没找到字段"
    except Exception as e:  # noqa: BLE001
        snow, snow_err = {}, str(e)[:120]
        errs.append("snow: " + snow_err)
    status = get_status()
    errs += status.get("errors", [])

    # forecast history: one snapshot per day (latest run of the day wins)
    fhist = {}
    if os.path.exists(FORECAST_HISTORY):
        with open(FORECAST_HISTORY, encoding="utf-8") as f:
            fhist = json.load(f)
    if fresh:
        keep = ("code", "tmax", "tmin", "precip", "snow", "freeze", "depth", "wind", "gust", "pprob")
        fhist[now.date().isoformat()] = {
            "read": wm["read"],
            "mountain": {d.isoformat(): {k: wm["days"].get(d.isoformat(), {}).get(k) for k in keep}
                         for d in TARGET_DAYS if d.isoformat() in wm["days"]},
            "valley": {d.isoformat(): {k: wv["days"].get(d.isoformat(), {}).get(k) for k in keep}
                       for d in TARGET_DAYS if d.isoformat() in wv["days"]},
        }
        with open(FORECAST_HISTORY, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(fhist.items())), f, ensure_ascii=False, indent=1)
            f.write("\n")

    page = render(now, wv, wm, snow, status, fhist, weather_err, snow_err)
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(page)
    for e in errs:
        print("WARN", e)
    print("written", OUT_HTML)
    return 0


if __name__ == "__main__":
    sys.exit(main())
