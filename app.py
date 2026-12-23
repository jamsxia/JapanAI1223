"""会議室予約システム（サンプルアプリ）

社内従業員向け。メールアドレスのみでログインし、
許可リスト（permitted_users テーブル）に登録されたアドレスのみアクセス可。

機能:
- 会議室A〜E（定員 4 / 4 / 8 / 12 / 20 人）
- 利用時間 10:00〜19:00、予約単位 15 分（1日 36 スロット）
- 定員チェック／二重予約防止／自分の既存予約との重複防止
- 自分の予約の取消・「マイ予約」一覧表示
"""

import os
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, flash, g, redirect, render_template,
                   render_template_string, request, session, url_for)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'meeting.db')

OPEN_HOUR = 10          # 開室時刻
CLOSE_HOUR = 19         # 閉室時刻
SLOT_MINUTES = 15       # 予約単位（分）
TOTAL_SLOTS = (CLOSE_HOUR - OPEN_HOUR) * 60 // SLOT_MINUTES  # 36 スロット

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE,
    capacity INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS permitted_users (
    email      TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS reservations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id     INTEGER NOT NULL REFERENCES rooms(id),
    user_email  TEXT NOT NULL,
    res_date    TEXT NOT NULL,           -- YYYY-MM-DD
    start_slot  INTEGER NOT NULL,        -- 0 = 10:00、15分ごとに +1
    end_slot    INTEGER NOT NULL,        -- 終端（含まない）
    people      INTEGER NOT NULL,
    created_at  TEXT NOT NULL,
    CHECK (start_slot >= 0 AND end_slot <= {total} AND start_slot < end_slot)
);

CREATE INDEX IF NOT EXISTS idx_res_room_date
    ON reservations (room_id, res_date);
