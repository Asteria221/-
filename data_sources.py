"""
即時資料載入模組（不含任何寫死的統計數字）

容量 (MW)
  - 9 國：IRENA IRENASTAT PxWeb API（自動選用最新的 Country_ELECSTAT_* 資料表）
  - 台灣：經濟部能源署「發電裝置容量年資料」（政府資料開放平臺 dataset 16480，
          CSV: moeaea.gov.tw wHandOpenData_File.ashx?set_id=69）
人口
  - 9 國：World Bank Open Data  SP.POP.TOTL
  - 台灣：內政部戶政司 RIS 開放資料 ODRP004（各村里現住人口，加總為全國年底人口）
"""
import csv
import io
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote

import requests

CACHE_DIR = os.environ.get("CACHE_DIR", "/tmp/sdg7_cache")
os.makedirs(CACHE_DIR, exist_ok=True)
TTL = int(os.environ.get("CACHE_TTL_HOURS", "12")) * 3600

_S = requests.Session()
_S.headers.update({"User-Agent": "sdg7b1-dashboard/1.0 (+open-data client)"})

# ---------------------------------------------------------------- 目錄
COUNTRIES = [
    # code, 中文, English
    ("NOR", "挪威", "Norway"),
    ("DEU", "德國", "Germany"),
    ("AUS", "澳洲", "Australia"),
    ("USA", "美國", "United States"),
    ("CHN", "中國", "China"),
    ("JPN", "日本", "Japan"),
    ("BRA", "巴西", "Brazil"),
    ("GBR", "英國", "United Kingdom"),
    ("TWN", "台灣", "Taiwan"),
    ("KOR", "韓國", "South Korea"),
]
CODES = [c[0] for c in COUNTRIES]
WB_CODES = [c for c in CODES if c != "TWN"]

# IRENA 國名比對（以正規表示式比對 valueText，不依賴固定代碼）
IRENA_NAME = {
    "NOR": r"^norway$",
    "DEU": r"^germany$",
    "AUS": r"^australia$",
    "USA": r"^united states of america",
    "CHN": r"^china$",
    "JPN": r"^japan$",
    "BRA": r"^brazil$",
    "GBR": r"^united kingdom",
    "KOR": r"^(republic of korea|korea \(the republic of\)|korea, republic of|south korea|korea \(republic)",
}

# 能源別目錄：cat = ren 再生 / non 非再生 / mixed IRENA 另列（不計入再生或非再生合計）
GROUPS = [
    {"key": "hydro", "zh": "水力", "cat": "ren", "color": "#5E86A8"},
    {"key": "solar", "zh": "太陽能", "cat": "ren", "color": "#E3A83B"},
    {"key": "wind", "zh": "風力", "cat": "ren", "color": "#6F9C8F"},
    {"key": "bio", "zh": "生質能", "cat": "ren", "color": "#9A7B4F"},
    {"key": "waste", "zh": "廢棄物", "cat": "ren", "color": "#B5836B"},
    {"key": "geothermal", "zh": "地熱", "cat": "ren", "color": "#C2693E"},
    {"key": "marine", "zh": "海洋能", "cat": "ren", "color": "#4E7F86"},
    {"key": "coal", "zh": "煤", "cat": "non", "color": "#4A3F3A"},
    {"key": "oil", "zh": "石油", "cat": "non", "color": "#7A5C48"},
    {"key": "gas", "zh": "天然氣", "cat": "non", "color": "#A98A6D"},
    {"key": "fossil_other", "zh": "其他化石燃料", "cat": "non", "color": "#BFA78E"},
    {"key": "nuclear", "zh": "核能", "cat": "non", "color": "#8C6F9A"},
    {"key": "pumped", "zh": "抽蓄水力", "cat": "non", "color": "#7E8F63"},
    {"key": "other_non", "zh": "其他非再生", "cat": "non", "color": "#A59A91"},
    {"key": "mixed_hydro", "zh": "混合式水力（IRENA 另列）", "cat": "mixed", "color": "#C9B79C"},
]
_G = {g["key"]: g for g in GROUPS}

