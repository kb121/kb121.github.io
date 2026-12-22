#!/usr/bin/env python3
"""Generate ski.html: interactive map of ski resorts around Munich with a rolling 7-day
three star ratings (snowboard: the resort itself | snow of the day | weather), a weather icon and new snow, rated at mid-mountain (daily, via GitHub Actions).

Source (public, read-only): Open-Meteo forecast API, models ECMWF IFS 0.25, DWD ICON (seamless)
and NOAA GFS (seamless), hourly values at the base, mid-mountain and top elevation of each resort.
Rain and snow are split hour by hour from the temperature at that height, so rain on the
lower slopes is never counted as new snow.
"""
import datetime as dt
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT_HTML = os.path.join(ROOT, "ski.html")
TEMPLATE = os.path.join(HERE, "template.html")
CACHE = os.path.join(HERE, "weather_cache.json")
UA = "Mozilla/5.0 (compatible; ski-daily-page/1.0; +https://www.hzhuang.org/)"
OM_URL = "https://api.open-meteo.com/v1/forecast"
MODELS = ["ecmwf_ifs025", "icon_seamless", "gfs_seamless"]
HOURLY = "temperature_2m,precipitation,freezing_level_height,wind_gusts_10m,cloud_cover"
SHOW_DAYS = 7
PAST_DAYS = 2
WD = "一二三四五六日"

# id, name, short label, lat, lon, base m, mid m (rated here), top m, label side, travel from Munich,
# public transport from Munich north (Milbertshofen), checked on Google Maps for a weekday 07:00 start (2026-12-22):
# 1 = Deutschlandticket covers the whole way, 2 = it covers most of the way, 3 = over 4 h or other tickets needed
RESORTS = [
    ("sudelfeld", "Sudelfeld", "Sudelfeld", 47.676, 12.06, 800, 1100, 1563, "right", "2 小时 24 分到 Bayrischzell 火车站，3 次换乘（公交 150、59 → S2 → RB55），再坐免费滑雪巴士到缆车（Google 没有这段）", 1),
    ("spitzingsee", "Spitzingsee", "Spitzing", 47.665, 11.885, 1085, 1300, 1580, "top", "3 小时 7 分，3 次换乘（公交 50 → S8 → RB55 → 362 路巴士）；7 点那班要 3 小时 31 分", 1),
    ("brauneck", "Brauneck (Lenggries)", "Brauneck", 47.665, 11.525, 700, 1300, 1712, "top", "2 小时 25 分，4 次换乘（公交 150、59 → S4 → RB56 → 364 路巴士）；少换一次就要从车站走约 30 分钟", 1),
    ("garmisch", "Garmisch-Classic", "Garmisch", 47.47, 11.06, 708, 1500, 2050, "right", "3 小时 7 分，3 次换乘（公交 50 → S8 → RB60 → 322 路巴士），最后走 10 分钟；从总站出发只要约 2 小时", 1),
    ("zugspitze", "Zugspitze 冰川", "Zugspitze", 47.41, 10.98, 2000, 2400, 2720, "bottom", "3 小时 25 分到 Eibsee 缆车站，3 次换乘（公交 50 → S8 → RB60 → 314 路巴士），再坐 Eibsee 缆车上山，缆车含在日票里", 2),
    ("ehrwald", "Ehrwalder Alm", "Ehrwald", 47.385, 10.935, 1100, 1500, 1960, "left", "3 小时 23 分，3 次换乘（公交 50 → S8 → RB60 → Ehrwald 本地 1 路巴士）；德国票到 Ehrwald，本地巴士不含", 2),
    ("fellhorn", "Fellhorn / Kanzelwand", "Fellhorn", 47.355, 10.22, 920, 1500, 2037, "left", "4 小时 11 分，4 次换乘（公交 150、59 → S2 → RE76 → 7 路巴士），7 路巴士德国票不含", 3),
    ("kitzski", "KitzSki (Kitzbühel)", "KitzSki", 47.43, 12.35, 800, 1300, 2000, "right", "2 小时 36 分，3 次换乘（公交 50 → S8 → Railjet → IR 到 Hahnenkamm 站）；Railjet 和奥地利段要另买票。也可坐 KitzSkiXpress 私营大巴", 3),
    ("ischgl", "Ischgl (Silvretta Arena)", "Ischgl", 46.99, 10.29, 1377, 2200, 2872, "bottom", "4 小时 46 分，4 次换乘（公交 150、59 → RB54 → RJX → 260 路巴士），奥地利段要另买票", 3),
    ("kappl", "Kappl", "Kappl", 47.05, 10.38, 1250, 1900, 2690, "top", "4 小时 35 分，4 次换乘（公交 50 → S8 → Railjet → RJX → 260 路巴士），奥地利段要另买票", 3),
    ("stubai", "Stubai 冰川", "Stubai", 46.99, 11.12, 1750, 2600, 3210, "right", "4 小时 6 分，3 次换乘（公交 50 → S8 → Railjet → 592 路巴士），奥地利段要另买票", 3),
    ("hintertux", "Hintertux 冰川", "Hintertux", 47.07, 11.68, 1500, 2600, 3250, "right", "4 小时 2 分，4 次换乘（公交 50 → S8 → Railjet → Zillertalbahn → 4104 路巴士），奥地利段要另买票", 3),
    ("kaunertal", "Kaunertal 冰川", "Kaunertal", 46.87, 10.73, 2150, 2700, 3108, "left", "5 小时 20 分只到山谷里的 Feichten，5 次换乘，再到冰川的巴士 Google 查不到，不适合当天往返", 3),
    ("pitztal", "Pitztal 冰川", "Pitztal", 46.92, 10.87, 1640, 2850, 3440, "bottom", "4 小时 41 分，4 次换乘（公交 50 → S8 → Railjet → 970 → 310 路巴士），奥地利段要另买票", 3),
    ("soelden", "Sölden", "Sölden", 46.97, 11.0, 1350, 2400, 3340, "bottom", "4 小时 46 分，5 次换乘（经 S2、RB54、RJX，最后 320 路巴士），奥地利段要另买票", 3),
    ("kitzsteinhorn", "Kitzsteinhorn 冰川", "Kitzsteinhorn", 47.19, 12.69, 911, 2300, 3029, "right", "4 小时 41 分，4 次换乘（公交 150、59 → Railjet → IR → 660 路巴士），奥地利段要另买票", 3),
]

