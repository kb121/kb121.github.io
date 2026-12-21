#!/usr/bin/env python3
"""Generate sudelfeld.html: next 14 days snowboard star rating + snowfall (daily, via GitHub Actions).

Sources (public, read-only):
  - Open-Meteo forecast API, mountain point ~1450 m
  - Sudelfeld snow report (intermaps page embedded on sudelfeld.de/schneebericht)
Fields that cannot be read are shown as "未获取". Nothing is invented.
"""
import datetime as dt
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT_HTML = os.path.join(ROOT, "sudelfeld.html")
TEMPLATE = os.path.join(HERE, "template.html")
WEATHER_CACHE = os.path.join(HERE, "weather_cache.json")
NA = "未获取"
UA = "Mozilla/5.0 (compatible; sudelfeld-daily-page/1.0; +https://www.hzhuang.org/)"
LAT, LON, ELEV = 47.676, 12.06, 1450
DAYS = 14
OM_URL = "https://api.open-meteo.com/v1/forecast"
REPORT = "https://sdds4.intermaps.com/alpenplus/detail_sudelfeld.aspx"

WX = {0: "晴", 1: "晴间少云", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇", 51: "毛毛雨", 53: "毛毛雨",
      55: "毛毛雨", 56: "冻毛毛雨", 57: "冻毛毛雨", 61: "小雨", 63: "雨", 65: "大雨", 66: "冻雨", 67: "冻雨",
      71: "小雪", 73: "雪", 75: "大雪", 77: "米雪", 80: "阵雨", 81: "阵雨", 82: "大阵雨", 85: "阵雪",
      86: "大阵雪", 95: "雷暴", 96: "雷暴", 99: "雷暴"}
WD = "一二三四五六日"
QUALITY = {"pulverschnee": "粉雪", "griffig": "抓地好", "hart": "硬雪", "firn": "春季粒雪", "nassschnee": "湿雪",
           "sulz": "融冻雪", "kunstschnee": "人造雪", "eisig": "结冰", "pulver": "粉雪",
           "frühjahrsschnee": "春雪", "pistenschnee": "压实雪", "neuschnee": "新雪", "pappschnee": "黏雪"}


def now():
    return dt.datetime.now(TZ)


def fetch(url, params=None, timeout=30, retries=4):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "de,en;q=0.8"})
    wait = 15
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == retries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries - 1:
                raise
        print(f"retry {url.split('?')[0]} in {wait}s")
        time.sleep(wait)
        wait *= 2


# ---------- weather ----------
def get_weather():
    params = {"latitude": LAT, "longitude": LON, "elevation": ELEV, "timezone": "Europe/Berlin",
              "past_days": 1, "forecast_days": DAYS + 1,
              "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,"
                       "precipitation_probability_max,wind_speed_10m_max,wind_gusts_10m_max",
              "hourly": "freezing_level_height"}
    try:
        j = json.loads(fetch(OM_URL, params))
        if "daily" not in j:
            raise ValueError("no daily data")
        data = {"read": now().strftime("%Y-%m-%d %H:%M"), "json": j}
        with open(WEATHER_CACHE, "w") as f:
            json.dump(data, f)
        return data, False
    except Exception as e:  # fall back to the last good forecast
        print("weather fetch failed:", e)
        with open(WEATHER_CACHE) as f:
            return json.load(f), True


def days_from(j):
    d = j["daily"]
    out = []
    for i, t in enumerate(d["time"]):
        g = lambda k: (d.get(k) or [None] * (i + 1))[i]
        out.append({"date": dt.date.fromisoformat(t), "code": g("weather_code"), "tmax": g("temperature_2m_max"),
                    "tmin": g("temperature_2m_min"), "pr": g("precipitation_sum") or 0.0,
                    "sn": g("snowfall_sum") or 0.0, "gust": g("wind_gusts_10m_max") or 0.0})
    return out


def rate(prev, d):
    s, why = 3.0, []
    liquid = max(0.0, d["pr"] - d["sn"] / 0.7)
    fresh = (prev["sn"] if prev else 0.0) + d["sn"]
    if fresh >= 20:
        s += 1.5; why.append(f"两天新雪 {fresh:.0f} cm")
    elif fresh >= 8:
        s += 1; why.append(f"两天新雪 {fresh:.0f} cm")
    elif fresh >= 3:
        s += 0.5; why.append(f"两天新雪 {fresh:.0f} cm")
    c = d["code"]
    if c == 0:
        s += 1; why.append("晴")
    elif c in (1, 2):
        s += 0.5; why.append("少云")
    elif c in (45, 48):
        s -= 1; why.append("有雾，看不清")
    if c in (75, 86) or d["sn"] >= 15:
        s -= 1; why.append("大雪看不清")
    elif d["sn"] >= 1:
        s -= 0.5; why.append("边滑边下雪")
    if liquid >= 10:
        s -= 2; why.append(f"山上下雨约 {liquid:.0f} mm，雪会被泡")
    elif liquid >= 3:
        s -= 1.5; why.append(f"山上下雨约 {liquid:.0f} mm")
    elif liquid >= 1:
        s -= 0.5; why.append("有点小雨")
    if c is not None and c >= 95:
        s -= 2; why.append("雷暴")
    if d["gust"] >= 70:
        s -= 2; why.append(f"阵风 {d['gust']:.0f} km/h")
    elif d["gust"] >= 50:
        s -= 1; why.append(f"阵风 {d['gust']:.0f} km/h")
    if d["tmax"] is not None and d["tmax"] > 4:
        s -= 1; why.append("偏暖，下午雪软")
    elif d["tmax"] is not None and d["tmax"] > 1:
        s -= 0.5; why.append("略暖，下午雪偏软")
    if d["tmin"] is not None and d["tmin"] < -15:
        s -= 0.5; why.append("很冷")
    if liquid >= 3:
        why = [w for w in why if "新雪" not in w and "下雪" not in w]
    return max(1.0, min(5.0, round(s * 2) / 2)), liquid, why[:3]