TECHS = [
    # key, 中文, group
    ("hydro", "水力（慣常／再生水力）", "hydro"),
    ("solar_pv", "太陽光電", "solar"),
    ("csp", "聚光太陽能熱發電", "solar"),
    ("wind_on", "陸域風力", "wind"),
    ("wind_off", "離岸風力", "wind"),
    ("wind_all", "風力（台灣統計不分陸域／離岸）", "wind"),
    ("marine", "海洋能", "marine"),
    ("bio_solid", "固態生質能", "bio"),
    ("bio_liquid", "液態生質燃料", "bio"),
    ("biogas", "沼氣", "bio"),
    ("bio_all", "生質能（台灣統計不細分）", "bio"),
    ("waste", "廢棄物", "waste"),
    ("geothermal", "地熱", "geothermal"),
    ("coal", "煤（含泥煤）", "coal"),
    ("oil", "石油", "oil"),
    ("gas", "天然氣", "gas"),
    ("fossil_other", "其他化石燃料", "fossil_other"),
    ("nuclear", "核能", "nuclear"),
    ("pumped", "抽蓄水力", "pumped"),
    ("other_non", "其他非再生能源", "other_non"),
    ("mixed_hydro", "混合式水力", "mixed_hydro"),
]
TECH_LIST = [{"key": k, "zh": zh, "group": g, "cat": _G[g]["cat"]} for k, zh, g in TECHS]
TECH_KEYS = {t["key"] for t in TECH_LIST}


# ---------------------------------------------------------------- 快取 / HTTP
def _cpath(name):
    return os.path.join(CACHE_DIR, re.sub(r"[^A-Za-z0-9_.-]", "_", name) + ".json")


def cache_get(name, ttl=TTL):
    """回傳 (ts, data)；ttl=None 代表永不過期；過期回傳 None。"""
    try:
        with open(_cpath(name), "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if ttl is not None and time.time() - d["ts"] > ttl:
        return None
    return d["ts"], d["data"]


def cache_put(name, data):
    try:
        tmp = _cpath(name) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "data": data}, f, ensure_ascii=False)
        os.replace(tmp, _cpath(name))
    except Exception:
        pass


def http(method, url, retries=3, timeout=45, **kw):
    last = None
    for i in range(retries):
        try:
            r = _S.request(method, url, timeout=timeout, **kw)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa
            last = e
            time.sleep(1.2 * (i + 1))
    raise last


def _iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


def get_source(name, fn, ttl=TTL, force=False):
    """新鮮快取 → 即時抓取 → 失敗時改用上次成功的資料（stale）。"""
    if not force:
        hit = cache_get(name, ttl)
        if hit:
            return hit[1], {"state": "ok", "fetched": _iso(hit[0]), "cached": True}
    try:
        data = fn()
        cache_put(name, data)
        return data, {"state": "ok", "fetched": _iso(time.time()), "cached": False}
    except Exception as e:  # noqa
        stale = cache_get(name, None)
        if stale:
            return stale[1], {"state": "stale", "fetched": _iso(stale[0]), "msg": str(e)[:160]}
        return None, {"state": "unavailable", "msg": str(e)[:160]}


# ---------------------------------------------------------------- IRENA
IRENA_BASE = "https://pxweb.irena.org/api/v1/en/IRENASTAT/Power%20Capacity%20and%20Generation"

_IRENA_RULES = [
    ("renewable hydropower", "hydro"),
    ("mixed hydro", "mixed_hydro"),
    ("pumped storage", "pumped"),
    ("solar photovoltaic", "solar_pv"),
    ("concentrated solar", "csp"),
    ("onshore wind", "wind_on"),
    ("offshore wind", "wind_off"),
    ("marine", "marine"),
    ("solid biofuel", "bio_solid"),
    ("liquid biofuel", "bio_liquid"),
    ("biogas", "biogas"),
    ("renewable municipal waste", "waste"),
    ("geothermal", "geothermal"),
    ("coal", "coal"),
    ("natural gas", "gas"),
    ("fossil fuels n.e.s", "fossil_other"),
    ("nuclear", "nuclear"),
    ("other non-renewable", "other_non"),
]


def irena_tech_key(text):
    t = re.sub(r"\s+", " ", text.lower()).strip()
    if t.startswith("total renewable"):
        return "_ren_total"
    if t.startswith("total non"):
        return "_non_total"
    if t.startswith("oil"):
        return "oil"
    for pat, key in _IRENA_RULES:
        if pat in t:
            return key
    return None


def _norm(s):
    return re.sub(r"\s+", " ", s.lower()).strip()


