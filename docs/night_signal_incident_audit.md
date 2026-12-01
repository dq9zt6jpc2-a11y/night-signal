# NIGHT SIGNAL 再発防止監査（2026-12-01 JST）

## 判定基準

修正PRのマージ、回帰テスト、実データの再処理、読者側での定刻完全公開は別々の証拠とする。
マージだけで障害を閉じない。連続7日間の19時までの完全版（pending=0）の読者側確認、
鮮度・関連性・重要ニュースの事後監査を運用上の完了条件とする。
未知の障害や全世界のニュースの完全捕捉は証明できない。ソース不達と「更新なし」を区別する。

## 2026-12-01 01時台の追跡監査（追記）

- 11月30日号の訂正版: 読者側照合 01:36:44 JST、45記事、pending=0、旧IPO・FALCON暗号記事を除外。19:00のSLAは未達。[公開処理](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46463511977)、[Pages](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46463756772)。読者照合履歴は消さない。
- #96: 最大3回の進展付き補完、実際に17→12→7→6。#97: 再判定とFed up誤分類対策。#98: 元のreview blobに束縛された8件の訂正、57候補リプレイと45件・pending=0を検証。
- #99: 発行日引継ぎ・期限証跡の異常注入試験。[編集CI](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46464583803)、[main CI](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46465005479)。遅延公開を定刻合格にしないことを[本番監視](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46465005602)で実証。
- #100: 重複待機後の再照合、収集起動の独立経路を追加。[PR CI](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46465598580)、[main CI](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46465755120)。ChatGPT収集起動予備は毎日13:20 JSTに有効化済み、初回実行前。既存主編集・復旧・監査タスクは維持。
- 11/28収集失敗ログ: OpenAI未確認watch topic（run 46107974175）。11/29の12:29実行は窓前待機（46220579323）、18:44のrunで封印引継ぎ（46248839779）。外部スケジューラ遅延に備えるが、GitHub/ChatGPT/無料推論サービスすべての停止やquotaを保証できない。
- [修正別CI証拠台帳](night_signal_pr_verification.md): #1–100全マージ、最終head/merge SHAに直接対応する合格CIは49件、51件は該当証跡未取得。全現行self-testと障害シミュレーションを変更時CIに組み込み、今後の未検証変更を防ぐ。旧対策の個別再現が存在しないものはOPENのまま。7日連続定刻完全公開と重要情報監査は別途実測が必要。

## 最新の反証（11月30日号）

- 12月1日00:10:35、36記事・17未完了。00:21:32、41記事・12未完了。
- 保存済み読者照合: cloud-feedback/2026-11-30/status.json on night-signal-feedback-2026-11-30.
- 公開実行: [46449015894](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46449015894)。
- 主担当の最終記録: 11/28 evidence_missing、復旧担当: 11/24 recovery_exhausted。
- 11/25–30の定刻公開は確認できず、6日連続未達。成功の宣言は禁止。
- 41記事版にはFALCON署名方式をSpaceXとして掲載、旧IPOを新規出来事として掲載。
- 残り12候補には異なるOpenAIイベントの混同、広告・コメント・著者略歴の必須事実化、
  翻訳の桁違い、タイトル未修正、関連性の低い個人の鶏飼育記事が存在。
- 既存封印済み根拠・公開履歴は書き換えない。新規収集側の本文清掃と
  2026-12-01以降の分類・イベント分割ポリシーを追加。旧号の再処理テストを維持。

## 障害群別の証明状況