def stars(s):
    return (f'<span class="st" title="{s:g} / 5"><span class="on" style="width:{s * 20:g}%">★★★★★</span>'
            f'★★★★★</span> <b>{s:g}</b>')


def wxtext(d, liquid):
    w = WX.get(d["code"], NA)
    if liquid >= 3 and "雪" in w:
        w = "雨夹雪" if d["sn"] >= 1 else "雨"
    return w


def fmt_t(v):
    return NA if v is None else str(round(v))


def build_rows(days, today):
    rows, tot, first = [], 0.0, None
    shown = [d for d in days if d["date"] >= today][:DAYS]
    for i, d in enumerate(shown):
        idx = days.index(d)
        prev = days[idx - 1] if idx > 0 else None
        s, liq, why = rate(prev, d)
        tot += d["sn"]
        first = first or d["date"]
        cls = ' class="far sep"' if i == 7 else (' class="far"' if i > 7 else "")
        label = f"{d['date']:%m-%d} 周{WD[d['date'].weekday()]}" + (" 今天" if d["date"] == today else "")
        snow = f"{d['sn']:.1f}" if d["sn"] >= 0.05 else "–"
        rain = f" <small>雨 {liq:.0f} mm</small>" if liq >= 1 else ""
        reason = html.escape("；".join(why) or "无明显加减分")
        rows.append(f"<tr{cls}><td>{label}</td><td>{stars(s)}</td><td class=n>{snow}</td>"
                    f"<td>{wxtext(d, liq)} {fmt_t(d['tmax'])}/{fmt_t(d['tmin'])}°{rain}<div class=w>{reason}</div></td></tr>")
    last = shown[-1]["date"] if shown else today
    rng = f"{first:%m-%d}–{last:%m-%d}" if first else ""
    return "\n".join(rows), tot, rng


# ---------- official report ----------
def tokens(page):
    t = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    t = re.sub(r"<(script|style)\b.*?</\1>", "", t, flags=re.S | re.I)
    return [html.unescape(p).strip() for p in re.split(r"<[^>]+>", t) if html.unescape(p).strip()]


def after(toks, label):
    for i, t in enumerate(toks):
        if t.startswith(label) and i + 1 < len(toks):
            return toks[i + 1]
    return None


def get_report():
    try:
        toks = tokens(fetch(REPORT))
    except Exception as e:
        print("report fetch failed:", e)
        return None
    r = {
        "upd": None, "depth": after(toks, "Schneehöhe"), "lifts": after(toks, "Anlagen"),
        "pistes": after(toks, "Pisten"), "quality": after(toks, "Schneezustand"),
        "new": after(toks, "Neuschnee"), "last": after(toks, "Letzter Schneefall"),
    }
    for t in toks:
        m = re.search(r"(\d{2}\.\d{2}\.\d{4} \d{2}:\d{2})", t)
        if m:
            r["upd"] = m.group(1)
            break
    return r


def esc(v):
    return html.escape(v) if v else NA


def now_line(r):
    if not r:
        return "官方雪况：这次没能读取 sudelfeld.de 的雪况报告。"
    depth = NA
    m = re.match(r"(\d+)\s*/\s*(\d*)\s*cm", r["depth"] or "")
    if m:
        depth = f"山上 <b>{m.group(1)}</b>" + (f" / 山谷 {m.group(2)}" if m.group(2) else "") + " cm"
    def of(v):
        m2 = re.match(r"(\d+)\s*von\s*(\d+)", v or "")
        return f"<b>{m2.group(1)}/{m2.group(2)}</b>" if m2 else NA
    new = NA
    m = re.match(r"(\d*)\s*/\s*(\d*)\s*cm", r["new"] or "")
    if m:
        new = f"{m.group(1) or 0} cm"
    q = (r["quality"] or "").strip()
    qcn = QUALITY.get(q.lower())
    quality = esc(q) + (f"（{qcn}）" if qcn else "") if q else NA
    upd = ""
    if r["upd"]:
        dd, tt = r["upd"].split()
        upd = f"<small>· 官方报告 {dd[3:5]}-{dd[:2]} {tt}</small>"
    last = r["last"]
    if last:
        last = last[5:] if re.match(r"\d{4}-\d{2}-\d{2}$", last) else last
        last = f"（最后降雪 {esc(last)}）"
    else:
        last = ""
    return (f"官方：雪深 {depth} · 缆车 {of(r['lifts'])} · 雪道 {of(r['pistes'])} · 新雪 {new}{last}"
            f" · 雪况 {quality} {upd}")


def main():
    t = now()
    weather, stale = get_weather()
    days = days_from(weather["json"])
    rows, tot, rng = build_rows(days, t.date())
    wread = weather["read"] + ("（这次没取到新预报，用的是上次的）" if stale else "")
    out = (open(TEMPLATE, encoding="utf-8").read()
           .replace("{{ROWS}}", rows).replace("{{TOT}}", f"{tot:.0f}").replace("{{RANGE}}", rng)
           .replace("{{NOW}}", now_line(get_report())).replace("{{UPDATED}}", t.strftime("%Y-%m-%d %H:%M"))
           .replace("{{WREAD}}", wread))
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(out)
    print("wrote", OUT_HTML, rng, f"{tot:.0f} cm", "stale" if stale else "")


if __name__ == "__main__":
    main()