def _irena_table(tid):
    url = f"{IRENA_BASE}/{quote(tid)}"
    meta = json.loads(http("GET", url).content.decode("utf-8-sig"))
    query, roles, vmaps = [], {}, {}
    missing = []
    for v in meta["variables"]:
        txt = (v.get("text", "") + " " + v["code"]).lower()
        vals, names = v["values"], v["valueTexts"]
        if v.get("time") or "year" in txt:
            role, pick = "year", vals
        elif "technolog" in txt:
            role, pick = "tech", vals
        elif "data type" in txt or "datatype" in txt:
            role = "dtype"
            cand = [i for i, n in enumerate(names) if "capacity" in n.lower() and "mw" in n.lower()]
            cand = cand or [i for i, n in enumerate(names) if "capacity" in n.lower()]
            if not cand:
                raise RuntimeError("IRENA 資料表找不到『裝置容量』資料型態")
            pick = [vals[cand[0]]]
        elif "country" in txt or "area" in txt:
            role = "country"
            pick, vmaps["country"] = [], {}
            for code, pat in IRENA_NAME.items():
                hit = [vals[i] for i, n in enumerate(names) if re.search(pat, _norm(n))]
                if hit:
                    pick.append(hit[0])
                    vmaps["country"][hit[0]] = code
                else:
                    missing.append(code)
            if len(pick) < 5:
                raise RuntimeError("IRENA 國名比對失敗")
        else:
            role, pick = "other", vals  # 例如 on-grid / off-grid，全選後加總
        roles[v["code"]] = role
        if role == "tech":
            vmaps["tech"] = {c: irena_tech_key(n) for c, n in zip(vals, names)}
            vmaps["tech_names"] = dict(zip(vals, names))
        query.append({"code": v["code"], "selection": {"filter": "item", "values": pick}})
    body = {"query": query, "response": {"format": "json"}}
    res = json.loads(http("POST", url, json=body, timeout=90).content.decode("utf-8-sig"))
    dims = [c["code"] for c in res["columns"] if c.get("type") != "c"]
    out, ignored = {}, set()
    for row in res["data"]:
        raw = row["values"][0]
        if raw in (None, "", ".", "..", "-"):
            continue
        try:
            val = float(str(raw).replace(",", ""))
        except ValueError:
            continue
        key = dict(zip(dims, row["key"]))
        code = tech = year = None
        for dcode, dval in key.items():
            r = roles.get(dcode)
            if r == "country":
                code = vmaps["country"].get(dval)
            elif r == "tech":
                tech = vmaps["tech"].get(dval)
                if tech is None:
                    ignored.add(vmaps["tech_names"].get(dval, dval))
            elif r == "year":
                m = re.search(r"\d{4}", str(dval))
                year = m.group(0) if m else None
        if not (code and tech and year):
            continue
        slot = out.setdefault(code, {}).setdefault(year, {})
        slot[tech] = slot.get(tech, 0.0) + val
    return {"table": tid, "rows": out, "ignored": sorted(ignored), "missing": missing}


def load_irena():
    listing = http("GET", IRENA_BASE).json()
    tables = sorted(
        [i["id"] for i in listing if i.get("type") == "t" and i["id"].lower().startswith("country_elecstat")],
        reverse=True,
    )
    if not tables:
        raise RuntimeError("IRENA 目錄中找不到 Country_ELECSTAT 資料表")
    last = None
    for tid in tables[:3]:
        try:
            return _irena_table(tid)
        except Exception as e:  # noqa
            last = e
    raise last


# ---------------------------------------------------------------- World Bank
def load_worldbank():
    url = "https://api.worldbank.org/v2/country/" + ";".join(WB_CODES) + "/indicator/SP.POP.TOTL"
    j = http("GET", url, params={"format": "json", "per_page": 3000, "date": "2000:2030"}).json()
    if not isinstance(j, list) or len(j) < 2 or not j[1]:
        raise RuntimeError("World Bank 回傳格式異常")
    out = {}
    for r in j[1]:
        if r.get("value") is None:
            continue
        out.setdefault(r["countryiso3code"], {})[str(r["date"])] = float(r["value"])
    return out