| 障害群 | 対策の主なPR | テスト・証拠 | 未解決の反証 |
|---|---|---|---|
| 発行日、期限、スケジューラ、収集遅延 | 1,2,8,11,21,26,27,36–45,56,72–75,80,83,88–90,92,94 | スケジュール/復旧テスト、読者確認 | 6日連続期限未達、外部スケジュール遅延 |
| 根拠取得、再利用、出典と翻訳、事実不足 | 4–7,12–16,20,23–25,31–35,47,49–52,58,67–71,76,78–82,84,93–94 | 11/30実データ57候補、12件pendingを確認 | 事実の誤訳・雑音・必須事実の選別、編集能力 |
| 旧情報、対象違い、重要性、重複 | 3,17–19,22,28–35,85–87,91 | 旧発表・無関連・規制の個別回帰 | 11/30 SpaceX FALCON誤分類、旧IPO、混在イベント |
| 編集担当、代替AI、再試行 | 6,11,44–45,49–51,53–58,67–84,88–94 | 保存済み候補再利用、部分公開の復旧を実証 | 主編集タスクID/正常稼働未確認、無料枠と全件解決未証明 |
| Pages、同一内容、配信競合 | 9–10,21,42–43,46,48,59–66,88–90,92–94 | 11/30の公開と読者側全リンク照合 | 定刻完全版の実績不足 |
| Vision・重要な兆し、網羅性 | 12,20,33–35,39–40,85,91 | 監視テーマ別監査 | 捕捉率・重要ニュースの独立事後検証未実施 |

