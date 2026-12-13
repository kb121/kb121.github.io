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
HISTORY = os.path.join(HERE, "history.json")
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
def get_weather_both():
    """One request for valley (760 m) and mountain (1900 m), to stay gentle on the API."""
    params = {
        "latitude": f"{LAT},{LAT}", "longitude": f"{LON},{LON}", "elevation": "760,1900",
        "past_days": 3, "forecast_days": 3, "timezone": "Europe/Berlin",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,wind_speed_10m_max",
        "current": "temperature_2m,weather_code,wind_speed_10m,snow_depth",
        "hourly": "snow_depth",
    }
    data = json.loads(fetch(OM_URL, params))
    if isinstance(data, dict):
        data = [data]
    read = stamp()
    return [parse_weather(j, read) for j in data]


def parse_weather(j, read):
    d = j["daily"]
    depth = {}
    for t, v in zip(j["hourly"]["time"], j["hourly"]["snow_depth"]):
        if t.endswith("T12:00"):
            depth[t[:10]] = v
    days = []
    for i, day in enumerate(d["time"]):
        days.append({
            "date": day,
            "code": d["weather_code"][i],
            "tmax": d["temperature_2m_max"][i],
            "tmin": d["temperature_2m_min"][i],
            "precip": d["precipitation_sum"][i],
            "snow": d["snowfall_sum"][i],
            "wind": d["wind_speed_10m_max"][i],
            "depth": depth.get(day),
        })
    return {"current": j.get("current", {}), "days": days, "read": read}


# ---------- kitzski.at snow report (HTML) ----------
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
    s = s.replace("-", "−")
    return s + unit


def weekday(datestr):
    return WEEK[dt.date.fromisoformat(datestr).weekday()]


def weather_table(days, today):
    rows = []
    for d in days:
        cls, label = "", f"{d['date'][5:]} {weekday(d['date'])}"
        if d["date"] == today:
            cls, label = "today", f"{d['date'][5:]} 今天"
        elif d["date"] > today:
            cls, label = "fc", f"{d['date'][5:]} {weekday(d['date'])} 预报"
        depth = NA if d["depth"] is None else f"{round(d['depth'] * 100):d}"
        rows.append(
            f'<tr class="{cls}"><td>{esc(label)}</td><td>{esc(WMO.get(d["code"], NA))}</td>'
            f'<td>{num(d["tmax"])} / {num(d["tmin"])}</td><td>{num(d["precip"])}</td>'
            f'<td>{num(d["snow"])}</td><td>{depth}</td></tr>'
        )
    head = "<tr><th>日期</th><th>天气</th><th>最高/最低 °C</th><th>降水 mm</th><th>降雪 cm</th><th>雪深 cm*</th></tr>"
    return '<div class="scroll"><table>' + head + "".join(rows) + "</table></div>"


def stat(k, v, extra=""):
    return f'<div class="stat"><div class="k">{k}</div><div class="v">{v}</div>{extra}</div>'


def today_card(label, w, today):
    if not w:
        return stat(label, NA)
    day = next((d for d in w["days"] if d["date"] == today), None)
    c = w.get("current") or {}
    cur = f'{num(c.get("temperature_2m"))} °C <small>{esc(WMO.get(c.get("weather_code"), ""))}</small>' if c else NA
    sub = ""
    if day:
        sub = f'<div class="k">风 {num(c.get("wind_speed_10m"), 0)} km/h · 今日 {num(day["tmax"])} / {num(day["tmin"])} °C</div>'
    return stat(f"{label} · 现在", cur, sub)


def pct(o, t):
    try:
        return max(0.0, min(100.0, 100.0 * float(o) / float(t)))
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


TYPE_ZH = {"beginner": "初级", "intermediate": "中级", "expert": "高级", "ski route": "野雪路线",
           "easy-piste": "初级", "medium-piste": "中级", "difficult-piste2": "高级", "skiroute": "野雪路线"}


