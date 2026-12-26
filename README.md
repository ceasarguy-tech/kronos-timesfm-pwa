---
title: PulseForecast Kronos TimesFM
emoji: 📈
colorFrom: blue
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
---

# PulseForecast · Kronos × TimesFM 3.0 台美股雙模型預測 PWA

一款專為 **Android 手機（PWA 一鍵加入主畫面）** 設計的個人股票短期預測小程式。輸入任意**台股或美股代號**，即可透過受 **API Key** 保護的後端即時執行 **Kronos-small** 與 **Google TimesFM 3.0** 未來 **5 日或 10 日**雙模型推演，並結合 **Gemini** 生成白話繁體中文解讀摘要與互動走勢圖。

---

## 核心功能

- **台股 ＋ 美股自動識別**：
  - 台股：輸入 `2330`、`0050`、`8069` 會自動先查上市 `.TW`、再自動回退上櫃 `.TWO`，套用台股 **±10% 漲跌停截斷**、**分級升降單位（tick）**、**TWSE 休市日曆**與 `^TWII`＋`^VIX` 大盤共變數。
  - 美股：輸入 `NVDA`、`AAPL`、`BRK.B` 自動轉換格式，套用美股 **±18% 幻覺波動護欄**、`$0.01` 精度、**NYSE 官方休市日曆**與 `SPY`＋`^VIX` 共變數。
- **雙模型即時推論（未來 5 日 ／ 10 日）**：
  - **Kronos-small（24.7M，MIT）**：金融 K 線專用基礎模型，多次採樣輸出每日預測收盤價與 15%–85% 機率區間。
  - **TimesFM 3.0（330M，Non-Commercial）**：Google Research 多變量時間序列基礎模型，納入個股 OHLCV 與大盤共變數，輸出原生 p10–p90 機率帶。
- **Gemini 雙模型白話解讀**：使用最新 `google-genai` SDK（Interactions API，預設 `gemini-helium`），自動比對雙模型共識／分歧、整理重點訊號、風險提醒與關鍵觀察價位；未填 Gemini Key 時會自動切換為規則版白話摘要。
- **API Key 安全保護 ＋ 當日 SQLite 快取**：
  - 後端以常數時間比對驗證 `X-API-Key` 並附每分鐘 Rate Limit，避免算力被外部濫用。
  - 同一標的於同一交易日與相同天數（5/10 日）會自動命中快取秒回；點「↻ 重算」可強制更新。
- **Android 優先 PWA**：支援 Chrome「安裝到主畫面」、單手查詢、常用自選股收藏、紅漲綠跌／綠漲紅跌一鍵切換、觸控滑動十字游標雙模型走勢圖。

---

## 推薦部署：Modal.com（免費 Starter 方案，每月送 $30 免費額度）

Modal 按秒計費、閒置 5 分鐘後自動縮減為 0（不計費），並透過 **Modal Volume** 永久快取 Kronos 與 TimesFM 3.0 模型權重，免付月費就能流暢執行 4 vCPU / 8 GiB RAM 容器。

### 步驟 1：先同意 TimesFM 3.0 模型條款並取得 `HF_TOKEN`
1. 登入 Hugging Face，前往 [`google/timesfm-3.0-pytorch`](https://huggingface.co/google/timesfm-3.0-pytorch) 點選 **Agree and access repository**。
2. 到 Hugging Face **Settings → Access Tokens → + Create new token**，建立一把 **Read** 權限的 Token（`hf_...`）。

### 步驟 2：在 Modal 建立帳號與 Secret
1. 前往 [Modal.com](https://modal.com) 註冊免費 Starter 帳號（含每月 `$30` 免費算力額度）。
2. 在 Modal 左側選單點 **Secrets → Create new secret → Custom**：
   - **Secret Name** 請務必填為：`pulseforecast-secrets`
   - 新增以下三個 Key / Value：

| Key | 必填 | 說明 |
| :--- | :---: | :--- |
| `APP_API_KEY` | 必填 | 您自訂的保護密碼（手機 PWA 開啟「⚙ 設定」時輸入一次） |
| `HF_TOKEN` | 必填 | 步驟 1 取得的 Hugging Face Read Token（`hf_...`） |
| `GEMINI_API_KEY` | 建議 | Google AI Studio 的 Gemini API Key（生成雙模型白話摘要用） |

### 步驟 3：免安裝本機工具，直接用 GitHub Actions 一鍵部署（推薦）
1. 在 Modal 右上角頭像 → **Settings → API Tokens → New Token**，取得 `MODAL_TOKEN_ID`（`ak-...`）與 `MODAL_TOKEN_SECRET`（`as-...`）。
2. 打開本 GitHub Repo 的 **Settings → Secrets and variables → Actions → New repository secret**，新增：
   - `MODAL_TOKEN_ID`
   - `MODAL_TOKEN_SECRET`
3. 切到 GitHub 的 **Actions** 分頁 → 點 **Deploy to Modal** → 按 **Run workflow**（勾選 `prewarm_weights` 順便把雙模型權重預先存進 Modal Volume）。
4. 部署完成後，在 Actions Log（或 Modal Dashboard → Apps → `pulseforecast`）就能看到專屬 HTTPS 網址：
   `https://<您的Modal帳號>--pulseforecast-web.modal.run`

> 若您習慣從電腦終端機手動部署，也可以直接執行：
> ```bash
> pip install modal
> modal setup
> modal deploy modal_app.py
> modal run modal_app.py::download_weights   # 選填：預先下載權重至 Volume
> ```

### 步驟 4：在 Android 手機安裝成桌面 App
1. 使用手機 **Chrome** 開啟您的 Modal 網址：`https://<您的Modal帳號>--pulseforecast-web.modal.run`
2. 點右上角 **「⚙ 設定」**，貼上您設定的 `APP_API_KEY` → 點「測試連線」→「儲存設定」。
3. 點右上角出現的 **「安裝 App」**（或 Chrome 選單「加到主畫面」），即可在桌面以全螢幕獨立 App 方式使用！

---

## 其他部署方式（Docker / Cloud Run / HF Spaces PRO）

本專案同時保留標準 [Dockerfile](Dockerfile)（Port `7860`），可直接部署於 **Google Cloud Run**、自有 VPS 或 **Hugging Face Spaces（PRO）**。

---

## 本機開發與測試

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --index-url https://download.pytorch.org/whl/cpu torch
pip install -r requirements.txt

# 展示模式（不下載模型權重，秒開測 UI 與 API）
MOCK_MODELS=true APP_API_KEY=demo-key uvicorn app.main:app --reload --port 7860

# 執行單元與整合測試
pytest -v
```

---

## API 呼叫範例

除 PWA 外，任何 Android 捷徑（HTTP Shortcuts）或腳本皆可直接呼叫：

```bash
curl -X POST "https://<your-modal-user>--pulseforecast-web.modal.run/v1/forecast" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <YOUR_APP_API_KEY>" \
  -d '{"symbol": "2330", "horizon": 5, "include_ai_summary": true}'
```

---

## 授權與免責聲明

- 本專案程式碼與內嵌 `kronos_model` 採用 MIT License。
- **TimesFM 3.0 權重授權**：`google/timesfm-3.0-pytorch` 依 Google Research `timesfm-non-commercial-license-v1.0` 授權，**僅限個人研究與非商業用途**。
- **投資風險提示**：模型輸出皆為歷史時間序列統計推演與 AI 輔助整理，不構成任何投資建議或獲利保證。
