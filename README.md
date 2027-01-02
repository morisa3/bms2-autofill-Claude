# 公路橋梁填報助手（v10.8）

協助檢測員在「車行橋梁管理資訊系統」（bms2.iot.gov.tw）比對前後期劣化、補齊本期資料、產生檢測員意見、上傳基本照片並回填網站，再同步到本機 Excel 或 Google 試算表的橋梁總表。

- **檢測模式（預設）**：填報作業、並排檢核、照片核對、資料下載
- **完整功能**：另有工作進度（檢測與填寫進度、完工預估、新橋建置、總表工具）與工作月報（雲林、苗栗、南投、臺中）

掃描只讀取網站；送出、寫入與刪除照片都要由使用者按下並確認。

- 討論確認的需求與規則：[templates/docs/規格.md](templates/docs/規格.md)
- 操作說明（簡易版—檢測員）：[templates/docs/操作說明_簡易版.md](templates/docs/操作說明_簡易版.md)
- 操作說明（詳細版—主管）：[templates/docs/操作說明_詳細版.md](templates/docs/操作說明_詳細版.md)
- 主程式與模組說明：[templates/docs/主程式說明.md](templates/docs/主程式說明.md)
- 版本紀錄（目前 `v10.8.000.0`）：[templates/docs/版本紀錄.md](templates/docs/版本紀錄.md)
- Google 試算表總表同步：[templates/docs/Google試算表同步設定.md](templates/docs/Google試算表同步設定.md)（腳本：[templates/scripts/Code.gs](templates/scripts/Code.gs)）
- 核對紀錄共用：[templates/docs/核對紀錄共用設定.md](templates/docs/核對紀錄共用設定.md)（腳本：[templates/scripts/ReviewCode.gs](templates/scripts/ReviewCode.gs)）
- 規則表雲端管理：[templates/docs/規則表雲端同步設定.md](templates/docs/規則表雲端同步設定.md)（腳本：[templates/scripts/RulesCode.gs](templates/scripts/RulesCode.gs)）
- 劣化維修規則本機備份檔：`templates/rules/劣化說明與維修單價v3.xlsx`（雲端同步時自動更新）
- 預設標準總表：`templates/sheets/預設標準總表-115年橋梁總表.xlsx`
- **主程式**：雙擊 `填報助手.vbs`（不開 CMD 視窗）或 `填報助手.bat`

## 架構

```
bridgefill/
  core/   純邏輯（不得匯入 PySide6 或任何瀏覽器模組）：
          規則表（v3 Excel 與 8 張設定工作表）、備註格式、前後期配對、意見生成（詳細／精簡）、
          橋梁總表（bridge_list 讀寫、list_fields 欄位整理、list_layout 欄寬列高）、Google Apps Script 同步、
          scan／temp 資料夾分類（storage）、前期資料排版（prior_sheet）與 Word／PDF 輸出（prior_sheet_docx）、
          排程監看與重複橋名分流、縣市自訂總表、規則表雲端同步
  site/   網站頁面判讀（純邏輯）：登入狀態、網頁解析（pages.py）、唯讀掃描流程與白名單（scan.py）
  ui/     PySide6 介面：主視窗 MainWindow 與依步驟拆分的 Mixin（版面、掃描流程、① 核對、② 回填、③ 意見、
          ④ 照片、⑤ 匯出、⑥ 總表、排程、前期資料、規則表、對話框）、內嵌瀏覽器、隱藏頁面讀取器
```

各模組職責見 [templates/docs/主程式說明.md](templates/docs/主程式說明.md)「程式模組」。

## 資料存放（5.2 四大分區；舊版資料夾啟動時自動搬入，不覆蓋既有檔；5.8 起多一層總表名稱）