def render(now, wv, wm, snow, status, history, weather_err, snow_err):
    today = now.date().isoformat()
    days_left = (TRIP_DATE - now.date()).days
    countdown = "今天就是滑雪日" if days_left == 0 else f"距 12 月 22 日（周二）滑雪还有 {days_left} 天"

    # today weather
    dv = next((d for d in (wv or {}).get("days", []) if d["date"] == today), None)
    dm = next((d for d in (wm or {}).get("days", []) if d["date"] == today), None)
    today_html = '<div class="grid">' + today_card("山谷 约 760 m", wv, today) + today_card("山上 约 1900 m", wm, today)
    today_html += stat("今日降水（山谷 / 山上）",
                       f'{num(dv["precip"] if dv else None)} <small>/ {num(dm["precip"] if dm else None)} mm</small>')
    today_html += stat("今日新雪（山谷 / 山上）",
                       f'{num(dv["snow"] if dv else None)} <small>/ {num(dm["snow"] if dm else None)} cm</small>',
                       '<div class="k">模型估算</div>')
    today_html += "</div>"
    wread = (wm or wv or {}).get("read", NA)
    wsrc = f"来源：Open-Meteo 预报接口（{LAT} N, {LON} E），读取于 {wread}。" if (wv or wm) else f"Open-Meteo 未获取（{esc(weather_err)}）。"
    if wm and wm.get("stale"):
        wsrc = f"本次读取 Open-Meteo 失败（{esc(wm['stale'])}），下面是 {wread} 读到的数据，“今天”一行可能不是今天。" + wsrc

    # snow
    def cm(k):
        v = snow.get(k)
        return f"{esc(v)} cm" if v is not None else NA

    q = snow.get("quality")
    qhtml = NA if not q else f'{esc(QUALITY.get(q.lower(), q))} <small>{esc(q)}</small>'
    tm, tv = snow.get("temp_mtn"), snow.get("temp_valley")
    temp = NA if tm is None and tv is None else f'{esc(tm) if tm is not None else NA} <small>/ {esc(tv) if tv is not None else NA} °C</small>'
    av = status.get("avalanche")
    avh = stat("雪崩危险等级", f"{esc(av)} <small>/ 5</small>" if av else NA,
               f'<div class="k"><span class="tag t-warn">{esc(AVALANCHE.get(av, ""))}</span></div>' if av in AVALANCHE else "")
    new_snow = snow.get("new_snow")
    snow_html = '<div class="grid">'
    snow_html += stat("雪道雪深 · 山上", cm("slope_mtn"))
    snow_html += stat("雪道雪深 · 山谷", cm("slope_valley"))
    snow_html += stat("自然雪深 · 山上", cm("nature_mtn"))
    snow_html += stat("镇上雪深", cm("town"))
    snow_html += stat("雪道状况", qhtml)
    snow_html += stat("最近降雪", esc(snow["last_snowfall"]) if snow.get("last_snowfall") else NA)
    snow_html += stat("气温 山上 / 山谷", temp)
    snow_html += avh
    snow_html += stat("今日新雪（官网）", f"{esc(new_snow)} cm" if new_snow else NA,
                      "" if new_snow else '<div class="k">官网未单列</div>')
    snow_html += "</div>"
    if snow:
        pd = f"页面日期 {esc(snow['page_date'])}，" if snow.get("page_date") else ""
        snow_src = f"来源：kitzski.at 雪况页（KitzSki snow report），{pd}读取于 {esc(snow.get('read', NA))}。雪崩等级来自 kitzski.at 实时数据接口。"
    else:
        snow_src = f"kitzski.at 雪况页未获取（{esc(snow_err)}）。"

    # lifts and pistes
    lc = status.get("lift_count") or {}
    pc = status.get("piste_count") or {}
    lo = status.get("lifts_open", lc.get("open"))
    lt = status.get("lifts_total", lc.get("total"))
    po = status.get("pistes_open", pc.get("open"))
    ptot = status.get("pistes_total", pc.get("total"))
    by = status.get("piste_by_type") or {}
    by_txt = " · ".join(f"{TYPE_ZH.get(t, t)} {o}/{a}" for t, (o, a) in by.items())
    km_open = pc.get("lengthOpen")
    km_total = pc.get("length")
    km = NA if not km_open else f'{float(km_open) / 1000:.1f} <small>/ {float(km_total) / 1000:.1f} km</small>' if km_total else f"{float(km_open) / 1000:.1f} km"
    lift_html = '<div class="grid">'
    lift_html += stat("缆车 / 拖牵 开放", NA if lo is None else f"{esc(lo)} <small>/ {esc(lt)}</small>",
                      f'<div class="bar"><span style="width:{pct(lo, lt):.1f}%"></span></div>' if lo is not None else "")
    lift_html += stat("雪道 开放（条）", NA if po is None else f"{esc(po)} <small>/ {esc(ptot)}</small>",
                      (f'<div class="bar"><span style="width:{pct(po, ptot):.1f}%"></span></div>' if po is not None else "")
                      + (f'<div class="k">{esc(by_txt)}</div>' if by_txt else ""))
    lift_html += stat("开放雪道长度", km)
    lift_html += "</div>"
    closed = status.get("lifts_closed")
    if closed:
        items = " · ".join(esc(c["name"]) + (f' <span class="k">({esc(c["from"][5:])} 起)</span>' if c["from"] and c["from"] > today else "") for c in closed)
        lift_html += f'<h3>还关着的缆车（官网列表）</h3><div style="font-size:14px">{items}</div>'
    if lo is not None or po is not None:
        lift_src = (f"来源：kitzski.at 缆车与雪道状态（官网状态页背后的数据接口），读取于 {esc(status.get('read', NA))}。"
                    "开放数和总数取官网实时汇总；分难度和公里数取官网设施列表，两者偶尔差一条。")
    else:
        lift_src = "kitzski.at 缆车与雪道状态未获取。"

    # history
    hist_rows = []
    for h in sorted(history, key=lambda x: x["date"], reverse=True)[:14]:
        def g(k):
            v = h.get(k)
            return NA if v is None else esc(v)
        hist_rows.append(
            f'<tr><td>{esc(h["date"][5:])}</td><td>{g("slope_mtn")}</td><td>{g("slope_valley")}</td>'
            f'<td>{g("lifts_open")}/{g("lifts_total")}</td><td>{g("pistes_open")}/{g("pistes_total")}</td>'
            f'<td>{g("snow_mtn_model")}</td><td>{g("avalanche")}</td></tr>'
        )
    hist_html = ('<div class="scroll"><table><tr><th>日期</th><th>山上雪道 cm</th><th>山谷雪道 cm</th>'
                 '<th>缆车开放</th><th>雪道开放</th><th>山上新雪 cm*</th><th>雪崩等级</th></tr>'
                 + "".join(hist_rows) + "</table></div>")

    tpl = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    return (tpl
            .replace("{{UPDATED}}", esc(now.strftime("%Y-%m-%d %H:%M")))
            .replace("{{COUNTDOWN}}", esc(countdown))
            .replace("{{TODAY_TITLE}}", esc(f"今天天气 · {now.month} 月 {now.day} 日（{WEEK[now.weekday()]}）"))
            .replace("{{TODAY}}", today_html)
            .replace("{{WEATHER_SRC_TODAY}}", wsrc)
            .replace("{{MTN_TABLE}}", weather_table(wm["days"], today) if wm else NA)
            .replace("{{VALLEY_TABLE}}", weather_table(wv["days"], today) if wv else NA)
            .replace("{{WEATHER_SRC}}", wsrc)
            .replace("{{SNOW}}", snow_html)
            .replace("{{SNOW_SRC}}", snow_src)
            .replace("{{LIFTS}}", lift_html)
            .replace("{{LIFT_SRC}}", lift_src)
            .replace("{{HISTORY}}", hist_html))