# Snowboard score per resort = only the resort itself (no weather, no snow of the day), 1-5:
# piste width 30 % (OpenStreetMap: median 2*area/perimeter of piste areas; reviews where OSM has too few),
# few flat sections 20 % (OSM pistes + EU-DEM 25 m: 200 m windows dropping < 8 m), lift comfort 25 %
# (OSM share of drag lifts and whether reviews say they can be avoided), size/variety 15 %, crowds 10 %.
# Reviews: about 3,700 from Google Maps, skiresort, schneehoehen, OnTheSnow, snow-forecast, bergfex,
# World Snowboard Guide... Collected 2026-12-21/22 in the Google Sheet
# "慕尼黑周边 16 个雪场 × 单板静态分（2026-12-22）".
# id: (score, width, flats, lifts, size, crowds, one line for the popup)
STATIC = {
    "soelden": (4.25, 5, 4, 4, 5, 2, "冰川上雪道最宽（中位约 64 m）、平路少、主线是缆车和吊椅；人多，下午回村雪道窄而起包"),
    "kitzsteinhorn": (4.05, 5, 4.5, 4, 3, 2, "山顶雪道很宽（中位约 45 m）、平路少；下部连接道窄，假期排长队"),
    "ischgl": (3.95, 3.5, 3.5, 5, 5, 2, "几乎全是吊椅和缆车、规模大；雪道宽度中等（中位约 28 m），回村连接路平且挤"),
    "ehrwald": (3.95, 4, 5, 4, 3, 3, "平路少、三条加热吊椅滑遍全场；小，Gaistal 回 Alm 那段要推板"),
    "pitztal": (3.8, 5, 3.5, 3, 3, 4, "冰川雪道很宽、人少；最高处要坐 1.95 km 的 T 型拖牵，有评论说回缆车的路平"),
    "kitzski": (3.78, 3, 3.5, 4.5, 5, 3, "规模最大、主线几乎没有拖牵；雪道宽度中等，平路约 9%"),
    "stubai": (3.68, 4, 4, 3.5, 4, 2, "雪道宽、坡缓；人多，下午被铲成冰包"),
    "kaunertal": (3.5, 3.5, 4.5, 3, 2, 5, "平路少、人最少；小而远，上部要坐拖牵"),
    "fellhorn": (3.33, 3, 4, 4.5, 2, 2, "几乎没有拖牵；规模小，雪道上午就起包"),
    "brauneck": (3.3, 3.5, 5, 2, 3, 3, "平路少，但 11 条拖牵，评论里单板评价最低"),
    "spitzingsee": (3.28, 3.5, 5, 2.5, 2, 3, "平路最少；小，拖牵占一大半"),
    "sudelfeld": (3.25, 3, 4, 3, 4, 2, "主力是 8 人和 6 人吊椅，其余多是拖牵；周末挤"),
    "hintertux": (3.2, 4, 2.5, 2, 4, 4, "雪道够宽，但平路占 17%，上半部离不开 T 型拖牵"),
    "kappl": (3.1, 2.5, 4, 3, 2, 5, "人最少；雪道最窄（中位约 24 m），回山谷是弯曲猫道"),
    "zugspitze": (3.03, 3.5, 2.5, 3.5, 2, 3, "冰川高原段平路占 17%；小，红道要坐 T 型拖牵"),
    "garmisch": (2.93, 3, 3, 2.5, 4, 2, "平路 12%（Hochalmweg 等要推板），拖牵占一半；周末挤"),
}


