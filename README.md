# SDG 7.b.1 再生能源（人均瓦特）管理系統

Flask + Chart.js。所有統計數字都在執行時從公開來源即時取得，程式碼內沒有寫死任何統計值。

## 資料來源
| 項目 | 來源 |
|---|---|
| 9 國容量（挪威、德國、澳洲、美國、中國、日本、巴西、英國、韓國） | IRENA IRENASTAT PxWeb API，自動選用最新的 `Country_ELECSTAT_*` 資料表 |
| 台灣容量 | 經濟部能源署「發電裝置容量年資料」（data.gov.tw/dataset/16480，CSV） |
| 9 國人口 | World Bank Open Data `SP.POP.TOTL` |
| 台灣人口 | 內政部戶政司 RIS 開放資料 `ODRP004`（年底各村里人口加總） |

人均瓦特 = 容量(MW) × 10^6 ÷ 人口。

## 速度與穩定
- 啟動時背景抓資料，結果寫入快取（預設 12 小時），之後每次開頁面都是讀快取。
- 來源暫時連不上時，沿用上次成功的資料並在頁面標示「沿用上次成功資料」，不會跳錯誤。
- 瀏覽器端用 localStorage 先顯示上次資料，再背景更新；伺服器端 gzip 壓縮。

## 本機執行
    pip install -r requirements.txt
    python app.py        # http://localhost:5000

## 上傳 GitHub 並部署 Render
1. 在此資料夾執行：`git init && git add . && git commit -m "init"`，推到你的 GitHub repo。
2. Render → New → Blueprint（會讀 `render.yaml`），或 New → Web Service：
   - Build: `pip install -r requirements.txt`
   - Start: `gunicorn app:app --workers 1 --threads 8 --timeout 120 --bind 0.0.0.0:$PORT`
3. 必須維持 `--workers 1`（背景更新與快取共用同一程序）。
4. Render 免費方案閒置會休眠，第一次喚醒需等候數十秒；磁碟為暫存，重啟後會重新抓取。

## Excel
- 匯出：總覽頁「匯出 Excel」（目前選擇／全部年份）、國家頁「匯出本國 Excel」。
- 匯入：先下載範本，填入「容量」「人口」兩張表（能源別代碼見「代碼對照」）。匯入值會優先於線上資料並標示「Excel 匯入」。