def main():
    now = now_berlin()
    if now.date() > TRIP_DATE and "--force" not in sys.argv:
        print(f"{now.date()} is after {TRIP_DATE}; not updating.")
        return 0
    errs = []
    wv = wm = None
    weather_err = snow_err = ""
    try:
        wv, wm = get_weather_both()
        with open(WEATHER_CACHE, "w", encoding="utf-8") as f:
            json.dump({"valley": wv, "mountain": wm}, f, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        weather_err = str(e)[:120]
        errs.append("weather: " + weather_err)
        if os.path.exists(WEATHER_CACHE):
            with open(WEATHER_CACHE, encoding="utf-8") as f:
                cache = json.load(f)
            # only reuse a read from today or yesterday, and say so on the page
            if cache.get("mountain", {}).get("read", "")[:10] >= (now.date() - dt.timedelta(days=1)).isoformat():
                wv, wm = cache["valley"], cache["mountain"]
                wv["stale"] = wm["stale"] = weather_err
    try:
        snow = get_snow_report()
        if snow:
            snow["read"] = stamp()
        else:
            snow_err = "页面结构变了，没找到字段"
    except Exception as e:  # noqa: BLE001
        snow, snow_err = {}, str(e)[:120]
        errs.append("snow: " + snow_err)
    status = get_status()
    errs += status.get("errors", [])

    history = []
    if os.path.exists(HISTORY):
        with open(HISTORY, encoding="utf-8") as f:
            history = json.load(f)
    today = now.date().isoformat()
    dm = next((d for d in (wm or {}).get("days", []) if d["date"] == today), None)
    lc = status.get("lift_count") or {}
    pc = status.get("piste_count") or {}
    entry = {
        "date": today,
        "slope_mtn": snow.get("slope_mtn"),
        "slope_valley": snow.get("slope_valley"),
        "nature_mtn": snow.get("nature_mtn"),
        "lifts_open": status.get("lifts_open", lc.get("open")),
        "lifts_total": status.get("lifts_total", lc.get("total")),
        "pistes_open": status.get("pistes_open", pc.get("open")),
        "pistes_total": status.get("pistes_total", pc.get("total")),
        "snow_mtn_model": None if not dm or dm["snow"] is None else round(dm["snow"], 1),
        "avalanche": status.get("avalanche"),
    }
    old = next((h for h in history if h["date"] == today), None)
    if old:
        # keep earlier values where today's read failed
        for k, v in entry.items():
            if v is not None:
                old[k] = v
    else:
        history.append(entry)

    page = render(now, wv, wm, snow, status, history, weather_err, snow_err)
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(page)
    with open(HISTORY, "w", encoding="utf-8") as f:
        json.dump(sorted(history, key=lambda x: x["date"]), f, ensure_ascii=False, indent=1)
        f.write("\n")
    for e in errs:
        print("WARN", e)
    print("written", OUT_HTML)
    return 0


if __name__ == "__main__":
    sys.exit(main())