def weather_icon(v):
    """Weather of the day at mid-mountain: sun / partly cloudy / overcast / snow / rain / sleet."""
    rain, snow = v["mR"] >= 1, v["mS"] >= 1
    if rain and snow:
        return "sl"
    if rain:
        return "ra"
    if snow:
        return "sn"
    c = v["c"]
    if c is None or c > 70:
        return "ov"
    return "su" if c <= 30 else "pc"


def now():
    return dt.datetime.now(TZ)


def fetch(url, params, timeout=60, retries=4):
    url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    wait = 15
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == retries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries - 1:
                raise
        print(f"retry in {wait}s")
        time.sleep(wait)
        wait *= 2


def get_weather():
    lat, lon, ele = [], [], []
    for r in RESORTS:
        for e in r[5:8]:
            lat.append(r[3]); lon.append(r[4]); ele.append(e)
    data = {}
    try:
        for m in MODELS:
            params = {"latitude": ",".join(map(str, lat)), "longitude": ",".join(map(str, lon)),
                      "elevation": ",".join(map(str, ele)), "hourly": HOURLY, "models": m,
                      "past_days": PAST_DAYS, "forecast_days": SHOW_DAYS + 2, "timezone": "Europe/Berlin"}
            j = fetch(OM_URL, params)
            if not isinstance(j, list) or len(j) != len(lat):
                raise ValueError(f"{m}: unexpected answer")
            data[m] = [x["hourly"] for x in j]
        out = {"read": now().strftime("%Y-%m-%d %H:%M"), "models": data}
        with open(CACHE, "w") as f:
            json.dump(out, f)
        return out, False
    except Exception as e:  # keep the last good forecast
        print("weather fetch failed:", e)
        with open(CACHE) as f:
            return json.load(f), True


