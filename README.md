# 股票關係網（給媽媽的台股資訊網）

v2 (2026-12-11). Preview: private claude.ai artifact "股票關係網". Source research doc: Claude Doc "台股、美股資料來源整理（股票關係網）".

## What it does
- v2: 關係網 tab = dark navy whole-network map (own small force layout in SVG, no CDN), Taiwan companies teal,
  US companies amber, US drift right. Tap a company → it becomes the current company, its partners light up,
  others dim, view zooms to the neighbourhood ("看整張網" resets). 「只看我的股票」 shows only watchlist
  companies and links among them. Watchlist (我的股票) kept in localStorage 'watch'.
- 新聞: one uniform in-page reading card per item (excerpt from the feed's own summary, or the full
  official notice text; one 「看原文」 button). Scope: this company / 我的股票.
- 分析師 tab: analyst/broker/research mentions from news (tag `analyst`), TWSE TV-hype warning list
  (when live), quality-scoring method and paid options (sources.json analyst_options).
- US companies (NVDA, AMD, AVGO, LRCX) with 10-K-quoted links to TW suppliers.
- (v1) Pick a stock → radial relationship graph (center = stock, around = related companies).
  Line style = evidence strength: solid 官方文件 (財報/年報/重大訊息), dashed 公司官網/新聞稿, dotted 媒體報導.
  Under the graph, one readable card per relation with source, date, quote, link to the original.
- 新聞 tab: the stock's own news, then related companies' news. Sorted by day, then source tier
  (官方公告 > 中央社 > 其他媒體). Near-duplicate headlines from different sources are folded
  ("另有 N 家報導"). Hype headlines and pure price ticks are tagged and hidden by default.
  Each item says why it is shown. Tapped headlines turn grey (stored in the browser only).
- 資料來源 tab: every source, its terms, what was verified; can switch a source off. Excluded sources with reasons.

## Files
- data/sources.json — source registry (add/disable a source here; tier, terms, license).
- data/graph.json — companies + links; every link must carry evidence {source,url,date,quote} and level.
- collector/collect.py — stdlib only. Fetches enabled sources, filters by company aliases/code,
  tags, dedupes, writes data/news.json. Also lists counterparties named in 重大訊息 (交易相對人)
  as link_candidates for review. `--fixtures collector/fixtures` runs offline on saved copies.
- app/index.html — the app template; build.py inlines data → dist/index.html (single file).

## Not done yet / next
- User said yes (2026-12-11) to a public GitHub repo + Actions + Pages, but wants to review the UI first: hold.
- SEC EDGAR collector (8-K Atom) needs a contact email in User-Agent: ask before using his email.
- Live updating: needs a scheduled job (plan: GitHub Actions cron runs collect.py + build.py,
  GitHub Pages serves dist/). Needs a GitHub repo in the user's account — ask first.
  The claude.ai preview cannot fetch other sites (browser policy), so it stays a snapshot.
- TPEx 上櫃重大訊息 API path unverified (disabled).
- Yahoo feed copy seen was from 2026-09; check freshness live.
- Company codes for related companies are from memory except 2330/2454/3711 (seen in TWSE data);
  next step: check against TWSE/TPEx company basic-data open data.
- Collector never ran against live network here (this sandbox blocks those hosts); only on fixtures.

## v3 (2026-12-11)
- 關聯圖改 3D：3d-force-graph 1.80.2（MIT，jsDelivr 載入）。WebGL 不可用時退回 2D SVG。
  參考 github.com/mit-bunny/AI_Influencers_X 的做法（點選聚焦、只亮選中節點的連線、標籤只顯示焦點與鄰近節點），
  該 repo 無授權條款，未複製任何程式碼。
- 介面：參考 Dribbble「Web App UI UX」的版面方向（淺灰單色、左側選單、圓角面板、大標題、數字卡），
  底色比參考暗約 10 亮度（#d4d4d4）。未使用其圖像、品牌或文案。
- 用語改為精簡財經用語（自選股、關聯公司、官方申報、法人觀點等）；關聯依方向顯示角色（客戶／供應商、轉投資／法人股東…），graph.json 客戶關係加 `cust` 欄位。
- GitHub repo 仍待使用者確認介面後再建立。
- v3.1：使用者決定先移除分析師區（無免費資料）。程式、collector 的分析師標記與電視推介名單一併移除；研究資料移到 research/analyst.json，來源文件仍保留分析師一節。
- v3.2：自選股檢視改為可勾選要顯示哪幾檔，連同各自的關聯公司一起畫；可在同一處移出或加入自選。

## v4 (2026-12-11)
- 網址：https://hsuhaocheng.github.io/stock-map/ （GitHub Actions 每日 06:30、18:00 抓資料並重建；每次 push 也會重建）。
- 必須用 Google 帳號登入才能使用（Firebase Authentication，免費 Spark 方案）。登入狀態存在裝置上，每台裝置只需登入一次。
- 自選股存在 Firestore `users/{uid}`，規則見 `firestore.rules`：只有本人能讀寫自己的文件。「我的策略」存在 `strategy/{uid}`，規則只允許一個指定帳號（公開版本用 OWNER_EMAIL 佔位），方法見 `research/strategy.md`。登入後網頁會試讀別人的文件，若讀得到會跳出提醒（代表規則太寬）。
- `data/firebase.json` 裡的 apiKey 是 Firebase 網頁設定，本來就公開，不是密碼；存取權限由登入與 Firestore 規則控制。
  若想再加一層，可在 Google Cloud 主控台把這把金鑰的「應用程式限制」設為 HTTP 參照網址 `hsuhaocheng.github.io/*`（另需保留 `stock-map-340c6.firebaseapp.com/*` 供登入視窗使用）。非必要，由帳號擁有者決定。
- 資訊頁依類型分頁（新聞、財報、法說會、重大訊息、公司新聞稿、聽證會、政策與監管）；3D 圖點公司會跳出小卡片。
- 待辦：SEC 聯絡 email（美股財報、市值）、資料優先順序清單等使用者挑選。