""".format(total=TOTAL_SLOTS)

# 会議室マスター（定員）
ROOM_SEED = [
    ('会議室A', 4),
    ('会議室B', 4),
    ('会議室C', 8),
    ('会議室D', 12),
    ('会議室E', 20),
]

# 社内ユーザー許可リスト（サンプル。200人規模でもテーブル1枚で対応可能）
PERMITTED_SEED = [
    ('tanaka.ichiro@sample-corp.co.jp', '田中 一郎', '営業部1課'),
    ('suzuki.hanako@sample-corp.co.jp', '鈴木 花子', '営業部2課'),
    ('sato.yuki@sample-corp.co.jp', '佐藤 雪', '開発部'),
    ('takahashi.aoi@sample-corp.co.jp', '高橋 青い', '総務部'),
    ('yamada.taro@sample-corp.co.jp', '山田 太郎', '開発部2課'),
    ('ito.emi@sample-corp.co.jp', '伊藤 恵美', '人事部'),
    ('kobayashi.shin@sample-corp.co.jp', '小林 信', '経理部'),
    ('watanabe.rin@sample-corp.co.jp', '渡辺 凛', 'マーケティング部'),
]


app = Flask(__name__)
app.secret_key = 'meeting-room-sample-secret-key-change-me'


# ---------------------------------------------------------------- DB helpers

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def slot_label(i):
    """スロット番号 -> 時刻文字列（例: 0 -> '10:00', 5 -> '11:15'）"""
    total = OPEN_HOUR * 60 + i * SLOT_MINUTES
    return '{:d}:{:02d}'.format(total // 60, total % 60)


def init_db():
    """テーブル作成とサンプルデータ投入（初回のみ）"""
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    cur = conn.cursor()
    if cur.execute('SELECT COUNT(*) FROM rooms').fetchone()[0] == 0:
        cur.executemany('INSERT INTO rooms (name, capacity) VALUES (?, ?)',
                        ROOM_SEED)
    if cur.execute('SELECT COUNT(*) FROM permitted_users').fetchone()[0] == 0:
        cur.executemany(
            'INSERT INTO permitted_users (email, name, department) VALUES (?, ?, ?)',
            PERMITTED_SEED)
    if cur.execute('SELECT COUNT(*) FROM reservations').fetchone()[0] == 0:
        # 他ユーザーの予約サンプル（「使用中＝黒」表示のデモ用）
        today = date.today().isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        now = datetime.now().isoformat(timespec='seconds')
        demo = [
            (1, 'suzuki.hanako@sample-corp.co.jp', today, 0, 2, 3, now),    # A 10:00-10:30
            (1, 'tanaka.ichiro@sample-corp.co.jp', today, 8, 12, 4, now),   # A 12:00-13:00
            (3, 'yamada.taro@sample-corp.co.jp', today, 20, 24, 8, now),    # C 15:00-16:00
            (5, 'kobayashi.shin@sample-corp.co.jp', tomorrow, 4, 8, 20, now),  # E 11:00-12:00
        ]
        cur.executemany(
            'INSERT INTO reservations (room_id, user_email, res_date,'
            ' start_slot, end_slot, people, created_at)'
            ' VALUES (?, ?, ?, ?, ?, ?, ?)', demo)
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- auth

def get_user():
    email = session.get('email')
    if not email:
        return None
    return get_db().execute(
        'SELECT * FROM permitted_users WHERE email = ?', (email,)).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get('email') is None:
            flash('ログインしてください。', 'error')
            return redirect(url_for('login_page'))
        if get_user() is None:  # セッション中に許可リストから削除された場合の安全策
            session.clear()
            flash('アクセス権限がありません。管理者にご確認ください。', 'error')
            return redirect(url_for('login_page'))
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------- routes

@app.route('/', methods=['GET', 'POST'])
def login_page():
    if session.get('email'):
        return redirect(url_for('main_page'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        if not email:
            flash('メールアドレスを入力してください。', 'error')
            return render_template('login.html', demo_accounts=PERMITTED_SEED)
        user = get_db().execute(
            'SELECT * FROM permitted_users WHERE email = ?', (email,)).fetchone()
        if user is None:
            # 社内許可リストにないアドレス -> ポップアップで弾く
            flash('このメールアドレスは社内ユーザーとして登録されていません。'
                  'アクセスは社内ユーザーのみ制限されています。', 'error')
            return render_template('login.html', demo_accounts=PERMITTED_SEED)
        session['email'] = user['email']
        session['name'] = user['name']
        session['department'] = user['department']
        return redirect(url_for('main_page'))
    return render_template('login.html', demo_accounts=PERMITTED_SEED)


@app.route('/logout')
def logout():
    session.clear()
    flash('ログアウトしました。', 'success')
    return redirect(url_for('login_page'))


@app.route('/main')
@login_required
def main_page():
    db = get_db()
    rooms = db.execute('SELECT * FROM rooms ORDER BY id').fetchall()
    my_reservations = db.execute(
        'SELECT r.*, m.name AS room_name, m.capacity AS room_capacity'
        ' FROM reservations r JOIN rooms m ON m.id = r.room_id'
        ' WHERE r.user_email = ? ORDER BY r.res_date, r.start_slot',
        (session['email'],)).fetchall()
    return render_template('main.html', rooms=rooms,
                           my_reservations=my_reservations,
                           slot_label=slot_label)


def build_slot_statuses(room_id, res_date, email):
    """指定日・会議室の36スロット分の状態を返す
    available（空き=緑）/ others（他人の予約=黒）/ own（自分の予約=青）/ past（経過=グレー）
    """
    rows = get_db().execute(
        'SELECT start_slot, end_slot, user_email FROM reservations'
        ' WHERE room_id = ? AND res_date = ?', (room_id, res_date)).fetchall()
    statuses = ['available'] * TOTAL_SLOTS
    for r in rows:
        st = 'own' if r['user_email'] == email else 'others'
        for i in range(r['start_slot'], r['end_slot']):
            statuses[i] = st
    # 本日の既に経過したスロットは「経過」扱い
    if res_date == date.today().isoformat():
        now_min = datetime.now().hour * 60 + datetime.now().minute
        for i in range(TOTAL_SLOTS):
            if OPEN_HOUR * 60 + i * SLOT_MINUTES <= now_min:
                statuses[i] = 'past'
    return statuses


@app.route('/reserve/<int:room_id>')
@login_required
def reserve_page(room_id):
    db = get_db()
    room = db.execute('SELECT * FROM rooms WHERE id = ?', (room_id,)).fetchone()
    if room is None:
        flash('指定の会議室が存在しません。', 'error')
        return redirect(url_for('main_page'))

    res_date = request.args.get('date', date.today().isoformat())
    try:
        date.fromisoformat(res_date)
    except ValueError:
        res_date = date.today().isoformat()
    people = request.args.get('people', '1')

    statuses = build_slot_statuses(room_id, res_date, session['email'])
    status_text = {'available': '空き', 'others': '使用中',
                   'own': 'あなたの予約', 'past': '経過'}
    return render_template('reserve.html', room=room, res_date=res_date,
                           people=people, statuses=statuses,
                           status_text=status_text, slot_label=slot_label,
                           total_slots=TOTAL_SLOTS,
                           today=date.today().isoformat())


@app.route('/reserve/<int:room_id>', methods=['POST'])
@login_required
def reserve_submit(room_id):
    db = get_db()
    room = db.execute('SELECT * FROM rooms WHERE id = ?', (room_id,)).fetchone()
    if room is None:
        flash('指定の会議室が存在しません。', 'error')
        return redirect(url_for('main_page'))

    email = session['email']
    res_date = request.form.get('date', '')
    people_raw = request.form.get('people', '')
    start_raw = request.form.get('start_slot', '')
    end_raw = request.form.get('end_slot', '')

    def fail(msg):
        flash(msg, 'error')
        return redirect(url_for('reserve_page', room_id=room_id,
                                date=res_date or date.today().isoformat(),
                                people=people_raw or '1'))

    # ① 日付チェック（過去日不可）
    try:
        res_d = date.fromisoformat(res_date)
    except ValueError:
        return fail('有効な日付を指定してください。')
    if res_d < date.today():
        return fail('過去の日付の予約はできません。')

    # ② 人数チェック（定員制約）
    try:
        people = int(people_raw)
    except ValueError:
        return fail('人数を正しく入力してください。')
    if people < 1:
        return fail('人数は1人以上で入力してください。')
    if people > room['capacity']:
        return fail('{}の定員（{}人）を超えています（{}人指定）。'
                    'より大きな会議室をご利用ください。'
                    .format(room['name'], room['capacity'], people))

    # ③ 時間帯チェック（10:00〜19:00・スロット単位）
    try:
        start_slot = int(start_raw)
        end_slot = int(end_raw)
    except ValueError:
        return fail('カレンダーから予約時間帯を選択してください。')
    if not (0 <= start_slot < end_slot <= TOTAL_SLOTS):
        return fail('予約時間が不正です。10:00〜19:00の範囲で選択してください。')

    # ④ 本日分は既に経過した時間帯を弾く
    if res_d == date.today():
        now_min = datetime.now().hour * 60 + datetime.now().minute
        if OPEN_HOUR * 60 + start_slot * SLOT_MINUTES <= now_min:
            return fail('その時間帯は既に経過しています。今後の時間を選択してください。')

    # ⑤ 重複予約チェック（他人の予約・自分の予約の両方を弾く）
    conflict = db.execute(
        'SELECT user_email FROM reservations'
        ' WHERE room_id = ? AND res_date = ? AND start_slot < ? AND end_slot > ?',
        (room_id, res_date, end_slot, start_slot)).fetchone()
    if conflict:
        if conflict['user_email'] == email:
            return fail('あなたの既存予約と時間が重複しています。'
                        '重複する予約は作成できません。')
        return fail('この時間帯は既に他のユーザーが予約しています。'
                    '別の時間帯を選択してください。')

    # ⑥ 予約確定
    db.execute(
        'INSERT INTO reservations (room_id, user_email, res_date,'
        ' start_slot, end_slot, people, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
        (room_id, email, res_date, start_slot, end_slot, people,
         datetime.now().isoformat(timespec='seconds')))
    db.commit()
    flash('{}を予約しました（{} {}〜{}・{}人）。'
          .format(room['name'], res_d.isoformat(), slot_label(start_slot),
                  slot_label(end_slot), people), 'success')
    return redirect(url_for('reserve_page', room_id=room_id, date=res_date))


@app.route('/cancel/<int:res_id>', methods=['POST'])
@login_required
def cancel_reservation(res_id):
    db = get_db()
    row = db.execute('SELECT * FROM reservations WHERE id = ?', (res_id,)).fetchone()
    if row is None or row['user_email'] != session['email']:
        flash('自分の予約のみ取り消すことができます。', 'error')
    else:
        db.execute('DELETE FROM reservations WHERE id = ?', (res_id,))
        db.commit()
        flash('予約を取り消しました。', 'success')
    return redirect(url_for('main_page'))


# ---------------------------------------------------------------- エラーページ（日本語）

ERROR_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<title>{{ code }}｜会議室予約システム</title>
<style>
  body { font-family: "Hiragino Kaku Gothic ProN", "Yu Gothic", Meiryo, sans-serif;
         text-align: center; padding-top: 100px; background: #f0f2f5; color: #333; }
  h1 { color: #1a2a6c; }
  a { color: #1a2a6c; }
</style>
</head>
<body>
  <h1>{{ code }}　{{ title }}</h1>
  <p>{{ message }}</p>
  <p><a href="{{ url_for('main_page') }}">メインページへ戻る</a></p>
</body>
</html>"""


@app.errorhandler(404)
def page_not_found(e):
    return render_template_string(
        ERROR_PAGE, code=404, title='ページが見つかりません',
        message='お探しのページは存在しないか、移動された可能性があります。'), 404


@app.errorhandler(405)
def method_not_allowed(e):
    return render_template_string(
        ERROR_PAGE, code=405, title='メソッドが許可されていません',
        message='このリクエストは使用できません。'), 405


@app.errorhandler(500)
def internal_server_error(e):
    return render_template_string(
        ERROR_PAGE, code=500, title='サーバーエラー',
        message='サーバー側でエラーが発生しました。時間をおいて再度お試しください。'), 500


init_db()

if __name__ == '__main__':
    # 注意: macOSのAirPlay Receiverがポート5000を使用するため5001番を使用
    app.run(debug=True, port=5001)