# ---------------------------------------------------------------- 台灣：能源署裝置容量
TW_CAP_URL = "https://www.moeaea.gov.tw/ECW/populace/opendata/wHandOpenData_File.ashx?set_id=69"
TW_COLS = {
    "hydro": "再生能源_慣常水力_全國",
    "geothermal": "再生能源_地熱_全國",
    "solar_pv": "再生能源_太陽光電_全國",
    "wind_all": "再生能源_風力_全國",
    "bio_all": "再生能源_生質能_全國",
    "waste": "再生能源_廢棄物_全國",
    "pumped": "抽蓄水力_全國",
    "coal": "火力_燃煤_全國",
    "oil": "火力_燃油_全國",
    "gas": "火力_燃氣_全國",
    "nuclear": "核能_全國",
}


def _unit_to_mw(u):
    u = u.replace(" ", "")
    if "百萬瓩" in u or u.lower() == "gw":
        return 1000.0
    if "萬瓩" in u:
        return 10.0
    if "千瓩" in u or u.lower() in ("mw", "megawatt"):
        return 1.0
    if u in ("瓩", "kW", "KW", "kw"):
        return 0.001
    raise RuntimeError(f"無法辨識能源署資料單位：{u!r}")


def load_taiwan_capacity():
    raw = http("GET", TW_CAP_URL).content
    for enc in ("utf-8-sig", "big5", "cp950"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise RuntimeError("能源署 CSV 編碼無法解析")
    rdr = csv.DictReader(io.StringIO(text))
    clean = lambda h: re.sub(r"\(.*?\)|（.*?）", "", h or "").strip()
    hmap = {clean(h): h for h in (rdr.fieldnames or [])}
    ycol = next((h for c, h in hmap.items() if "西元" in c), None)
    ucol = next((h for c, h in hmap.items() if "單位" in c), None)
    if not ycol or not ucol:
        raise RuntimeError("能源署 CSV 缺少『西元年』或『單位』欄位")
    found = {k: hmap[v] for k, v in TW_COLS.items() if v in hmap}
    if "solar_pv" not in found or "hydro" not in found:
        raise RuntimeError("能源署 CSV 欄位名稱與預期不符")
    out, missing = {}, [k for k in TW_COLS if k not in found]
    for row in rdr:
        m = re.search(r"\d{4}", row.get(ycol, "") or "")
        if not m:
            continue
        mult = _unit_to_mw(row.get(ucol, ""))
        slot = {}
        for k, col in found.items():
            s = (row.get(col) or "").replace(",", "").strip()
            if s in ("", "-", "…", "－"):
                continue
            try:
                slot[k] = float(s) * mult
            except ValueError:
                pass
        if slot:
            out[m.group(0)] = slot
    if not out:
        raise RuntimeError("能源署 CSV 無可用資料列")
    return {"rows": {"TWN": out}, "missing_cols": missing}


# ---------------------------------------------------------------- 台灣：內政部人口
RIS_URL = "https://www.ris.gov.tw/rs-opendata/api/v1/datastore/ODRP004/{ym}"


def _ris_rows(j):
    d = j.get("responseData") if isinstance(j, dict) else None
    return d if isinstance(d, list) else []


def load_taiwan_population(year):
    """以年底（12 月）各村里 people_total 加總，得全國戶籍人口。"""
    url = RIS_URL.format(ym=f"{int(year) - 1911}12")
    j = http("GET", url).json()
    rows = _ris_rows(j)
    pages = int(j.get("totalPage", 1) or 1) if isinstance(j, dict) else 1
    for p in range(2, pages + 1):
        rows += _ris_rows(http("GET", url, params={"page": p}).json())
    total = 0
    for r in rows:
        try:
            total += int(str(r.get("people_total", "0")).replace(",", ""))
        except ValueError:
            pass
    if not (1.0e7 < total < 3.5e7):
        raise RuntimeError(f"內政部 {year} 年人口加總異常（{total}），已拒絕使用")
    return {"year": str(year), "pop": total, "villages": len(rows)}


# ---------------------------------------------------------------- 彙整
STATE = {"payload": None, "building": False}
_LOCK = threading.Lock()


def _imports():
    hit = cache_get("import", None)
    return hit[1] if hit else {"cap": [], "pop": []}


def save_imports(obj):
    cache_put("import", obj)


def assemble(irena, twcap, wb, twpop, imp, status):
    data = {c: {} for c in CODES}

    def slot(code, y):
        return data[code].setdefault(str(y), {"pop": None, "pop_src": None, "cap": {}, "cap_src": None})

    if irena:
        for code, ys in irena["rows"].items():
            for y, techs in ys.items():
                s = slot(code, y)
                s["cap"] = {k: v for k, v in techs.items() if not k.startswith("_")}
                s["cap_src"] = "IRENA"
                if "_ren_total" in techs:
                    s["irena_ren_total"] = techs["_ren_total"]
    if twcap:
        for y, techs in twcap["rows"]["TWN"].items():
            s = slot("TWN", y)
            s["cap"], s["cap_src"] = techs, "經濟部能源署"
    if wb:
        for code, ys in wb.items():
            for y, v in ys.items():
                if code in data:
                    s = slot(code, y)
                    s["pop"], s["pop_src"] = v, "World Bank"
    for y, d in (twpop or {}).items():
        s = slot("TWN", y)
        s["pop"], s["pop_src"] = d["pop"], "內政部戶政司"
    for r in imp.get("cap", []):
        s = slot(r["code"], r["year"])
        s["cap"][r["tech"]] = r["mw"]
        s["cap_src"] = "Excel 匯入"
    for r in imp.get("pop", []):
        s = slot(r["code"], r["year"])
        s["pop"], s["pop_src"] = r["pop"], "Excel 匯入"
    for code in CODES:
        data[code] = {y: v for y, v in data[code].items() if v["cap"] or v["pop"]}
    years = sorted({y for c in CODES for y in data[c] if data[c][y]["cap"]})
    check = 0
    for code in CODES:
        for y, v in data[code].items():
            t = v.get("irena_ren_total")
            if t:
                ren = sum(x for k, x in v["cap"].items() if _G[_group_of(k)]["cat"] == "ren")
                if abs(ren - t) / t > 0.01:
                    check += 1
    return {
        "ready": True,
        "updated": _iso(time.time()),
        "years": years,
        "countries": [{"code": c, "zh": zh, "en": en} for c, zh, en in COUNTRIES],
        "groups": GROUPS,
        "techs": TECH_LIST,
        "data": data,
        "status": status,
        "check_mismatch": check,
    }


def _group_of(tech):
    return next(t["group"] for t in TECH_LIST if t["key"] == tech)


def _publish(p):
    with _LOCK:
        STATE["payload"] = p


def build(force=False):
    if STATE["building"]:
        return
    STATE["building"] = True
    try:
        status = {}
        irena, status["irena"] = get_source("irena", load_irena, force=force)
        if irena:
            status["irena"].update(table=irena["table"], missing=irena["missing"])
        twcap, status["tw_cap"] = get_source("tw_cap", load_taiwan_capacity, force=force)
        wb, status["wb"] = get_source("wb", load_worldbank, force=force)
        imp = _imports()
        # 第一階段：先發布（9 國 + 台灣容量），讓頁面立即可用
        cached_pop = {}
        for y in range(2005, datetime.now().year + 1):
            hit = cache_get(f"twpop_{y}", None)
            if hit:
                cached_pop[str(y)] = hit[1]
        status["tw_pop"] = {"state": "ok" if cached_pop else "loading", "years": len(cached_pop)}
        _publish(assemble(irena, twcap, wb, cached_pop, imp, status))
        # 第二階段：補抓台灣歷年人口（已完成年度永久快取）
        if twcap:
            ys = sorted(twcap["rows"]["TWN"].keys())[-12:]
            todo = [y for y in ys if y not in cached_pop]
            errs = []

            def one(y):
                d, st = get_source(f"twpop_{y}", lambda: load_taiwan_population(y), ttl=None)
                return y, d, st

            with ThreadPoolExecutor(max_workers=3) as ex:
                for y, d, st in ex.map(one, todo):
                    if d:
                        cached_pop[y] = d
                    else:
                        errs.append(f"{y}: {st.get('msg', '')}")
            status["tw_pop"] = {
                "state": "ok" if cached_pop and not errs else ("stale" if cached_pop else "unavailable"),
                "years": len(cached_pop),
                "msg": "; ".join(errs[:2]),
                "fetched": _iso(time.time()),
            }
            _publish(assemble(irena, twcap, wb, cached_pop, imp, status))
    finally:
        STATE["building"] = False


def start_background():
    def loop():
        while True:
            try:
                build()
            except Exception:
                pass
            time.sleep(TTL)

    threading.Thread(target=loop, daemon=True).start()