def agg(h):
    """Hourly -> per-day dict. Snow/rain split by temperature at that height."""
    d = {}
    for i, t in enumerate(h["time"]):
        T, P = h["temperature_2m"][i], h["precipitation"][i]
        if T is None or P is None:
            continue
        day, hr = t[:10], int(t[11:13])
        o = d.setdefault(day, {"s": 0.0, "r": 0.0, "p": 0.0, "tx": None, "tn": None, "fl": [], "g": 0.0, "c": [], "nt": None})
        sf = 1.0 if T <= 0.3 else 0.0 if T >= 1.8 else (1.8 - T) / 1.5
        ratio = 1.2 if T <= -3 else 1.0 if T <= 0 else 0.7
        o["s"] += P * sf * ratio
        o["r"] += P * (1 - sf)
        o["p"] += P
        if 9 <= hr <= 16:
            o["tx"] = T if o["tx"] is None else max(o["tx"], T)
            o["tn"] = T if o["tn"] is None else min(o["tn"], T)
            fl = h["freezing_level_height"][i]
            if fl is not None:
                o["fl"].append(fl)
            o["g"] = max(o["g"], h["wind_gusts_10m"][i] or 0)
            o["c"].append(h["cloud_cover"][i] or 0)
        if hr < 8:
            o["nt"] = T if o["nt"] is None else min(o["nt"], T)
    for o in d.values():
        o["ok"] = o["tx"] is not None and len(o["c"]) >= 6
        o["fl"] = sum(o["fl"]) / len(o["fl"]) if o["fl"] else None
        o["c"] = sum(o["c"]) / len(o["c"]) if o["c"] else None
    return d


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def rate_snow(v, fresh, prev_rain):
    """Snowboard rating of the snow itself at mid-mountain (1-5 in half stars) plus reasons.
    Only what lies on the slope counts here: new snow, rain soaking it, warmth softening it.
    Sky, wind and cold go into rate_weather."""
    s, why = 3.0, []
    mR, mS, bR = v["mR"], v["mS"], v["bR"]
    if mR >= 5:
        s -= 2; why.append(f"雪道中段下雨约 {mR:.0f} mm，雪被泡")
    elif mR >= 2:
        s -= 1; why.append(f"雪道中段雨夹雪约 {mR:.0f} mm")
    else:
        if fresh >= 30:
            s += 1.5; why.append(f"前两天新雪约 {fresh:.0f} cm")
        elif fresh >= 15:
            s += 1; why.append(f"前两天新雪约 {fresh:.0f} cm")
        elif fresh >= 6:
            s += 0.5; why.append(f"前两天新雪约 {fresh:.0f} cm")
        if mS >= 6:
            s += 0.5; why.append(f"当天还下 {mS:.0f} cm 新雪")
    if prev_rain >= 5 and mR < 2:
        if v["tn"] is not None and v["tn"] > -1:
            s -= 1; why.append("前一天被雨泡过，没冻住")
        else:
            s -= 0.5; why.append("前一天下过雨，早上冻硬")
    if bR >= 5 and mR < 5:
        s -= 0.5; why.append(f"山脚下雨 {bR:.0f} mm")
    tx = v["tx"]
    if tx is not None and tx > 4:
        s -= 1; why.append(f"中段最高 {tx:.0f}°，雪变湿变重")
    elif tx is not None and tx > 1.5:
        s -= 0.5; why.append(f"中段最高 {tx:.0f}°，下午雪软")
    s = max(1.0, min(5.0, round(s * 2) / 2))
    return s, why or ["普通压雪道，没有新雪"]


def rate_weather(v):
    """How good the weather itself is for a ski day at mid-mountain (1-5 in half stars) plus reasons:
    precipitation and visibility, sun or flat light, wind (lifts), cold."""
    s, why = 3.0, []
    mR, mS = v["mR"], v["mS"]
    dry = mS < 1 and mR < 0.5
    if mR >= 5:
        s -= 2; why.append(f"下雨约 {mR:.0f} mm")
    elif mR >= 2:
        s -= 1.5; why.append(f"雨夹雪约 {mR:.0f} mm")
    elif mS >= 15:
        s -= 1.5; why.append(f"大雪 {mS:.0f} cm，看不清")
    elif mS >= 4:
        s -= 1; why.append(f"边滑边下雪 {mS:.0f} cm")
    elif not dry:
        s -= 0.5; why.append("有零星降水")
    c = v["c"]
    if c is not None and dry:
        if c <= 25:
            s += 1.5; why.append("晴")
        elif c <= 45:
            s += 1; why.append("晴间多云")
        elif c <= 70:
            s += 0.5; why.append("多云")
        elif c >= 90:
            s -= 0.5; why.append("阴天，光线平")
    g = v["g"] or 0
    if g >= 60:
        s -= 1.5; why.append(f"山顶阵风 {g:.0f} km/h，缆车可能停")
    elif g >= 45:
        s -= 0.5; why.append(f"山顶阵风 {g:.0f} km/h")
    elif g < 25 and dry:
        s += 0.5; why.append("风小")
    tx = v["tx"]
    if tx is not None and tx < -12:
        s -= 1; why.append(f"很冷，中段最高 {tx:.0f}°")
    elif tx is not None and tx < -8:
        s -= 0.5; why.append(f"冷，中段最高 {tx:.0f}°")
    s = max(1.0, min(5.0, round(s * 2) / 2))
    return s, why or ["普通天气"]


