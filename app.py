import io
import os

from flask import Flask, abort, jsonify, render_template, request, send_file
try:
    from flask_compress import Compress
except ImportError:  # 本機沒裝時仍可執行（Render 會安裝）
    Compress = None
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import data_sources as ds

app = Flask(__name__)
app.config["COMPRESS_MIMETYPES"] = ["text/html", "text/css", "application/javascript", "application/json", "text/javascript"]
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 3600
if Compress:
    Compress(app)

ds.start_background()
NAMES = {c[0]: c[1] for c in ds.COUNTRIES}
TECH_ZH = {t["key"]: t["zh"] for t in ds.TECH_LIST}
TECH_CAT = {t["key"]: t["cat"] for t in ds.TECH_LIST}
CAT_ZH = {"ren": "再生能源", "non": "非再生能源", "mixed": "其他（IRENA 另列）"}


@app.get("/healthz")
def healthz():
    return "ok"


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/country/<code>")
def country(code):
    code = code.upper()
    if code not in NAMES:
        abort(404)
    return render_template("country.html", code=code, name=NAMES[code])


@app.get("/api/data")
def api_data():
    p = ds.STATE["payload"]
    if not p:
        return jsonify({"ready": False, "message": "正在向 IRENA／世界銀行／台灣政府開放資料取得最新資料…"}), 202
    r = jsonify(p)
    r.headers["Cache-Control"] = "public, max-age=120"
    return r


# ---------------------------------------------------------------- 計算
def calc(code, year):
    rec = (ds.STATE["payload"]["data"].get(code, {}) or {}).get(str(year))
    if not rec or not rec["cap"]:
        return None
    ren = sum(v for k, v in rec["cap"].items() if TECH_CAT[k] == "ren")
    non = sum(v for k, v in rec["cap"].items() if TECH_CAT[k] == "non")
    mix = sum(v for k, v in rec["cap"].items() if TECH_CAT[k] == "mixed")
    return {"rec": rec, "ren": ren, "non": non, "mix": mix, "total": ren + non + mix, "pop": rec["pop"]}


def wpc(mw, pop):
    return mw * 1e6 / pop if pop else None


def _style(ws, widths):
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF", size=12)
        c.fill = PatternFill("solid", fgColor="A9603C")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


@app.get("/export.xlsx")
def export_xlsx():
    p = ds.STATE["payload"]
    if not p:
        abort(503)
    codes = [c for c in (request.args.get("countries") or ",".join(ds.CODES)).upper().split(",") if c in NAMES]
    year = request.args.get("year") or (p["years"][-1] if p["years"] else None)
    allyears = request.args.get("all") == "1"
    wb = Workbook()

    ws = wb.active
    ws.title = "7.b.1 摘要"
    ws.append(["國家", "年份", "再生能源裝置容量 (MW)", "人口 (人)", "人均再生能源 (W/人)", "非再生能源裝置容量 (MW)",
               "再生佔比 (%)", "非再生佔比 (%)", "容量來源", "人口來源"])
    ys = [str(y) for y in p["years"]] if allyears else [str(year)]
    for code in codes:
        for y in ys:
            c = calc(code, y)
            if not c:
                continue
            tot = c["total"] or None
            ws.append([NAMES[code], int(y), round(c["ren"], 3), c["pop"],
                       wpc(c["ren"], c["pop"]), round(c["non"], 3),
                       c["ren"] / tot * 100 if tot else None, c["non"] / tot * 100 if tot else None,
                       c["rec"]["cap_src"], c["rec"]["pop_src"]])
    _style(ws, [12, 8, 22, 16, 20, 24, 14, 14, 16, 16])
    for r in ws.iter_rows(min_row=2):
        r[2].number_format = r[5].number_format = "#,##0.0"
        r[3].number_format = "#,##0"
        r[4].number_format = "#,##0.0"
        r[6].number_format = r[7].number_format = "0.0"

    for cat, title in (("ren", "再生能源分項"), ("non", "非再生能源分項")):
        w = wb.create_sheet(title)
        w.append(["國家", "年份", "能源別", "裝置容量 (MW)", "人均 (W/人)", "占總裝置容量 (%)"])
        for code in codes:
            for y in ys:
                c = calc(code, y)
                if not c:
                    continue
                for k, v in sorted(c["rec"]["cap"].items(), key=lambda kv: -kv[1]):
                    if TECH_CAT[k] != cat:
                        continue
                    w.append([NAMES[code], int(y), TECH_ZH[k], round(v, 3), wpc(v, c["pop"]),
                              v / c["total"] * 100 if c["total"] else None])
        _style(w, [12, 8, 34, 18, 16, 18])
        for r in w.iter_rows(min_row=2):
            r[3].number_format = r[4].number_format = "#,##0.0"
            r[5].number_format = "0.0"

    src = wb.create_sheet("資料來源")
    src.append(["項目", "說明"])
    for row in [
        ("指標", "SDG 7.b.1 再生能源發電裝置容量（每人瓦特，W/人）= 再生能源裝置容量(MW) × 10^6 ÷ 人口"),
        ("容量：挪威、德國、澳洲、美國、中國、日本、巴西、英國、韓國", "IRENA IRENASTAT（pxweb.irena.org）"),
        ("容量：台灣", "經濟部能源署 發電裝置容量年資料（政府資料開放平臺 data.gov.tw/dataset/16480）"),
        ("人口：挪威、德國、澳洲、美國、中國、日本、巴西、英國、韓國", "World Bank Open Data，指標 SP.POP.TOTL"),
        ("人口：台灣", "內政部戶政司開放資料 RIS（ODRP004），年底各村里人口加總"),
        ("資料更新時間 (UTC)", p["updated"]),
        ("備註", "抽蓄水力依 IRENA 與能源署分類列為非再生能源；IRENA 的混合式水力另列，不計入再生或非再生合計。"),
    ]:
        src.append(row)
    _style(src, [50, 110])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"SDG7b1_{'all' if allyears else year}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/template.xlsx")
