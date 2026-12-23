# JapanAI1223 — 会議室予約システム（Meeting Room Reservation App）

社内従業員向け会議室予約アプリケーション（サンプル）。Flask + SQLite 構成、日本語UI。

## 起動方法

```bash
cd JapanAI1223
python3 app.py
# → http://127.0.0.1:5001 で起動（macOSのAirPlayが5000番を使うため5001番）
```

初回起動時に `meeting.db`（SQLite）が自動作成され、会議室・許可ユーザー・デモ予約が投入されます。
リセットする場合は `meeting.db` を削除して再起動してください。

## デモ用ログインアカウント（許可リスト登録済み）

ログインはメールアドレスのみ（サンプル仕様）。**許可リスト（permitted_usersテーブル）に登録されていないアドレスはポップアップで拒否**されます。

| メールアドレス | 氏名 | 所属 |
|---|---|---|
| tanaka.ichiro@sample-corp.co.jp | 田中 一郎 | 営業部1課 |
| suzuki.hanako@sample-corp.co.jp | 鈴木 花子 | 営業部2課 |
| sato.yuki@sample-corp.co.jp | 佐藤 雪 | 開発部 |
| takahashi.aoi@sample-corp.co.jp | 高橋 青い | 総務部 |
| yamada.taro@sample-corp.co.jp | 山田 太郎 | 開発部2課 |
| ito.emi@sample-corp.co.jp | 伊藤 恵美 | 人事部 |
| kobayashi.shin@sample-corp.co.jp | 小林 信 | 経理部 |
| watanabe.rin@sample-corp.co.jp | 渡辺 凛 | マーケティング部 |

## 機能

1. **ログイン**（`/`）: メールアドレスのみ。許可リスト照合、失敗時はポップアップ。
2. **メインページ**（`/main`）: 会議室A〜Eと定員（4/4/8/12/20人）一覧＋「予約する」ボタン、マイ予約一覧。
3. **予約ページ**（`/reserve/<id>`）:
   - 利用人数入力 → **定員チェック**（超過はポップアップで拒否）
   - 10:00〜19:00・15分単位（36スロット）のカラースケジュール
     - 🟩 緑＝空き / ⬛ 黒＝他の人の予約 / 🟦 青＝あなたの予約 / ⬜ グレー＝経過時間帯
   - クリックで連続時間帯を選択（黄色＝選択中）
   - **二重予約防止**: 他人の予約と重複 → 拒否
   - **自分の予約との重複防止**: 既存予約と時間が重なる予約 → 拒否
4. **その他**: 予約の取り消し（本人のみ・確認ダイアログ付き）、過去日付/経過時間の予約拒否、ログアウト、未ログイン時のリダイレクト、セッション中での権限失効チェック。

## DBスキーマ

- `rooms` — 会議室（id, name, capacity）
- `permitted_users` — 社内許可リスト（email, name, department）※200人規模でも1テーブルで十分
- `reservations` — 予約（room_id, user_email, res_date, start_slot, end_slot, people, created_at）
  - スロットは整数（0=10:00, 15分ごと+1, 36=19:00）。CHECK制約で範囲をDBレベルでも担保。

## テスト

E2Eテスト（16項目）で全業務ルールを検証済み：定員超過・他人の予約重複・自分の予約重複・部分重複・過去日・営業時間外・取消・権限チェックなど。