def build(weather, today):
    W = weather["models"]
    out_resorts, diverge = [], {}
    for ri, r in enumerate(RESORTS):
        A = [{m: agg(W[m][ri * 3 + e]) for m in MODELS} for e in range(3)]  # base, mid, top
        days = sorted(A[1]["ecmwf_ifs025"].keys())
        hist, rows = [], []
        for day in days:
            icon_ok = A[1]["icon_seamless"].get(day, {}).get("ok")
            use = ["ecmwf_ifs025", "icon_seamless"] if icon_ok else ["ecmwf_ifs025", "gfs_seamless"]
            def v(e, k):
                return mean([A[e][m][day][k] for m in use if day in A[e][m] and A[e][m][day]["ok"]])
            vals = {"bR": v(0, "r"), "mR": v(1, "r"), "mS": v(1, "s"), "tS": v(2, "s"), "tR": v(2, "r"),
                    "tx": v(1, "tx"), "tn": v(1, "tn"), "fl": v(1, "fl"), "g": v(2, "g"), "c": v(1, "c"), "mP": v(1, "p")}
            if vals["mR"] is None:
                continue
            fresh = 0.0
            for hd in reversed(hist[-2:]):
                if hd["r"] >= 5:
                    break
                fresh += hd["s"]
            prev_rain = hist[-1]["r"] if hist else 0.0
            snow, why = rate_snow(vals, fresh, prev_rain)
            s = math.floor(STATIC[r[0]][0] * 2 + 0.5) / 2  # snowboard: the resort itself only, same every day
            w, wwhy = rate_weather(vals)
            hist.append({"s": vals["mS"], "r": vals["mR"]})
            date = dt.date.fromisoformat(day)
            if not (today <= date < today + dt.timedelta(days=SHOW_DAYS)):
                continue
            g = A[1]["gfs_seamless"].get(day)
            gp = g["p"] if g and g["ok"] else None
            other = [A[1][m][day]["p"] for m in use if m != "gfs_seamless" and day in A[1][m] and A[1][m][day]["ok"]]
            if icon_ok and gp is not None and other:
                ei = sum(other) / len(other)
                if abs(ei - gp) >= 10 and max(ei, gp) >= 2 * max(min(ei, gp), 1):
                    diverge.setdefault(day, []).append((ei, gp))
            rd = lambda x, n=0: None if x is None else round(x, n) if n else int(round(x))
            rows.append({"date": day, "s": s, "sn": snow, "w": w, "wx": weather_icon(vals), "why": "；".join(why), "ww": "；".join(wwhy), "mS": rd(vals["mS"]), "tS": rd(vals["tS"]),
                         "mR": rd(vals["mR"]), "bR": rd(vals["bR"]), "tn": rd(vals["tn"]), "tx": rd(vals["tx"]),
                         "fl": None if vals["fl"] is None else int(round(vals["fl"] / 100) * 100),
                         "g": rd(vals["g"]), "c": rd(vals["c"]), "gS": None if not (g and g["ok"]) else rd(g["s"]),
                         "src": "ECMWF+ICON" if icon_ok else "ECMWF+GFS"})
        out_resorts.append({"id": r[0], "name": r[1], "short": r[2], "lat": r[3], "lon": r[4], "base": r[5],
                            "mid": r[6], "top": r[7], "dir": r[8], "travel": r[9], "pt": r[10],
                            "st": STATIC[r[0]][0], "stp": STATIC[r[0]][1:6], "stn": STATIC[r[0]][6], "days": rows})
    notes = []
    for day in sorted(diverge):
        lst = diverge[day]
        if len(lst) >= max(3, len(RESORTS) // 3):
            ei = sorted(x[0] for x in lst)[len(lst) // 2]
            gp = sorted(x[1] for x in lst)[len(lst) // 2]
            date = dt.date.fromisoformat(day)
            notes.append(f"{date:%m-%d} 周{WD[date.weekday()]}：{len(lst)} 个雪场的雪道中段，ECMWF 和 ICON 平均约 {ei:.0f} mm 降水，"
                         f"GFS 约 {gp:.0f} mm。星级按 ECMWF 和 ICON 算，这天的雪量不确定。")
    days = [{"date": (today + dt.timedelta(days=i)).isoformat(),
             "label": f"{today + dt.timedelta(days=i):%m-%d} 周{WD[(today + dt.timedelta(days=i)).weekday()]}"}
            for i in range(SHOW_DAYS)]
    return {"days": days, "resorts": out_resorts, "diverge": notes}


def main():
    t = now()
    weather, stale = get_weather()
    data = build(weather, t.date())
    data["updated"] = t.strftime("%Y-%m-%d %H:%M")
    data["read"] = weather["read"] + ("（这次没取到新预报，用的是上次的）" if stale else "")
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    out = open(TEMPLATE, encoding="utf-8").read().replace("/*DATA*/null", blob)
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(out)
    print("wrote", OUT_HTML, data["days"][0]["date"], "stale" if stale else "", "diverge:", len(data["diverge"]))


if __name__ == "__main__":
    sys.exit(main())