def template_xlsx():
    wb = Workbook()
    a = wb.active
    a.title = "容量"
    a.append(["國家代碼", "年份", "能源別代碼", "容量MW"])
    _style(a, [12, 8, 16, 14])
    b = wb.create_sheet("人口")
    b.append(["國家代碼", "年份", "人口"])
    _style(b, [12, 8, 16])
    c = wb.create_sheet("代碼對照")
    c.append(["類型", "代碼", "名稱"])
    for code, zh, _ in ds.COUNTRIES:
        c.append(["國家", code, zh])
    for t in ds.TECH_LIST:
        c.append([CAT_ZH[t["cat"]], t["key"], t["zh"]])
    _style(c, [18, 16, 40])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="SDG7b1_匯入範本.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/import")
def import_xlsx():
    f = request.files.get("file")
    if not f:
        return jsonify({"ok": False, "message": "沒有收到檔案"}), 400
    try:
        wb = load_workbook(f, read_only=True, data_only=True)
    except Exception:
        return jsonify({"ok": False, "message": "無法讀取，請上傳 .xlsx 檔（可先下載匯入範本）"}), 400
    imp, warn = {"cap": [], "pop": []}, []
    if "容量" in wb.sheetnames:
        for i, r in enumerate(wb["容量"].iter_rows(min_row=2, values_only=True), 2):
            if not r or r[0] is None:
                continue
            try:
                code, y, tech, mw = str(r[0]).upper().strip(), int(r[1]), str(r[2]).strip(), float(r[3])
                assert code in NAMES and tech in ds.TECH_KEYS and mw >= 0
                imp["cap"].append({"code": code, "year": str(y), "tech": tech, "mw": mw})
            except Exception:
                warn.append(f"容量 第 {i} 列略過")
    if "人口" in wb.sheetnames:
        for i, r in enumerate(wb["人口"].iter_rows(min_row=2, values_only=True), 2):
            if not r or r[0] is None:
                continue
            try:
                code, y, pop = str(r[0]).upper().strip(), int(r[1]), float(r[2])
                assert code in NAMES and pop > 0
                imp["pop"].append({"code": code, "year": str(y), "pop": pop})
            except Exception:
                warn.append(f"人口 第 {i} 列略過")
    ds.save_imports(imp)
    ds.STATE["building"] = False
    ds.build()
    return jsonify({"ok": True, "cap_rows": len(imp["cap"]), "pop_rows": len(imp["pop"]), "warnings": warn[:10]})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