テストログ: [93 editorial](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46447952315), [93 recovery](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46447952447), [94 replay](https://github.com/dq9zt6jpc2-a11y/night-signal/actions/runs/46448866469).
94の57候補リプレイは36件合格・17件pending・4件除外の保存済み版の再現であり、全57候補の編集合格ではない。
本番での段階的な対策は、実際の未完了ゼロ・品質・定刻達成までOPENとする。

## 全修正履歴の照合台帳

2026-12-01 JST時点のGitHub pull list APIから取得した1–94のマージ状態。
PR単位で全件の実運用再発防止を証明したものではない。過去ログの欠落・テスト未確認は閉鎖根拠としない。

| PR | 修正タイトル | マージ | マージコミット |
|---|---|---|---|
| [#1](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/1) | Restore publication watchdog and retain material qualifiers | merged | 43eb3be462b4 |
| [#2](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/2) | Align publication deadline with the active editorial window | merged | dff9cb965508 |
| [#3](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/3) | Exclude unrelated National Codex Committee updates | merged | 0e71206b873e |
| [#4](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/4) | Validate final Evidence before reuse and handoff | merged | 6d9c3e9dc8ee |
| [#5](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/5) | Fix yen amount verification for Nov 15 review | merged | d66d66d199ab |
| [#6](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/6) | Surface exhausted editorial correction before publication deadline | merged | 3e0aeb67b047 |
| [#7](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/7) | Correct Flight 15 booster timing and watch topic | merged | 887f9d97dcfb |
| [#8](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/8) | Detect missing daily issues and unblock corrections | merged | 5180960418e0 |
| [#9](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/9) | Redeploy verified corrections to the current public issue | merged | fbba1faa52ce |
| [#10](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/10) | Normalize published title whitespace during audit | merged | db2e77384397 |
| [#11](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/11) | Check daily editor before recovery window | merged | af61e80ecd95 |
| [#12](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/12) | Improve source-grounded review and expose coverage gaps | merged | 7de619f7cbf4 |
| [#13](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/13) | Verify full Japanese counts against source facts | merged | 1d9089284094 |
| [#14](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/14) | Exclude post-article market widgets from required facts | merged | eaa45daf69cd |
| [#15](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/15) | Verify Indian numeric notation in Japanese summaries | merged | 4894b945d8c2 |
| [#16](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/16) | Keep verified music milestones in the editorial queue | merged | 2df88fc4b142 |
| [#17](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/17) | Merge duplicate streaming milestones across search topics | merged | 29bf3dc396b6 |
| [#18](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/18) | Keep confirmed stadium tour announcements eligible | merged | fd2afbc02c55 |
| [#19](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/19) | Keep unrelated Latin words out of investment filters | merged | 655f3a961913 |
| [#20](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/20) | Show which source channels were reachable | merged | 201f6316e721 |
| [#21](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/21) | Keep publication recovery bound to the reviewed issue date | merged | b8bc77fb509a |
| [#22](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/22) | Restore the official Lilas news source | merged | f3ecb8cca93f |
| [#23](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/23) | Preserve complete editorial rejections for recovery | merged | 574d5ad8847c |
| [#24](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/24) | Identify which summary points fail format checks | merged | 9e62f446bcad |
| [#25](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/25) | Retain verified events when fixing unsupported claims | merged | 8db8605a1700 |
| [#26](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/26) | Align the watchdog policy with its installed schedule | merged | ffed59f19d5e |
| [#27](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/27) | Check publication schedules before deployment | merged | 0e1b91864c0e |
| [#28](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/28) | Remove the stale Astemo appointment card | merged | da20965e569f |
| [#29](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/29) | Filter expired appointment plans before editorial review | merged | f9b59ee93551 |
| [#30](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/30) | Remove the republished HRC appointment | merged | f44755a8e93c |
| [#31](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/31) | Exclude related-link sections from article evidence | merged | 4f3bb3fe5844 |
| [#32](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/32) | Reject expired plans across editorial categories | merged | 0752c82dd257 |
| [#33](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/33) | Follow dated article links from official news indexes | merged | ada3a1e5ced2 |
| [#34](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/34) | Collect verified completed scores independently of news search | merged | cd0a41d6c78b |
| [#35](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/35) | Flag omitted official results in daily editorial checks | merged | 9f0515410208 |
| [#36](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/36) | Detect overdue NIGHT SIGNAL publication after collection | merged | 742c4cac797f |
| [#37](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/37) | Bind NIGHT SIGNAL deadline checks to the issue date | merged | 42f6f84e946b |
| [#38](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/38) | Keep NIGHT SIGNAL missed issues visible across days | merged | d9b308235ef9 |
| [#39](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/39) | Align NIGHT SIGNAL requirements with the 19:00 JST vision | merged | c7319403c6ea |
| [#40](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/40) | Define end-to-end acceptance for the personalized daily brief | merged | 780cc8a5c72d |
| [#41](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/41) | Prepare NIGHT SIGNAL for publication before 19:00 JST | merged | d4792a51e531 |
| [#42](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/42) | Recover missing collection earlier and verify published details | merged | f1ffe80fed85 |
| [#43](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/43) | Record reader verification time and deployed version | merged | 930590116f6f |
| [#44](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/44) | Verify missing handoffs before recovery | merged | 8229598f575d |
| [#45](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/45) | Recheck collection recovery and preserve handoff evidence | merged | 5585ac543d96 |
| [#46](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/46) | Record verified article versions and distinguish archive retention | merged | 11a4741c1b3a |
| [#47](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/47) | Retain verified handoff inputs for missed-issue recovery | merged | 7f84fde586ee |
| [#48](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/48) | Preserve first reader verification beyond log retention | merged | fb4d90119bd0 |
| [#49](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/49) | Preserve exact summary diagnostics for targeted editorial recovery | merged | 7b1a82fce7f5 |
| [#50](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/50) | Require source-to-summary preflight for all editorial submissions | merged | fe0fd785e490 |
| [#51](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/51) | Preserve completed editorial parts for unattended continuation | merged | bb60a9a5e20d |
| [#52](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/52) | Recognize source-equivalent reporting periods in editorial validation | merged | 313dc3b7bc54 |
| [#53](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/53) | Add a non-publishing editorial preflight mode | merged | fa2742a7e4b8 |
| [#54](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/54) | Trigger preflight from a draft and return versioned diagnostics | merged | c009a2bb4e71 |
| [#55](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/55) | Hand a passing current draft to the existing release workflow | merged | 7b56b4766a12 |
| [#56](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/56) | Continue safe automatic publication for validated late issues | merged | 97767c4769bd |
| [#57](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/57) | Validate independent NIGHT SIGNAL editing in isolation | merged | ac3f66d74fe1 |
| [#58](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/58) | Keep trial progress through independent model timeouts | merged | 4b68af7a7519 |
| [#59](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/59) | Bind reviewed Pages recovery to the intended run and content | merged | c46945721556 |
| [#60](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/60) | Wait for the uploaded Pages artifact before deployment | merged | f1c854374603 |
| [#61](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/61) | Deploy the verified Pages artifact by ID | merged | da2043d5106f |
| [#62](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/62) | Keep reader verification for each corrected issue version | merged | 7a0e0cab3f6d |
| [#63](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/63) | Consult reader verification after archive rotation | merged | 2e8804c3da89 |
| [#64](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/64) | Restore the previously working Pages adapter after API rejection | merged | 9bc640a77155 |
| [#65](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/65) | Test direct Pages deployment with the checkout SHA | merged | 21d9ce1adeda |
| [#66](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/66) | Use verified artifact IDs for reviewed Pages publication | merged | 486b99e6e3c2 |
| [#67](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/67) | Recover independent editor on repeated content and retain historical inputs | merged | 850d09f7edf7 |
| [#68](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/68) | Resume independent editor with version-matched checkpoints | merged | 95711dff3e45 |
| [#69](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/69) | Resume an interrupted full independent edit once | merged | 77d5d3cb8664 |
| [#70](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/70) | Record independent editor handoff feasibility in publication audits | merged | 8e6027013aef |
| [#71](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/71) | Isolate slow or failed independent editorial candidates | merged | b560c64292f1 |
| [#72](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/72) | Move the recovery watchdog into the independent editor handoff window | merged | 9b8ecdbcb119 |
| [#73](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/73) | Connect the watchdog to an opt-in editor probe | merged | 26b1f3a0cd89 |
| [#74](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/74) | NIGHT SIGNALの独立編集容量と復旧の起動条件を修正 | merged | 3e592688823e |
| [#75](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/75) | 主担当が起動しない場合の独立編集を前倒し | merged | 731e28c8cb72 |
| [#76](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/76) | 独立編集の各保存結果に公開時と同じ根拠検査を適用 | merged | 5778b8f470ac |
| [#77](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/77) | 編集を見送った監視実行が公開を誤起動するのを防ぐ | merged | 880353663555 |
| [#78](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/78) | 本文未取得の候補を既存の根拠検査で確定し、編集枠を本文のある記事へ回す | merged | e19ac9b57c02 |
| [#79](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/79) | 通信障害後にも不足事実の訂正を行い、全体の再試行上限を維持 | merged | 4d42f36ffc48 |
| [#80](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/80) | 両編集担当が前日から停止している場合は資料確定時に予備編集を起動 | merged | 42ebc9ee12a6 |
| [#81](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/81) | 編集出力を短縮し、上限時は根拠選択と本文生成を分割 | merged | 7c98562af81f |
| [#82](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/82) | HTTP 429後の編集を、待機期限と残り時間を確認して一度だけ自動再開 | merged | 0b1303df86ba |
| [#83](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/83) | 早い時間帯の収集失敗を完了通知から自動復旧 | merged | 872a8a5f057e |
| [#84](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/84) | 検索障害で未確認のテーマだけ収集内で再試行する | merged | 5ee439e06631 |
| [#85](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/85) | NIGHT SIGNAL: fix stale OpenAI recaps and AI supply-chain coverage | merged | 3c974e626252 |
| [#86](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/86) | Fix F1 relevance and PU classification | merged | f7513892b5be |
| [#87](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/87) | Require economic subject rather than incidental macro keywords | merged | 46889c07c38d |
| [#88](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/88) | Prevent missed or falsely successful daily publication | merged | 53d211e21d20 |
| [#89](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/89) | Regression-test bounded publication recovery and reader verification | merged | f9c85ae54b67 |
| [#90](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/90) | Harden same-day collection, editor readiness and supplement recovery | merged | d40a52046f01 |
| [#91](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/91) | Prioritize fresh material deltas and Vision-leading evidence | merged | 15b8c3923634 |
| [#92](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/92) | Prevent Nov 30 headline-gate failures and recover sealed reviews after deadline | merged | 327dd55ff12a |
| [#93](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/93) | Repair unsupported claims from exact evidence and resume incomplete editions | merged | 588ccb4271d5 |
| [#94](https://github.com/dq9zt6jpc2-a11y/night-signal/pull/94) | Measure complete on-time releases and replay real full-day evidence | merged | c99e382698b1 |

## 2026-12-01実運用の自己検証（23時台）

- 13:23予備起動 → 13:40:07収集完了 → 13:56:25初回読者確認 pending=33 → 14:04:29 pending=26 → 15:10:29 pending=25 → 17:01:39 pending=24。88候補、57記事、7除外。定刻閲覧可能だが完全版SLA未達。収集run 46575403216、初版46579055369、最終版46602934890、期限未達46637281432。
- manifest: 130 source checks, 451 discovery checks, 926 observed URLs, 74 depth queries, 22 resolved depth candidates. 1818 source fact candidates, 830 overflow, 44 sources with overflow. Overflow is a limitation, not proof that all omitted facts are material. 北米検索15不達。SoftBank、YOASOBI、BREXの掲載ゼロは新規情報ゼロの証明ではない。
- 独立照合: Dallas Fed 11/30 Texas manufacturing output index 4.4 (11pt decrease), https://www.dallasfed.org/research/surveys/tmos/2026/2611; data center business survey https://www.dallasfed.org/research/surveys/tbos/2026/2611q (15%+ involved, 40%+ positive expectations). Neither published in Dec1 issue. Add direct Dallas Fed source registry. SBG 11/23 press release names Rene Haas vice chair effective 12/1; do not call it a new decision today. China official PMI 49.4, production subindex 50.5, https://www.stats.gov.cn/sj/zxfb/202611/t20261130_1965955.html.
- Concrete defects: CrowdStrike Falcon Cloud Security in SpaceX; Honda baseball; German CPI in Japan economy; OpenAI Health based only on TCL tablet promotional page; Gizmodo rankings in Mac memory article; headline manufacturing PMI confusion. Add date-gated subject/copy guards and source page cleaning. Do not suppress legitimate cross-company contracts or Japanese FX effects. Remaining source-fact overflow requires lossless representation and measured resource tradeoff, not claims of completeness.
- #103 merged only after PR checks passed; 12/1 issue ran previous independent editor implementation, so no real token savings established. Need next new issue runtime ledger and quality comparison.

## Vision: process-level corrective design (2026-12-02)

Observed Dec1: initial review failed 45 events; validated checkpoints 36 -> 48 -> 55 -> 56 -> 57. Reader-visible gap between first/second supplements and later supplements was about 66 and 111 min, versus 3–6 min inference per run. Publish valid first-pass results with explicit pending, preserve failed artifacts, use only successfully imported review as publishable checkpoint. Direct verified publisher continuation after feedback; watchdog remains backup, excludes only exact current verified publisher, no competing editor/Pages runs. Replace fixed 3 supplement cap with strict reader-visible progress and real per-call resource reservations, stop on nonprogress and same-day late cutoff 20:45. Overnight only within existing recovery boundary. No false complete or paid API. Empty body must not be described as a resolved source or generate invented facts. These are software fault tests, not proof of future 19:00 success.

### Lossless retained-fact inventory

New issues from 2026-12-02 retain every extracted non-chrome fact with stable IDs; legacy issue replay retains original IDs. Do not discard sources at two or twelve; exact title and full-body fact subset is the only new duplicate filter at the source selection stage. Mandatory facts retain prior baseline plus all strongly event-linked numeric/conditional facts; optional facts are visible to Editor. Exceptionally rich events get dedicated requests and full evidence windows; only selected exact IDs proceed to consolidation, all original evidence stays available to validator. Safe GitHub single-blob limit remains explicit. No inference is required to enumerate and split evidence. Measure first-pass quality and actual token usage; full editorial recall is not proven by inventory retention alone.

### Collection coverage and duplicate fetch correction

A Dec1 query with at least one resolved candidate was classified resolved even when other candidates lacked body evidence. New checks preserve exact unresolved body URLs and counts (query observations, not unique events). RSS/search snippets are explicitly marked and not treated as article bodies. For a query with a missing body, depth recovery includes its watch topic even if a different event already has a body; preserve previously fetched bodies in second-pass index instead of re-fetching them. Per-article HTTP read capacity is 2MB; reaching this external safety bound is a source limitation, not proof of full acquisition. Unresolved URLs/transport limitations are included in the coverage audit and follow-up. No new model calls for these changes. Legacy snapshots remain unchanged.

### Capacity, independent measurement and owner contention

PR #108 main configuration run 46675348031 passed. For new editions, remove artificial 20 MB total handoff packet ceiling and fragment oversized logical requests into bounded UTF-8 JSON transport blobs, verify exact reconstruction and each digest. Legacy handoffs remain unchanged. This does not remove platform transport/Git storage and model context limits; it prevents one oversize request from stopping the handoff. Model-resource receipt logged once per independent inference run, distinguishing complete measured usage from incomplete estimates; audit must not claim percentage savings from unmatched baselines. Bounded 20-minute Web owner lease prevents unnecessary parallel inference while allowing recovery after expired owner claims. Same issue/date heartbeat validated. No change to publication criteria or paid API policy.

### 2026-12-02 00時台：12月1日号の残件の追加監査

19 pending remain (17 original and 2 returned from mispublication). Do not infer a new article from the old frozen body or erase a real event to reach zero. Original exact review blob 2ae7fe5d7b2fa9448cdb2270311260cf62389095. Independent evidence: S&P/MSCI announcement on 11/30 https://press.spglobal.com/2026-11-30-S-P-DOW-JONES-INDICES-AND-MSCI-ANNOUNCE-REVISIONS-TO-THE-GLOBAL-INDUSTRY-CLASSIFICATION-STANDARD-GICS-R-STRUCTURE-IN-2028 (real omission); MOFCOM legged robots announcement 63 of 2026 on 11/30 https://www.mofcom.gov.cn/zcfb/dwmygl/art/2026/art_4eb550b2111c437ba73954be696bd8f9.html (only specified equipment, not all robots); Fed's review https://www.federalreserve.gov/supervisionreg/independent-review-of-the-2023-us-bank-failures.htm and testimony https://www.federalreserve.gov/newsevents/testimony/bowman20261201a.htm (second report is new; do not backdate the testimony). Bank of Canada framework renewal announced 11/5 https://www.bankofcanada.ca/2026/11/joint-statement-of-the-government-of-canada-and-the-bank-of-canada-on-the-renewal-of-the-monetary-policy-framework-2026/ (2% target, 1–3% band, no evidence from this release for inflation near 3% until 2027); BIS remote access rule effective 11/19 https://www.govinfo.gov/content/pkg/FR-2026-11-19/html/2026-23529.htm (12/1 FAQ is a distinct possible new disclosure, not a new rule on 12/1); USTR proposed actions 11/25 https://www.ustr.gov/about/policy-offices/press-office/press-releases/2026/november/ustr-makes-determinations-and-proposes-actions-14-section-301-investigations-relating-structural (proposal versus imposed tariff). Honda Atlas Pakistan price clarification corroborated by https://www.pakwheels.com/blog/honda-atlas-confirms-car-prices-unchanged/ dated 11/30. Source acquisition, novelty, scope, and exact date/number association are different faults.

New-issue source recovery: do not stop at first indexed snippet when later matching candidates have usable original body; snippets cannot validate downloaded unrelated pages. Distinguish partial transport from full body and retain the best partial. Do not repeat the same failed source acquisition on identical record in every search pass. Target each unresolved distinct candidate to registered official sources before seal; separate publisher/URL provenance, explicit time-deferred checks, no fixed event limit or extra AI. Preserve month abbreviations with exact day in new fact IDs. Headline-only material candidates stay pending rather than using another model call on empty evidence. Add official MOFCOM, USTR, S&P DJI and Fed/Starling sources. Previous 12/1 sealed evidence and accepted review remain unchanged by these new-issue changes. Actual source recovery in production, full corrected 12/1 issue, and on-time complete release are not yet proven.

### December 1 pending repair (second correction)

Three pending candidates have intact sealed body facts corroborated independently: Honda Atlas price clarification, SANA China–Syria economic talks, Kalshi historical prediction-market price. Explicit replacement items bind to the exact corrected review blob; original Evidence and IDs are unchanged. Remaining candidates are not excluded merely because source recovery or old mandatory fact selection failed. Publish only after the original importer accepts every item and all prior accepted decisions are unchanged.