| 資料夾 | 內容 |
|---|---|
| `templates\` | 套用文件：`rules\` 規則表、`sheets\` 預設總表、`scripts\` Apps Script（`Code.gs`／`RulesCode.gs`／`ReviewCode.gs`）、`docs\` 說明文件 |
| `workspace\` | 建立資料：`paper\{縣市政府}\`（檢測紀錄，含檢測人員）與 `report\{縣市政府}\`（工作月報年度報表）；`FE_data\{縣市政府}\{編號 橋名 檢測日期}\`（資料下載頁；照片 2 天後自動清理）；`scan\{縣市政府}\{總表名稱}\{總表鄉鎮}\pre-brigdedata\`（前期；維修追溯的舊期與維修紀錄在 `pre-brigdedata\brigde-repair\`）、`pre-brigdeFEdata\`（基本資料）；`temp\{縣市政府}\{總表名稱}\{總表鄉鎮}\now-brigdedata\`、`now-check\`、`now-output\`（本期、核對、完成檔） |
| `output\` | 輸出資料：`reports\` 比對 Excel、`prior_sheets\` 前期資料 Word／PDF／Excel、`exported_lists\` 匯出總表 |
| `user_data\` | 使用者資料：`layout.json`、`keys\`（Google 總表／規則表 `.json` 金鑰自動讀取區）、`schedule\`（各總表網站檢測日期與開工日可遷移排程快取，不上傳雲端）、`browser-profile\`、`review\`、`backup\`、`log\`（交接分享時可依需求遷移 `keys\` 與 `schedule\`） |

- 總表名稱：Google 試算表用連線名稱（預設為試算表名稱），本機用 Excel 檔名；橋不在總表內時省略這一層。舊位置的檔案照常讀得到，可用「依總表歸類前期、基本資料與本期…」搬進總表資料夾。
- 鄉鎮資料夾依這座橋在橋梁總表的工作表決定（依二代系統ID 查；查不到時比對既有編號資料夾，再改用網站的所在鄉區）。
- 帳號密碼與 Google Apps Script 金鑰存在 Windows「認證管理員」；`layout.json` 只存網址與畫面設定。將匯出的 Google 試算表／規則管理表連線 `.json` 放入 `user_data\keys\`，開啟程式時即會自動辨識並匹配載入（換電腦時也會自動補齊認證管理員金鑰）。

## 開啟

- 封裝版：解壓後在「公路橋梁填報助手-v版本號」資料夾內雙擊 `公路橋梁填報助手-v版本號.exe`（整個資料夾要一起保留）。
- 原始碼版：雙擊 **`填報助手.vbs`**（不開 CMD 視窗；第一次會先以 `填報助手.bat` 建立環境）。
- 版本號：`x.y.zzz.0`（y 新功能、zzz 錯誤修正），見 [templates/docs/版本紀錄.md](templates/docs/版本紀錄.md)。

## 封裝（Windows）

### 本地封裝（平常用這個，不用 GitHub 額度）

雙擊 **`本地封裝.bat`**。第一次會建立封裝專用的 `.venv-build`（需要 Python 3.12 與網路），不會動到平常開程式的 `.venv`；之後套件沒有變動就不用再下載。

- 完成後自動打開 `release\`，裡面有「公路橋梁填報助手-v版本號」資料夾與同名的 `.zip`，把 `.zip` 發給使用者即可。
- 打包後會自動測試內嵌瀏覽器能不能啟動，失敗就不產生發佈檔。
- 只會放入指定的範本與說明文件；`templates\sheets\` 裡自己的總表、金鑰與掃描資料都不會包進去。
- 核心測試預設不跑；要跑就在詢問時按 `Y`，或執行 `本地封裝.bat --tests`。
- 舊版本的發佈檔會留在 `release\`，不需要時自行刪除。

### 雲端封裝（備用）

手動執行 GitHub Actions「建置 Windows 單一執行檔」，完成後在該次執行的 Artifacts 下載，只保留 1 天。內容與本地封裝相同。

兩種方式都是 PyInstaller --onedir（資料夾版，啟動較快、較不易被防毒誤判；exe 帶檔案版本資訊）。資料夾裡有 exe、`_internal\`、`templates\` 下的規則表、預設總表、Apps Script、
規則管理表範本與說明文件，以及空的 `user_data\keys\`、`user_data\schedule\`。要增減內容時，`packaging/build_local.py` 與 `.github/workflows/build-windows.yml` 要一起改。

## 執行測試

```bash
pip install -r requirements-dev.txt
python -m pytest -q -ra
```

- **每次推送**：GitHub Actions「完整測試（含畫面與內嵌瀏覽器）」在 Linux 跑全套（含主視窗、內嵌瀏覽器測試）；Windows 建置只跑核心測試。
- **封裝前**：在本機執行 `完整測試.bat`，連同 `fixtures\private` 的真實橋梁資料測試一起跑（雲端沒有這些資料，會略過）。
- 測試中開出沒人回應的對話框，20 秒後自動關閉並讓該測試失敗（`tests/conftest.py`）；單項測試最長 10 分鐘（pytest-timeout），不會整套卡住。
