from flask import Flask, render_template, request, redirect, session, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
import json
from datetime import date, timedelta
import calendar
from translations import TRANSLATIONS

VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "BM9aWYi531OzMEIxdcb_AO4rXbPm-jl8jOiB9mLTaRNsmt2Dg-xMnPRCz8dV5OMG4OWE5-A0DmKCVJ-ebLkKDr8")
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")  # 秘密鍵はRenderの環境変数だけに置く
VAPID_CLAIMS = {"sub": "mailto:stuplan@example.com"}
app = Flask(__name__)
# ログイン（セッション）用の秘密キーは Render の環境変数 SECRET_KEY に置く。
# 設定されていないときは起動のたびに作る（その場合、再起動でログアウトされる）
_secret = os.environ.get("SECRET_KEY")
if not _secret:
    import secrets as _secrets
    _secret = _secrets.token_hex(32)
    print("WARNING: SECRET_KEY が設定されていません。Render の Environment に追加してください。")
app.secret_key = _secret

DATABASE_URL = os.environ.get("DATABASE_URL")

def get_db_connection():
    if DATABASE_URL:
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(DATABASE_URL)
        conn.autocommit = False
        return conn
    else:
        conn = sqlite3.connect("stuplan.db")
        conn.row_factory = sqlite3.Row
        return conn

def ph(n=1):
    if DATABASE_URL:
        return ",".join(["%s"] * n) if n > 1 else "%s"
    else:
        return ",".join(["?"] * n) if n > 1 else "?"

def fetchall_as_dict(cursor):
    if DATABASE_URL:
        cols = [desc[0] for desc in cursor.description]
        return [dict(zip(cols, row)) for row in cursor.fetchall()]
    else:
        return [dict(row) for row in cursor.fetchall()]

def fetchone_as_dict(cursor):
    if DATABASE_URL:
        cols = [desc[0] for desc in cursor.description]
        row = cursor.fetchone()
        return dict(zip(cols, row)) if row else None
    else:
        row = cursor.fetchone()
        return dict(row) if row else None

def init_db():
    if not DATABASE_URL:
        return
    try:
        import psycopg2
        conn = psycopg2.connect(DATABASE_URL)
        cursor = conn.cursor()
        cursor.execute("""CREATE TABLE IF NOT EXISTS users (id SERIAL PRIMARY KEY, username TEXT NOT NULL UNIQUE, password TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        cursor.execute("""ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS schedules (id SERIAL PRIMARY KEY, time TEXT NOT NULL, title TEXT NOT NULL, place TEXT NOT NULL, user_id INTEGER DEFAULT 1)""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS homeworks (id SERIAL PRIMARY KEY, subject TEXT NOT NULL, task TEXT NOT NULL, deadline TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, user_id INTEGER DEFAULT 1)""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS parttime_jobs (id SERIAL PRIMARY KEY, date TEXT NOT NULL, start TEXT NOT NULL, "end" TEXT NOT NULL, place TEXT NOT NULL, user_id INTEGER DEFAULT 1)""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS push_subscriptions (id SERIAL PRIMARY KEY, user_id INTEGER, subscription TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS notifications (id SERIAL PRIMARY KEY, type TEXT NOT NULL, message TEXT NOT NULL, time TEXT NOT NULL, user_id INTEGER DEFAULT 1)""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS job_places (id SERIAL PRIMARY KEY, name TEXT NOT NULL, hourly_wage INTEGER NOT NULL DEFAULT 1000, late_night_wage INTEGER NOT NULL DEFAULT 1250, user_id INTEGER DEFAULT 1)""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS job_shifts (id SERIAL PRIMARY KEY, job_place_id INTEGER NOT NULL, date TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, break_minutes INTEGER NOT NULL DEFAULT 0, memo TEXT DEFAULT '', user_id INTEGER DEFAULT 1)""")
        cursor.execute("""ALTER TABLE job_shifts ADD COLUMN IF NOT EXISTS break_minutes INTEGER NOT NULL DEFAULT 0""")
        for col in ("break_start", "break_end", "break2_start", "break2_end"):
            cursor.execute(f"ALTER TABLE job_shifts ADD COLUMN IF NOT EXISTS {col} TEXT DEFAULT ''")
        cursor.execute("""CREATE TABLE IF NOT EXISTS salary_records (id SERIAL PRIMARY KEY, job_place_id INTEGER NOT NULL, month TEXT NOT NULL, amount INTEGER NOT NULL DEFAULT 0, memo TEXT DEFAULT '', user_id INTEGER DEFAULT 1)""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS job_wage_rules (id SERIAL PRIMARY KEY, job_place_id INTEGER NOT NULL, day_type TEXT NOT NULL DEFAULT 'all', start_time TEXT DEFAULT '', end_time TEXT DEFAULT '', wage INTEGER NOT NULL, user_id INTEGER DEFAULT 1)""")
        cursor.execute("""ALTER TABLE job_shifts ADD COLUMN IF NOT EXISTS repeat_group TEXT DEFAULT ''""")
        cursor.execute("""ALTER TABLE job_wage_rules ADD COLUMN IF NOT EXISTS rule_type TEXT NOT NULL DEFAULT 'set'""")
        cursor.execute("""ALTER TABLE job_places ADD COLUMN IF NOT EXISTS closing_day INTEGER NOT NULL DEFAULT 0""")
        cursor.execute("""ALTER TABLE job_places ADD COLUMN IF NOT EXISTS pay_month_offset INTEGER NOT NULL DEFAULT 1""")
        cursor.execute("""ALTER TABLE job_places ADD COLUMN IF NOT EXISTS pay_day INTEGER NOT NULL DEFAULT 25""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS other_incomes (id SERIAL PRIMARY KEY, date TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'その他', title TEXT DEFAULT '', amount INTEGER NOT NULL DEFAULT 0, user_id INTEGER DEFAULT 1)""")
        conn.commit()
        conn.close()
        print("PostgreSQLテーブル作成完了")
    except Exception as e:
        print(f"テーブル作成エラー: {e}")

init_db()

def get_user_id():
    return session.get("user_id", 1)

def get_schedules(keyword=None):
    conn = get_db_connection()
    cursor = conn.cursor()
    uid = get_user_id()
    p = ph()
    if keyword:
        kw = f"%{keyword}%"
        cursor.execute(f"SELECT * FROM schedules WHERE user_id = {p} AND (title LIKE {p} OR place LIKE {p}) ORDER BY time", (uid, kw, kw))
    else:
        cursor.execute(f"SELECT * FROM schedules WHERE user_id = {p} ORDER BY time", (uid,))
    rows = fetchall_as_dict(cursor)
    conn.close()
    return rows

def _schedule_datetime(form):
    """予定の日付と時刻を 'YYYY-MM-DD HH:MM' にまとめる"""
    d = (form.get("date") or "").strip()
    t_ = (form.get("time") or "").strip()
    try:
        date.fromisoformat(d)
        return f"{d} {t_}".strip()
    except ValueError:
        return t_

def get_schedule_by_id(schedule_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT * FROM schedules WHERE id = {p} AND user_id = {p}", (schedule_id, get_user_id()))
    row = fetchone_as_dict(cursor)
    conn.close()
    return row

def get_homeworks():
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT * FROM homeworks WHERE user_id = {p} ORDER BY deadline", (get_user_id(),))
    rows = fetchall_as_dict(cursor)
    conn.close()
    today = date.today().isoformat()
    result = []
    for item in rows:
        item["overdue"] = (item["deadline"] < today) and not item["done"]
        result.append(item)
    return result

def get_homework_by_id(homework_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT * FROM homeworks WHERE id = {p} AND user_id = {p}", (homework_id, get_user_id()))
    row = fetchone_as_dict(cursor)
    conn.close()
    return row

# 他の画面（カレンダー・ダッシュボード等）用：シフトを parttime_jobs と同じ形で読む
PT_SOURCE = '(SELECT js.id, js.date, js.start_time AS start, js.end_time AS "end", jp.name AS place, js.user_id FROM job_shifts js JOIN job_places jp ON jp.id = js.job_place_id) pt'

def get_parttime_jobs():
    conn = get_db_connection()
    cursor = conn.cursor()
    migrate_old_parttime(conn, cursor)   # ホームを開いたときにも古いデータを移す
    p = ph()
    cursor.execute(f'SELECT * FROM {PT_SOURCE} WHERE user_id = {p} ORDER BY date', (get_user_id(),))
    rows = fetchall_as_dict(cursor)
    conn.close()
    return rows

def get_parttime_job_by_id(job_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f'SELECT * FROM parttime_jobs WHERE id = {p} AND user_id = {p}', (job_id, get_user_id()))
    row = fetchone_as_dict(cursor)
    conn.close()
    return row

def get_notifications():
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT * FROM notifications WHERE user_id = {p} ORDER BY id DESC", (get_user_id(),))
    rows = fetchall_as_dict(cursor)
    conn.close()
    return rows

WEEKDAYS_JA = ["月", "火", "水", "木", "金", "土", "日"]

def weekday_ja(date_str):
    try:
        return WEEKDAYS_JA[date.fromisoformat(date_str).weekday()]
    except Exception:
        return ""

def _to_min(t):
    """'HH:MM' -> 分。空や不正なら None"""
    try:
        h, m = map(int, str(t).split(":"))
        return h * 60 + m
    except Exception:
        return None

def shift_breaks(s):
    """シフトの休憩（開始, 終了）のリスト。入力されているものだけ"""
    result = []
    for a, b in (("break_start", "break_end"), ("break2_start", "break2_end")):
        bs, be = (s.get(a) or ""), (s.get(b) or "")
        if bs and be:
            result.append((bs, be))
    return result

def month_or_today(value):
    """'YYYY-MM' なら そのまま、そうでなければ今月"""
    v = (value or "").strip()
    if len(v) == 7 and v[4] == "-" and v[:4].isdigit() and v[5:].isdigit():
        return v
    return date.today().strftime("%Y-%m")

def shift_month(ym, delta):
    y, m = int(ym[:4]), int(ym[5:])
    m += delta
    while m < 1:
        m += 12; y -= 1
    while m > 12:
        m -= 12; y += 1
    return f"{y:04d}-{m:02d}"

def month_label(ym):
    return f"{int(ym[:4])}年{int(ym[5:])}月"

# ===== 締め日・給料日 =====
# closing_day: 0 = 末日、1〜28 = その日に締める
# pay_month_offset: 0 = 当月、1 = 翌月 / pay_day: 0 = 末日、1〜31日
def _last_day(y, m):
    return calendar.monthrange(y, m)[1]

def place_cycle(pl):
    def _int(v, d):
        try:
            return int(v)
        except (TypeError, ValueError):
            return d
    c = min(max(_int(pl.get("closing_day"), 0), 0), 28)
    off = 1 if _int(pl.get("pay_month_offset"), 1) != 0 else 0
    pd = min(max(_int(pl.get("pay_day"), 25), 0), 31)
    return c, off, pd

def close_month_of(date_str, closing_day):
    """そのシフトが何月締めの分か（'YYYY-MM'）"""
    d = date.fromisoformat(str(date_str)[:10])
    ym = d.strftime("%Y-%m")
    if closing_day == 0 or d.day <= closing_day:
        return ym
    return shift_month(ym, 1)

def _close_date(ym, closing_day):
    y, m = int(ym[:4]), int(ym[5:])
    return date(y, m, _last_day(y, m) if closing_day == 0 else closing_day)

def period_range(close_ym, closing_day):
    """締め月の対象期間 (開始日, 終了日)"""
    end = _close_date(close_ym, closing_day)
    start = _close_date(shift_month(close_ym, -1), closing_day) + timedelta(days=1)
    return start, end

def payday_of(close_ym, offset, pay_day):
    pm = shift_month(close_ym, offset)
    y, m = int(pm[:4]), int(pm[5:])
    last = _last_day(y, m)
    return date(y, m, last if pay_day == 0 else min(pay_day, last))

def cycle_text(pl):
    c, off, pd = place_cycle(pl)
    closing = "末日" if c == 0 else f"{c}日"
    payday = "末日" if pd == 0 else f"{pd}日"
    return f'{closing}締め・{"当月" if off == 0 else "翌月"}{payday}払い'

def fmt_md(d):
    return f"{d.month}/{d.day}"

def get_salary_records(cursor, month=None, place_id=None):
    p = ph()
    sql = f"SELECT * FROM salary_records WHERE user_id={p}"
    args = [get_user_id()]
    if month:
        sql += f" AND month={p}"; args.append(month)
    if place_id:
        sql += f" AND job_place_id={p}"; args.append(place_id)
    try:
        cursor.execute(sql + " ORDER BY month DESC, id", tuple(args))
        return fetchall_as_dict(cursor)
    except Exception:
        return []

# ===== 時給のルール（時間帯・曜日・祝日） =====
try:
    import jpholiday
except Exception:  # ライブラリがなくてもアプリは動くようにする
    jpholiday = None

from datetime import timedelta as _timedelta

DAY_TYPES = [
    ("all", "毎日"),
    ("weekday", "平日"),
    ("weekend", "土日"),
    ("weekend_holiday", "土日祝"),
    ("holiday", "祝日"),
]
DAY_TYPE_LABEL = dict(DAY_TYPES)
# 数字が大きいほど優先（祝日 > 土日祝 > 土日 > 平日 > 毎日）
DAY_TYPE_PRIORITY = {"all": 0, "weekday": 1, "weekend": 2, "weekend_holiday": 3, "holiday": 4}

def is_holiday(d):
    try:
        return bool(jpholiday and jpholiday.is_holiday(d))
    except Exception:
        return False

def day_matches(day_type, d):
    hol = is_holiday(d)
    wknd = d.weekday() >= 5
    if day_type == "all":
        return True
    if day_type == "weekday":
        return not wknd and not hol
    if day_type == "weekend":
        return wknd
    if day_type == "weekend_holiday":
        return wknd or hol
    if day_type == "holiday":
        return hol
    return False

def time_matches(rule, minute_of_day):
    s, e = _to_min(rule.get("start_time")), _to_min(rule.get("end_time"))
    if s is None or e is None or s == e:   # 時間が空 = 一日中
        return True
    if s < e:
        return s <= minute_of_day < e
    return minute_of_day >= s or minute_of_day < e   # 日付をまたぐ（例 22:00〜5:00）

def rate_for(rules, base_wage, d, minute_of_day):
    """その日・その時刻の時給（深夜割増の前）
    - 「○円にする」の行：当てはまる中で優先度がいちばん高い1つ（なければ基本の時給）
    - 「○円プラス」の行：当てはまる中で優先度がいちばん高い1つを、上の時給に足す"""
    best = {"set": (None, None), "plus": (None, None)}
    for r in rules or []:
        if day_matches(r.get("day_type", "all"), d) and time_matches(r, minute_of_day):
            kind = "plus" if r.get("rule_type") == "plus" else "set"
            timed = 0 if (_to_min(r.get("start_time")) is None or r.get("start_time") == r.get("end_time")) else 1
            key = (DAY_TYPE_PRIORITY.get(r.get("day_type", "all"), 0), timed, r.get("id") or 0)
            if best[kind][1] is None or key > best[kind][1]:
                best[kind] = (r, key)
    rate = int(best["set"][0]["wage"]) if best["set"][0] else int(base_wage or 0)
    if best["plus"][0]:
        rate += int(best["plus"][0]["wage"])
    return rate

def load_wage_rules(cursor, place_id=None):
    """{job_place_id: [ルール, ...]}"""
    p = ph()
    try:
        if place_id:
            cursor.execute(f"SELECT * FROM job_wage_rules WHERE user_id={p} AND job_place_id={p} ORDER BY id", (get_user_id(), place_id))
        else:
            cursor.execute(f"SELECT * FROM job_wage_rules WHERE user_id={p} ORDER BY id", (get_user_id(),))
        rows = fetchall_as_dict(cursor)
    except Exception:
        rows = []
    out = {}
    for r in rows:
        out.setdefault(r["job_place_id"], []).append(r)
    return out

def calc_pay(start_str, end_str, hourly_wage, late_night_wage, break_minutes=0, breaks=None, date_str=None, rules=None):
    """給料を計算する。
    - 時給は rules（時間帯・曜日・祝日）があればそれを使い、なければ基本の時給
    - 22:00〜翌5:00は深夜割増（25%増し。登録した深夜時給の方が高ければそちら）
    - breaks（[(開始, 終了), ...]）の時間は1分ずつ除外。古いデータは break_minutes を最後から引く
    戻り値: (給料, 拘束時間, 実働時間)"""
    try:
        start_min = _to_min(start_str)
        end_min = _to_min(end_str)
        if start_min is None or end_min is None:
            return 0, 0, 0
        if end_min <= start_min:
            end_min += 24 * 60
        off = set()
        for bs, be in (breaks or []):
            b1, b2 = _to_min(bs), _to_min(be)
            if b1 is None or b2 is None:
                continue
            if b1 < start_min:  # 日付をまたいだ後の休憩
                b1 += 24 * 60
            if b2 <= b1:
                b2 += 24 * 60
            off.update(range(max(b1, start_min), min(b2, end_min)))
        if not off and break_minutes:
            brk = max(0, int(break_minutes or 0))
            off.update(range(max(start_min, end_min - brk), end_min))
        try:
            base_day = date.fromisoformat(str(date_str)[:10]) if date_str else date.today()
        except Exception:
            base_day = date.today()
        base = int(hourly_wage or 0)
        late = int(late_night_wage or 0)
        quarter_yen = 0   # 1分ごとの時給×4 を足す（小数の誤差を防ぐ）
        work_min = 0
        for m in range(start_min, end_min):
            if m in off:
                continue
            work_min += 1
            d = base_day + _timedelta(days=m // 1440)
            mod = m % 1440
            rate = rate_for(rules, base, d, mod)
            if mod >= 22 * 60 or mod < 5 * 60:   # 深夜
                night = rate * 5               # 25%増し（×4の単位で ×5）
                if rate == base and late * 4 > night:
                    night = late * 4
                quarter_yen += night
            else:
                quarter_yen += rate * 4
        total_pay = (quarter_yen + 120) // 240   # ÷60分 ÷4、四捨五入
        total_hours = (end_min - start_min) / 60
        return total_pay, round(total_hours, 2), round(work_min / 60, 2)
    except Exception:
        return 0, 0, 0

def shift_pay(s, place, rules_map):
    """シフト1件の (給料, 拘束時間, 実働時間)"""
    return calc_pay(s["start_time"], s["end_time"], place["hourly_wage"], place["late_night_wage"],
                    s.get("break_minutes", 0), shift_breaks(s), s.get("date"), rules_map.get(place["id"], []))

def wage_rules_text(rules):
    """一覧に出す短い説明"""
    out = []
    for r in rules or []:
        t = "一日中" if not r.get("start_time") or r.get("start_time") == r.get("end_time") else f'{r["start_time"]}〜{r["end_time"]}'
        amount = f'+{int(r["wage"]):,}円' if r.get("rule_type") == "plus" else f'{int(r["wage"]):,}円'
        out.append(f'{DAY_TYPE_LABEL.get(r.get("day_type"), "毎日")} {t} {amount}')
    return out

def parse_old_date(value, default_year=2026):
    """古いPart-timeの日付を 'YYYY-MM-DD' にする（年がなければ default_year）"""
    v = str(value or "").strip().split(" ")[0].replace("/", "-").replace(".", "-")
    parts = [x for x in v.split("-") if x]
    try:
        if len(parts) == 3:
            y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        elif len(parts) == 2:
            y, m, d = default_year, int(parts[0]), int(parts[1])
        else:
            return None
        return date(y, m, d).isoformat()
    except Exception:
        return None

# ===================== 共通（ログイン確認・言語・エラー画面） =====================
PUBLIC_PATHS = ("/", "/language", "/login", "/register", "/logout", "/sw.js", "/manifest.json")

@app.before_request
def _require_login():
    # 言語は日本語と英語だけ（前にネパール語を選んだ人は日本語に）
    if session.get("lang") not in (None, "ja", "en"):
        session["lang"] = "ja"
    path = request.path
    if path in PUBLIC_PATHS or path.startswith("/static/") or path.startswith("/set_language/"):
        return None
    if "user_id" not in session:
        return redirect("/login")
    return None

@app.after_request
def _after(resp):
    try:
        if resp.mimetype == "text/html" and not resp.direct_passthrough:
            html = resp.get_data(as_text=True)
            if session.get("lang") == "en":
                from i18n_en import translate_html
                html = translate_html(html)
            if "</body>" in html and "/static/loading.js" not in html:
                html = html.replace("</body>", '<script src="/static/loading.js" defer></script>\n</body>', 1)
            resp.set_data(html)
    except Exception:
        pass
    return resp

def _error_page(code, title_ja, msg_ja):
    return render_template("error.html", code=code, title=title_ja, message=msg_ja), code

@app.errorhandler(404)
def _not_found(e):
    return _error_page(404, "ページが見つかりません", "URLが間違っているか、ページが削除された可能性があります。")

@app.errorhandler(500)
def _server_error(e):
    import traceback
    traceback.print_exc()
    return _error_page(500, "問題が起きました", "少し時間をおいて、もう一度お試しください。何度も起きる場合は管理者に知らせてください。")

@app.errorhandler(Exception)
def _any_error(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    import traceback
    traceback.print_exc()
    return _error_page(500, "問題が起きました", "少し時間をおいて、もう一度お試しください。何度も起きる場合は管理者に知らせてください。")

@app.route("/")
def index():
    if "lang" not in session:
        return redirect("/language")
    return redirect("/home")

@app.route("/language")
def language():
    return render_template("language.html")

@app.route("/set_language/<lang>")
def set_language(lang):
    if lang in ["ja", "en"]:
        session["lang"] = lang
    return redirect("/home" if "user_id" in session else "/login")

def _logout_keep_lang():
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang

@app.route("/login", methods=["GET", "POST"])
def login():
    lang = session.get("lang", "ja")
    if request.method == "POST":
        _logout_keep_lang()   # 前のログインを必ず消してから、新しくログインする
        username = request.form["username"]
        password = request.form["password"]
        conn = get_db_connection()
        cursor = conn.cursor()
        p = ph()
        cursor.execute(f"SELECT * FROM users WHERE username = {p}", (username,))
        user = fetchone_as_dict(cursor)
        conn.close()
        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect("/home")
        else:
            error = {"ja": "ユーザー名またはパスワードが違います", "en": "Incorrect username or password"}.get(lang)
            return render_template("login.html", error=error, lang=lang)
    return render_template("login.html", lang=lang)

@app.route("/register", methods=["GET", "POST"])
def register():
    lang = session.get("lang", "ja")
    if request.method == "POST":
        _logout_keep_lang()   # 新しいアカウントを作るときは、前のログインを消す
        username = request.form["username"]
        password = request.form["password"]
        hashed = generate_password_hash(password)
        conn = get_db_connection()
        cursor = conn.cursor()
        p = ph()
        try:
            cursor.execute(f"INSERT INTO users (username, password) VALUES ({p}, {p})", (username, hashed))
            conn.commit()
            conn.close()
            return redirect("/login")
        except Exception:
            conn.close()
            error = {"ja": "そのユーザー名はすでに使われています", "en": "Username already taken"}.get(lang)
            return render_template("register.html", error=error, lang=lang)
    return render_template("register.html", lang=lang)

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

@app.route("/home")
def home():
    lang = session.get("lang", "ja")
    t = TRANSLATIONS.get(lang, TRANSLATIONS["ja"])
    today = date.today()
    today_s = today.isoformat()
    schedule_count = len(get_schedules())
    homeworks = get_homeworks()
    homework_count = sum(1 for h in homeworks if not h["done"])
    homework_due = sum(1 for h in homeworks if not h["done"] and str(h.get("deadline") or "")[:10] <= today_s)
    notification_count = len(get_notifications())
    tomorrow_s = (today + timedelta(days=1)).isoformat()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    ws, we = week_start.isoformat(), week_end.isoformat()
    schedules_all = get_schedules()
    today_schedules = sorted([x for x in schedules_all if str(x.get("time") or "")[:10] == today_s], key=lambda x: str(x.get("time")))
    tomorrow_schedules = sorted([x for x in schedules_all if str(x.get("time") or "")[:10] == tomorrow_s], key=lambda x: str(x.get("time")))
    tomorrow_homework = [h for h in homeworks if not h["done"] and str(h.get("deadline") or "")[:10] == tomorrow_s]
    week_homework = sum(1 for h in homeworks if not h["done"] and ws <= str(h.get("deadline") or "")[:10] <= we)
    week_schedules = sum(1 for x in schedules_all if ws <= str(x.get("time") or "")[:10] <= we)
    shifts_all = get_parttime_jobs()   # 古いデータの移行もここで行われる
    tomorrow_shifts = sorted([r for r in shifts_all if str(r.get("date"))[:10] == tomorrow_s], key=lambda r: r.get("start") or "")
    week_shifts = [r for r in shifts_all if ws <= str(r.get("date"))[:10] <= we]
    week_hours = 0
    for r in week_shifts:
        a, b = _to_min(r.get("start")), _to_min(r.get("end"))
        if a is not None and b is not None:
            week_hours += ((b - a) % 1440) / 60
    month_shift_count = sum(1 for r in shifts_all if str(r.get("date"))[:7] == today_s[:7])
    today_shifts = sorted([r for r in shifts_all if str(r.get("date"))[:10] == today_s], key=lambda r: r.get("start") or "")
    next_pay = None
    month_income = 0
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        places, calc, got = salary_data(cursor)
        up = upcoming_paydays(places, calc, today)
        next_pay = up[0] if up else None
        items, _ = money_items(cursor, today.year)
        month_income = sum(i["amount"] for i in items if i["date"][:7] == today_s[:7])
        conn.close()
    except Exception:
        pass
    return render_template("home.html", lang=lang, t=t, today=today, weekday=weekday_ja(today_s),
                           schedule_count=schedule_count, homework_count=homework_count, homework_due=homework_due,
                           month_shift_count=month_shift_count, today_shifts=today_shifts,
                           notification_count=notification_count, next_pay=next_pay, month_income=month_income,
                           today_schedules=today_schedules, tomorrow_schedules=tomorrow_schedules,
                           tomorrow_shifts=tomorrow_shifts, tomorrow_homework=tomorrow_homework,
                           tomorrow=today + timedelta(days=1), tomorrow_weekday=weekday_ja(tomorrow_s),
                           week_shift_count=len(week_shifts), week_hours=round(week_hours, 1),
                           week_homework=week_homework, week_schedules=week_schedules,
                           week_range=f"{week_start.month}/{week_start.day}〜{week_end.month}/{week_end.day}")

@app.route("/schedule")
def schedule():
    lang = session.get("lang", "ja")
    t = TRANSLATIONS.get(lang, TRANSLATIONS["ja"])
    keyword = request.args.get("q") or request.args.get("keyword") or ""
    schedules = get_schedules(keyword if keyword else None)
    return render_template("schedule.html", schedules=schedules, lang=lang, t=t, keyword=keyword, today=date.today().isoformat())

@app.route("/schedule/add", methods=["GET", "POST"])
def add_schedule():
    lang = session.get("lang", "ja")
    t = TRANSLATIONS.get(lang, TRANSLATIONS["ja"])
    if request.method == "POST":
        time = _schedule_datetime(request.form)
        title = request.form["title"]
        place = request.form.get("place", "")
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(f"INSERT INTO schedules (time, title, place, user_id) VALUES ({ph(4)})", (time, title, place, get_user_id()))
        conn.commit()
        conn.close()
        return redirect("/schedule")
    return render_template("add_schedule.html", lang=lang, t=t)

@app.route("/schedule/edit/<int:schedule_id>", methods=["GET", "POST"])
def edit_schedule(schedule_id):
    lang = session.get("lang", "ja")
    t = TRANSLATIONS.get(lang, TRANSLATIONS["ja"])
    schedule = get_schedule_by_id(schedule_id)
    if not schedule:
        return redirect("/schedule")
    if request.method == "POST":
        time = _schedule_datetime(request.form)
        title = request.form["title"]
        place = request.form.get("place", "")
        conn = get_db_connection()
        cursor = conn.cursor()
        p = ph()
        cursor.execute(f"UPDATE schedules SET time={p}, title={p}, place={p} WHERE id={p} AND user_id={p}", (time, title, place, schedule_id, get_user_id()))
        conn.commit()
        conn.close()
        return redirect("/schedule")
    return render_template("edit_schedule.html", schedule=schedule, item=schedule, lang=lang, t=t)

@app.route("/schedule/delete/<int:schedule_id>")
def delete_schedule(schedule_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"DELETE FROM schedules WHERE id={p} AND user_id={p}", (schedule_id, get_user_id()))
    conn.commit()
    conn.close()
    return redirect("/schedule")

@app.route("/homework")
def homework():
    lang = session.get("lang", "ja")
    t = TRANSLATIONS.get(lang, TRANSLATIONS["ja"])
    homeworks = get_homeworks()
    return render_template("homework.html", homeworks=homeworks, lang=lang, t=t)

@app.route("/homework/add", methods=["GET", "POST"])
def add_homework():
    lang = session.get("lang", "ja")
    t = TRANSLATIONS.get(lang, TRANSLATIONS["ja"])
    if request.method == "POST":
        subject = request.form["subject"]
        task = request.form["task"]
        deadline = request.form["deadline"]
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(f"INSERT INTO homeworks (subject, task, deadline, user_id) VALUES ({ph(4)})", (subject, task, deadline, get_user_id()))
        conn.commit()
        conn.close()
        return redirect("/homework")
    return render_template("add_homework.html", lang=lang, t=t)

@app.route("/homework/edit/<int:homework_id>", methods=["GET", "POST"])
def edit_homework(homework_id):
    lang = session.get("lang", "ja")
    t = TRANSLATIONS.get(lang, TRANSLATIONS["ja"])
    homework = get_homework_by_id(homework_id)
    if not homework:
        return redirect("/homework")
    if request.method == "POST":
        subject = request.form["subject"]
        task = request.form["task"]
        deadline = request.form["deadline"]
        conn = get_db_connection()
        cursor = conn.cursor()
        p = ph()
        cursor.execute(f"UPDATE homeworks SET subject={p}, task={p}, deadline={p} WHERE id={p} AND user_id={p}", (subject, task, deadline, homework_id, get_user_id()))
        conn.commit()
        conn.close()
        return redirect("/homework")
    return render_template("edit_homework.html", homework=homework, item=homework, lang=lang, t=t)

@app.route("/homework/toggle/<int:homework_id>")
def toggle_homework(homework_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT done FROM homeworks WHERE id={p} AND user_id={p}", (homework_id, get_user_id()))
    row = fetchone_as_dict(cursor)
    if row:
        new_done = 0 if row["done"] else 1
        cursor.execute(f"UPDATE homeworks SET done={p} WHERE id={p} AND user_id={p}", (new_done, homework_id, get_user_id()))
        conn.commit()
    conn.close()
    return redirect("/homework")

@app.route("/homework/delete/<int:homework_id>")
def delete_homework(homework_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"DELETE FROM homeworks WHERE id={p} AND user_id={p}", (homework_id, get_user_id()))
    conn.commit()
    conn.close()
    return redirect("/homework")

# ===================== アルバイト（シフト・バイト先・給料） =====================

def get_places(cursor):
    p = ph()
    cursor.execute(f"SELECT * FROM job_places WHERE user_id={p} ORDER BY id", (get_user_id(),))
    return fetchall_as_dict(cursor)

def migrate_old_parttime(conn, cursor):
    """古いPart-timeのデータ（parttime_jobs）を、シフト（job_shifts）に1回だけ移す"""
    p = ph()
    try:
        cursor.execute(f'SELECT * FROM parttime_jobs WHERE user_id={p} ORDER BY id', (get_user_id(),))
        old_rows = fetchall_as_dict(cursor)
    except Exception:
        return 0
    if not old_rows:
        return 0
    places = {pl["name"].strip(): pl["id"] for pl in get_places(cursor)}
    moved = 0
    for r in old_rows:
        d = parse_old_date(r.get("date"))
        name = (r.get("place") or "").strip() or "バイト先"
        if d and _to_min(r.get("start")) is not None and _to_min(r.get("end")) is not None:
            if name not in places:
                cursor.execute(f"INSERT INTO job_places (name, hourly_wage, late_night_wage, user_id) VALUES ({ph(4)})", (name, 1000, 1250, get_user_id()))
                cursor.execute(f"SELECT id FROM job_places WHERE user_id={p} AND name={p} ORDER BY id DESC", (get_user_id(), name))
                places[name] = fetchone_as_dict(cursor)["id"]
            cursor.execute(
                f"INSERT INTO job_shifts (job_place_id, date, start_time, end_time, break_minutes, break_start, break_end, break2_start, break2_end, memo, user_id, repeat_group) VALUES ({ph(12)})",
                (places[name], d, r["start"], r["end"], 0, "", "", "", "", "", get_user_id(), ""))
            moved += 1
        cursor.execute(f"DELETE FROM parttime_jobs WHERE id={p} AND user_id={p}", (r["id"], get_user_id()))
    conn.commit()
    return moved

def read_shift_form(form):
    """フォームからシフトの値を読む。おかしければ (None, エラー文)"""
    d = (form.get("date") or "").strip()
    st = (form.get("start_time") or "").strip()
    et = (form.get("end_time") or "").strip()
    try:
        date.fromisoformat(d)
    except Exception:
        return None, "日付を入れてください"
    if _to_min(st) is None or _to_min(et) is None:
        return None, "出勤と退勤の時間を入れてください"
    b = {k: (form.get(k) or "").strip() for k in ("break_start", "break_end", "break2_start", "break2_end")}
    for x, y in (("break_start", "break_end"), ("break2_start", "break2_end")):
        if _to_min(b[x]) is None or _to_min(b[y]) is None:
            b[x] = b[y] = ""
    _, total_h, work_h = calc_pay(st, et, 0, 0, 0, shift_breaks(b))
    return {"date": d, "start_time": st, "end_time": et, "memo": (form.get("memo") or "").strip(),
            "break_minutes": int(round((total_h - work_h) * 60)), **b}, None

def safe_back(value, default):
    v = value or ""
    return v if v.startswith("/") and not v.startswith("//") else default

# ---------- シフト（Part-time） ----------
@app.route("/parttime")
def parttime():
    month = month_or_today(request.args.get("month"))
    conn = get_db_connection()
    cursor = conn.cursor()
    migrate_old_parttime(conn, cursor)
    places = get_places(cursor)
    place_map = {pl["id"]: pl for pl in places}
    p = ph()
    cursor.execute(f"SELECT date FROM job_shifts WHERE user_id={p}", (get_user_id(),))
    counts = {}
    for r in fetchall_as_dict(cursor):
        ym = str(r["date"])[:7]
        counts[ym] = counts.get(ym, 0) + 1
    cursor.execute(f"SELECT * FROM job_shifts WHERE user_id={p} AND date LIKE {p} ORDER BY date, start_time", (get_user_id(), f"{month}%"))
    shifts = fetchall_as_dict(cursor)
    conn.close()
    today = date.today().isoformat()
    rows = []
    for s in shifts:
        pl = place_map.get(s["job_place_id"])
        if not pl:
            continue
        status = "past" if s["date"] < today else ("today" if s["date"] == today else "future")
        s.update({"weekday": weekday_ja(s["date"]), "place_name": pl["name"], "status": status})
        rows.append(s)
    # 月のタブ（選んだ月の前後4か月）
    this_month = today[:7]
    tabs = [{"month": m, "label": f"{int(m[5:])}月", "year": m[:4], "count": counts.get(m, 0),
             "current": m == month, "this": m == this_month} for m in (shift_month(month, k) for k in range(-4, 5))]
    return render_template("parttime.html", shifts=rows, places=places, month=month, month_name=month_label(month),
                           tabs=tabs, today=today, this_month=this_month)

def _shift_form_page(shift=None, error=None, form=None):
    conn = get_db_connection()
    cursor = conn.cursor()
    places = get_places(cursor)
    conn.close()
    if not places:
        return redirect("/jobs/add?first=1")
    pre_place = request.args.get("place", type=int)
    return render_template("shift_form.html", shift=shift, places=places, error=error, form=form or {},
                           pre_place=pre_place, today=date.today().isoformat(),
                           repeat_until=(date.today() + _timedelta(days=90)).isoformat())

@app.route("/parttime/add", methods=["GET", "POST"])
def add_parttime():
    if request.method == "GET":
        return _shift_form_page()
    data, err = read_shift_form(request.form)
    place_id = request.form.get("job_place_id", type=int)
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT id FROM job_places WHERE id={p} AND user_id={p}", (place_id, get_user_id()))
    if not fetchone_as_dict(cursor):
        err = err or "バイト先を選んでください"
    if err:
        conn.close()
        return _shift_form_page(error=err, form=request.form)
    # くり返し（毎週）
    dates = [data["date"]]
    group = ""
    if request.form.get("repeat") == "weekly":
        try:
            until = date.fromisoformat(request.form.get("repeat_until") or "")
        except Exception:
            until = date.fromisoformat(data["date"]) + _timedelta(days=90)
        first = date.fromisoformat(data["date"])
        until = min(until, first + _timedelta(days=366))   # 最大1年
        d = first + _timedelta(days=7)
        while d <= until:
            dates.append(d.isoformat())
            d += _timedelta(days=7)
        if len(dates) > 1:
            import uuid
            group = uuid.uuid4().hex[:12]
    for d in dates:
        cursor.execute(
            f"INSERT INTO job_shifts (job_place_id, date, start_time, end_time, break_minutes, break_start, break_end, break2_start, break2_end, memo, user_id, repeat_group) VALUES ({ph(12)})",
            (place_id, d, data["start_time"], data["end_time"], data["break_minutes"], data["break_start"], data["break_end"],
             data["break2_start"], data["break2_end"], data["memo"], get_user_id(), group))
    conn.commit()
    conn.close()
    return redirect(f"/parttime?month={data['date'][:7]}")

def _get_shift(cursor, shift_id):
    p = ph()
    cursor.execute(f"SELECT * FROM job_shifts WHERE id={p} AND user_id={p}", (shift_id, get_user_id()))
    return fetchone_as_dict(cursor)

@app.route("/parttime/edit/<int:shift_id>", methods=["GET", "POST"])
def edit_parttime(shift_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    shift = _get_shift(cursor, shift_id)
    if not shift:
        conn.close()
        return redirect("/parttime")
    if request.method == "GET":
        conn.close()
        return _shift_form_page(shift=shift)
    data, err = read_shift_form(request.form)
    place_id = request.form.get("job_place_id", type=int)
    p = ph()
    cursor.execute(f"SELECT id FROM job_places WHERE id={p} AND user_id={p}", (place_id, get_user_id()))
    if not fetchone_as_dict(cursor):
        err = err or "バイト先を選んでください"
    if err:
        conn.close()
        return _shift_form_page(shift=shift, error=err, form=request.form)
    cursor.execute(
        f"UPDATE job_shifts SET job_place_id={p}, date={p}, start_time={p}, end_time={p}, break_minutes={p}, break_start={p}, break_end={p}, break2_start={p}, break2_end={p}, memo={p} WHERE id={p} AND user_id={p}",
        (place_id, data["date"], data["start_time"], data["end_time"], data["break_minutes"], data["break_start"], data["break_end"],
         data["break2_start"], data["break2_end"], data["memo"], shift_id, get_user_id()))
    conn.commit()
    conn.close()
    return redirect(f"/parttime?month={data['date'][:7]}")

@app.route("/parttime/delete/<int:shift_id>")
def delete_parttime(shift_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    shift = _get_shift(cursor, shift_id)
    month = shift["date"][:7] if shift else ""
    p = ph()
    cursor.execute(f"DELETE FROM job_shifts WHERE id={p} AND user_id={p}", (shift_id, get_user_id()))
    conn.commit()
    conn.close()
    return redirect(safe_back(request.args.get("back"), f"/parttime?month={month}"))

@app.route("/parttime/delete_repeat/<int:shift_id>")
def delete_parttime_repeat(shift_id):
    """このシフトと、同じくり返しの「この日以降」をまとめて削除"""
    conn = get_db_connection()
    cursor = conn.cursor()
    shift = _get_shift(cursor, shift_id)
    if shift:
        p = ph()
        if shift.get("repeat_group"):
            cursor.execute(f"DELETE FROM job_shifts WHERE user_id={p} AND repeat_group={p} AND date >= {p}", (get_user_id(), shift["repeat_group"], shift["date"]))
        else:
            cursor.execute(f"DELETE FROM job_shifts WHERE id={p} AND user_id={p}", (shift_id, get_user_id()))
        conn.commit()
    conn.close()
    return redirect(f"/parttime?month={shift['date'][:7]}" if shift else "/parttime")

@app.route("/api/calc", methods=["POST"])
def api_calc():
    """シフト入力中の「この日の給料」表示用"""
    f = request.get_json(silent=True) or {}
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT * FROM job_places WHERE id={p} AND user_id={p}", (f.get("job_place_id"), get_user_id()))
    place = fetchone_as_dict(cursor)
    rules = load_wage_rules(cursor, place["id"]) if place else {}
    conn.close()
    if not place:
        return jsonify({"ok": False})
    s = {k: (f.get(k) or "") for k in ("date", "start_time", "end_time", "break_start", "break_end", "break2_start", "break2_end")}
    pay, total_h, work_h = shift_pay(s, place, rules)
    return jsonify({"ok": True, "pay": pay, "work_hours": work_h, "total_hours": total_h, "break_minutes": int(round((total_h - work_h) * 60))})

# ---------- バイト先 ----------
@app.route("/jobs")
def jobs():
    conn = get_db_connection()
    cursor = conn.cursor()
    places = get_places(cursor)
    rules = load_wage_rules(cursor)
    conn.close()
    for pl in places:
        pl["rules_text"] = wage_rules_text(rules.get(pl["id"], []))
        pl["cycle_text"] = cycle_text(pl)
    return render_template("jobs.html", places=places)

def _save_place_rules(cursor, place_id, form):
    p = ph()
    cursor.execute(f"DELETE FROM job_wage_rules WHERE job_place_id={p} AND user_id={p}", (place_id, get_user_id()))
    if form.get("wage_mode") != "varies":
        return
    days = form.getlist("rule_day")
    starts = form.getlist("rule_start")
    ends = form.getlist("rule_end")
    wages = form.getlist("rule_wage")
    types = form.getlist("rule_type")
    for i in range(min(len(days), len(starts), len(ends), len(wages))):
        try:
            w = int(str(wages[i]).replace(",", "").strip())
        except ValueError:
            continue
        if w <= 0:
            continue
        day = days[i] if days[i] in DAY_TYPE_LABEL else "all"
        s, e = starts[i].strip(), ends[i].strip()
        if _to_min(s) is None or _to_min(e) is None:
            s = e = ""     # 一日中
        kind = "plus" if i < len(types) and types[i] == "plus" else "set"
        cursor.execute(f"INSERT INTO job_wage_rules (job_place_id, day_type, start_time, end_time, wage, user_id, rule_type) VALUES ({ph(7)})",
                       (place_id, day, s, e, w, get_user_id(), kind))

def _place_form_values(form):
    name = (form.get("name") or "").strip()
    try:
        wage = int(str(form.get("hourly_wage", "")).replace(",", "").strip())
    except ValueError:
        wage = 0
    return name, wage

def _place_cycle_values(form):
    """締め日・給料日（フォームの値をそろえる）"""
    c, off, pd = place_cycle({"closing_day": form.get("closing_day"), "pay_month_offset": form.get("pay_month_offset"), "pay_day": form.get("pay_day")})
    return c, off, pd

def _save_place_cycle(cursor, place_id, form):
    c, off, pd = _place_cycle_values(form)
    p = ph()
    cursor.execute(f"UPDATE job_places SET closing_day={p}, pay_month_offset={p}, pay_day={p} WHERE id={p} AND user_id={p}",
                   (c, off, pd, place_id, get_user_id()))

@app.route("/jobs/add", methods=["GET", "POST"])
def add_job_place():
    if request.method == "POST":
        name, wage = _place_form_values(request.form)
        if not name or wage <= 0:
            return render_template("add_job_place.html", place=None, rules=[], day_types=DAY_TYPES, error="名前と時給を入れてください")
        conn = get_db_connection()
        cursor = conn.cursor()
        p = ph()
        cursor.execute(f"INSERT INTO job_places (name, hourly_wage, late_night_wage, user_id) VALUES ({ph(4)})", (name, wage, -(-wage * 5 // 4), get_user_id()))
        cursor.execute(f"SELECT id FROM job_places WHERE user_id={p} AND name={p} ORDER BY id DESC", (get_user_id(), name))
        place_id = fetchone_as_dict(cursor)["id"]
        _save_place_rules(cursor, place_id, request.form)
        _save_place_cycle(cursor, place_id, request.form)
        conn.commit()
        conn.close()
        return redirect("/parttime/add" if request.args.get("first") else "/jobs")
    return render_template("add_job_place.html", place=None, rules=[], day_types=DAY_TYPES, error=None)

@app.route("/jobs/edit/<int:place_id>", methods=["GET", "POST"])
def edit_job_place(place_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT * FROM job_places WHERE id={p} AND user_id={p}", (place_id, get_user_id()))
    place = fetchone_as_dict(cursor)
    if not place:
        conn.close()
        return redirect("/jobs")
    if request.method == "POST":
        name, wage = _place_form_values(request.form)
        if not name or wage <= 0:
            rules = load_wage_rules(cursor, place_id).get(place_id, [])
            conn.close()
            return render_template("edit_job_place.html", place=place, rules=rules, day_types=DAY_TYPES, error="名前と時給を入れてください")
        cursor.execute(f"UPDATE job_places SET name={p}, hourly_wage={p}, late_night_wage={p} WHERE id={p} AND user_id={p}",
                       (name, wage, -(-wage * 5 // 4), place_id, get_user_id()))
        _save_place_rules(cursor, place_id, request.form)
        _save_place_cycle(cursor, place_id, request.form)
        conn.commit()
        conn.close()
        return redirect("/jobs")
    rules = load_wage_rules(cursor, place_id).get(place_id, [])
    conn.close()
    return render_template("edit_job_place.html", place=place, rules=rules, day_types=DAY_TYPES, error=None)

@app.route("/jobs/delete/<int:place_id>")
def delete_job_place(place_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    for table in ("job_shifts", "salary_records", "job_wage_rules"):
        cursor.execute(f"DELETE FROM {table} WHERE job_place_id={p} AND user_id={p}", (place_id, get_user_id()))
    cursor.execute(f"DELETE FROM job_places WHERE id={p} AND user_id={p}", (place_id, get_user_id()))
    conn.commit()
    conn.close()
    return redirect("/jobs")

# ---------- 会社ごとのシフト（月） ----------
@app.route("/jobs/<int:place_id>/shifts")
def job_shifts(place_id):
    month = month_or_today(request.args.get("month"))
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT * FROM job_places WHERE id={p} AND user_id={p}", (place_id, get_user_id()))
    place = fetchone_as_dict(cursor)
    if not place:
        conn.close()
        return redirect("/jobs")
    cursor.execute(f"SELECT * FROM job_shifts WHERE job_place_id={p} AND user_id={p} AND date LIKE {p} ORDER BY date, start_time", (place_id, get_user_id(), f"{month}%"))
    shifts = fetchall_as_dict(cursor)
    rules = load_wage_rules(cursor, place_id)
    records = get_salary_records(cursor, month, place_id)
    conn.close()
    total_pay = 0
    total_work_hours = 0
    for s in shifts:
        pay, _, work = shift_pay(s, place, rules)
        s.update({"pay": pay, "work_hours": work, "weekday": weekday_ja(s["date"]), "breaks": shift_breaks(s)})
        total_pay += pay
        total_work_hours += work
    return render_template("job_shifts.html", place=place, shifts=shifts, month=month, month_name=month_label(month),
                           prev_month=shift_month(month, -1), next_month=shift_month(month, 1),
                           total_pay=total_pay, total_work_hours=round(total_work_hours, 2),
                           received=records[0] if records else None,
                           rules_text=wage_rules_text(rules.get(place_id, [])), cycle=cycle_text(place),
                           today=date.today().isoformat())

@app.route("/jobs/<int:place_id>/shifts/add")
def add_job_shift(place_id):
    return redirect(f"/parttime/add?place={place_id}")

@app.route("/jobs/<int:place_id>/shifts/delete/<int:shift_id>")
def delete_job_shift(place_id, shift_id):
    return redirect(f"/parttime/delete/{shift_id}?back=/jobs/{place_id}/shifts")

# ---------- 給料 ----------
def salary_data(cursor):
    """全部のシフトを、会社ごとの締め日で「何月締め」に分けて集計する"""
    places = get_places(cursor)
    place_map = {pl["id"]: pl for pl in places}
    rules = load_wage_rules(cursor)
    p = ph()
    cursor.execute(f"SELECT * FROM job_shifts WHERE user_id={p}", (get_user_id(),))
    all_shifts = fetchall_as_dict(cursor)
    records = get_salary_records(cursor)
    today = date.today().isoformat()
    calc = {}   # (締め月, place_id) -> {"pay", "done", "hours", "days"}
    for s in all_shifts:
        pl = place_map.get(s["job_place_id"])
        if not pl or not s.get("date"):
            continue
        try:
            cm = close_month_of(s["date"], place_cycle(pl)[0])
        except Exception:
            continue
        pay, _, hours = shift_pay(s, pl, rules)
        c = calc.setdefault((cm, pl["id"]), {"pay": 0, "done": 0, "hours": 0, "days": 0})
        c["pay"] += pay
        c["hours"] += hours
        c["days"] += 1
        if s["date"] <= today:
            c["done"] += pay
    got = {(r["month"], r["job_place_id"]): r for r in records}   # もらった給料（month = 締め月）
    return places, calc, got

def upcoming_paydays(places, calc, today):
    """会社ごとの次の給料日と予定金額（金額があるものだけ、日付順）"""
    out = []
    for pl in places:
        c_day, off, pd = place_cycle(pl)
        base = close_month_of(today.isoformat(), c_day)
        for k in range(-2, 3):
            cm = shift_month(base, k)
            pday = payday_of(cm, off, pd)
            if pday >= today:
                amount = calc.get((cm, pl["id"]), {}).get("pay", 0)
                if amount:
                    out.append({"place": pl, "payday": pday, "amount": amount, "pay_month": pday.strftime("%Y-%m")})
                break
    out.sort(key=lambda x: x["payday"])
    return out

@app.route("/salary")
def salary():
    """給料日ごとの給料（month = 給料をもらう月）"""
    month = month_or_today(request.args.get("month"))
    conn = get_db_connection()
    cursor = conn.cursor()
    migrate_old_parttime(conn, cursor)
    places, calc, got = salary_data(cursor)
    conn.close()
    today = date.today()
    empty = {"pay": 0, "done": 0, "hours": 0, "days": 0}

    rows = []
    for pl in places:
        c_day, off, pd = place_cycle(pl)
        cm = shift_month(month, -off)
        start, end = period_range(cm, c_day)
        c = calc.get((cm, pl["id"]), empty)
        r = got.get((cm, pl["id"]))
        if c["days"] == 0 and r is None:
            continue
        rows.append({"place": pl, "close_month": cm, "period": f"{fmt_md(start)}〜{fmt_md(end)}",
                     "payday": payday_of(cm, off, pd), "calc": c["pay"], "done": c["done"],
                     "hours": round(c["hours"], 2), "days": c["days"],
                     "received": r["amount"] if r else None, "record": r})
    rows.sort(key=lambda x: x["payday"])
    total_calc = sum(x["calc"] for x in rows)
    total_received = sum(x["received"] or 0 for x in rows)
    has_received = any(x["received"] is not None for x in rows)

    upcoming = upcoming_paydays(places, calc, today)

    # 月ごとの記録（給料をもらう月で集計）
    hist = {}
    for (cm, pid), c in calc.items():
        pl = next((x for x in places if x["id"] == pid), None)
        if not pl:
            continue
        pm = shift_month(cm, place_cycle(pl)[1])
        h = hist.setdefault(pm, {"calc": 0, "received": 0, "has_received": False})
        h["calc"] += c["pay"]
    for (cm, pid), r in got.items():
        pl = next((x for x in places if x["id"] == pid), None)
        if not pl:
            continue
        pm = shift_month(cm, place_cycle(pl)[1])
        h = hist.setdefault(pm, {"calc": 0, "received": 0, "has_received": False})
        h["received"] += r["amount"]
        h["has_received"] = True
    history = [{"month": m, "name": month_label(m), **hist[m]} for m in sorted(hist, reverse=True)]

    return render_template("salary.html", month=month, month_name=month_label(month),
                           prev_month=shift_month(month, -1), next_month=shift_month(month, 1),
                           rows=rows, total_calc=total_calc, total_received=total_received, has_received=has_received,
                           upcoming=upcoming, places=places, history=history, today=today)

# ---------- お金（収入） ----------
INCOME_CATEGORIES = ["仕送り", "奨学金", "その他"]

def money_items(cursor, year):
    """その年の収入（もらった給料＋その他の収入）と、まだ入力していない給料の予定"""
    places, calc, got = salary_data(cursor)
    place_map = {pl["id"]: pl for pl in places}
    items = []
    for (cm, pid), r in got.items():
        pl = place_map.get(pid)
        if not pl:
            continue
        c_day, off, pd = place_cycle(pl)
        pday = payday_of(cm, off, pd)
        if pday.year != year:
            continue
        items.append({"date": pday.isoformat(), "category": "バイト代", "title": f'{pl["name"]}（{int(cm[5:])}月締め分）',
                      "amount": int(r["amount"]), "auto": True, "id": None})
    p = ph()
    cursor.execute(f"SELECT * FROM other_incomes WHERE user_id={p} AND date LIKE {p} ORDER BY date, id", (get_user_id(), f"{year}-%"))
    for r in fetchall_as_dict(cursor):
        items.append({"date": r["date"], "category": r["category"], "title": r.get("title") or "",
                      "amount": int(r["amount"]), "auto": False, "id": r["id"]})
    pending = []
    for (cm, pid), c in calc.items():
        pl = place_map.get(pid)
        if not pl or (cm, pid) in got or not c["pay"]:
            continue
        c_day, off, pd = place_cycle(pl)
        pday = payday_of(cm, off, pd)
        if pday.year == year:
            pending.append({"date": pday.isoformat(), "place": pl["name"], "amount": c["pay"], "pay_month": pday.strftime("%Y-%m")})
    items.sort(key=lambda x: x["date"])
    pending.sort(key=lambda x: x["date"])
    return items, pending

@app.route("/money")
def money():
    month = month_or_today(request.args.get("month"))
    year = int(month[:4])
    conn = get_db_connection()
    cursor = conn.cursor()
    items, pending = money_items(cursor, year)
    conn.close()
    month_items = [i for i in items if i["date"][:7] == month]
    month_pending = [x for x in pending if x["date"][:7] == month]
    by_month = []
    for m in range(1, 13):
        ym = f"{year}-{m:02d}"
        amt = sum(i["amount"] for i in items if i["date"][:7] == ym)
        if amt:
            by_month.append({"month": ym, "name": f"{m}月", "amount": amt})
    return render_template("money.html", month=month, month_name=month_label(month), year=year,
                           prev_month=shift_month(month, -1), next_month=shift_month(month, 1),
                           items=month_items, pending=month_pending,
                           month_total=sum(i["amount"] for i in month_items),
                           year_total=sum(i["amount"] for i in items), by_month=by_month,
                           categories=INCOME_CATEGORIES, today=date.today().isoformat())

@app.route("/money/add", methods=["POST"])
def add_money():
    d = (request.form.get("date") or "").strip()
    try:
        date.fromisoformat(d)
        amount = int(str(request.form.get("amount", "")).replace(",", "").strip())
    except ValueError:
        return redirect("/money")
    cat = request.form.get("category")
    if cat not in INCOME_CATEGORIES:
        cat = "その他"
    title = (request.form.get("title") or "").strip()
    if amount > 0:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(f"INSERT INTO other_incomes (date, category, title, amount, user_id) VALUES ({ph(5)})", (d, cat, title, amount, get_user_id()))
        conn.commit()
        conn.close()
    return redirect(f"/money?month={d[:7]}")

@app.route("/money/delete/<int:income_id>")
def delete_money(income_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT date FROM other_incomes WHERE id={p} AND user_id={p}", (income_id, get_user_id()))
    row = fetchone_as_dict(cursor)
    cursor.execute(f"DELETE FROM other_incomes WHERE id={p} AND user_id={p}", (income_id, get_user_id()))
    conn.commit()
    conn.close()
    return redirect(f"/money?month={row['date'][:7]}" if row else "/money")

@app.route("/salary/record", methods=["POST"])
def save_salary_record():
    """もらった給料を保存（同じ月・同じバイト先は上書き）"""
    back = request.form.get("back") or "/salary"
    if not back.startswith("/") or back.startswith("//"):
        back = "/salary"
    try:
        place_id = int(request.form["job_place_id"])
        amount = int(str(request.form.get("amount", "0")).replace(",", "").strip() or 0)
    except (KeyError, ValueError):
        return redirect(back)
    month = month_or_today(request.form.get("month"))
    memo = request.form.get("memo", "").strip()
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"SELECT id FROM job_places WHERE id={p} AND user_id={p}", (place_id, get_user_id()))
    if fetchone_as_dict(cursor):
        cursor.execute(f"DELETE FROM salary_records WHERE job_place_id={p} AND month={p} AND user_id={p}", (place_id, month, get_user_id()))
        cursor.execute(f"INSERT INTO salary_records (job_place_id, month, amount, memo, user_id) VALUES ({ph(5)})", (place_id, month, amount, memo, get_user_id()))
        conn.commit()
    conn.close()
    return redirect(back)

@app.route("/salary/record/delete/<int:record_id>")
def delete_salary_record(record_id):
    back = request.args.get("back") or "/salary"
    if not back.startswith("/") or back.startswith("//"):
        back = "/salary"
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"DELETE FROM salary_records WHERE id={p} AND user_id={p}", (record_id, get_user_id()))
    conn.commit()
    conn.close()
    return redirect(back)

@app.route("/notification")
def notification():
    lang = session.get("lang", "ja")
    t = TRANSLATIONS[lang]
    return render_template("notification.html", notifications=get_notifications(), t=t)

@app.route("/notification/add", methods=["GET", "POST"])
def add_notification():
    lang = session.get("lang", "ja")
    t = TRANSLATIONS[lang]
    if request.method == "POST":
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(f"INSERT INTO notifications (type, message, time, user_id) VALUES ({ph(4)})", (request.form["type"], request.form["message"], request.form["time"], get_user_id()))
        conn.commit()
        conn.close()
        return redirect("/notification")
    return render_template("add_notification.html", t=t)

@app.route("/notification/delete/<int:notification_id>")
def delete_notification(notification_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"DELETE FROM notifications WHERE id = {p} AND user_id = {p}", (notification_id, get_user_id()))
    conn.commit()
    conn.close()
    return redirect("/notification")

# --- Calendar ---
@app.route("/calendar")
def calendar_view():
    today = date.today()
    year = int(request.args.get("year", today.year))
    month = int(request.args.get("month", today.month))
    if month == 1:
        prev_year, prev_month = year - 1, 12
    else:
        prev_year, prev_month = year, month - 1
    if month == 12:
        next_year, next_month = year + 1, 1
    else:
        next_year, next_month = year, month + 1
    cal = calendar.monthcalendar(year, month)
    uid = get_user_id()
    p = ph()
    conn = get_db_connection()
    cursor = conn.cursor()
    month_str = f"{year}-{month:02d}"
    cursor.execute(f"SELECT deadline, task, subject FROM homeworks WHERE deadline LIKE {ph()} AND user_id = {p}", (f"{month_str}%", uid))
    homework_rows = fetchall_as_dict(cursor)
    cursor.execute(f"SELECT * FROM {PT_SOURCE} WHERE user_id = {p}", (uid,))
    parttime_rows = fetchall_as_dict(cursor)
    conn.close()
    events = {}
    for row in homework_rows:
        parts = row["deadline"].split("-")
        if len(parts) == 3 and parts[2].isdigit():
            d = int(parts[2])
            if d not in events:
                events[d] = []
            events[d].append({"type": "homework", "text": f"📝{row['subject']}"})
    for row in parttime_rows:
        d_iso = parse_old_date(row.get("date"))
        if d_iso and d_iso[:7] == month_str:
            p_day = int(d_iso[8:10])
            events.setdefault(p_day, []).append({"type": "parttime", "text": f"💼{row['place']}"})
    lang = session.get("lang", "ja")
    t = TRANSLATIONS[lang]
    return render_template("calendar.html", year=year, month=month, cal=cal, events=events, today=today, prev_year=prev_year, prev_month=prev_month, next_year=next_year, next_month=next_month, t=t)

# --- Dashboard ---
@app.route("/dashboard")
def dashboard():
    today = date.today()
    today_str = today.isoformat()
    today_display = f"{today.year}年{today.month}月{today.day}日"
    uid = get_user_id()
    p = ph()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE done = 0 AND user_id = {p}", (uid,))
    homework_undone = cursor.fetchone()[0]
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE done = 0 AND deadline < {p} AND user_id = {p}", (today_str, uid))
    homework_overdue = cursor.fetchone()[0]
    cursor.execute(f"SELECT * FROM schedules WHERE user_id = {p} AND time LIKE {ph()} ORDER BY time", (uid, f"{today_str}%"))
    schedules = fetchall_as_dict(cursor)
    from datetime import timedelta
    week_later = (today + timedelta(days=7)).isoformat()
    cursor.execute(f"SELECT * FROM homeworks WHERE done = 0 AND deadline >= {p} AND deadline <= {p} AND user_id = {p} ORDER BY deadline LIMIT 5", (today_str, week_later, uid))
    upcoming_homeworks = fetchall_as_dict(cursor)
    cursor.execute(f"SELECT * FROM notifications WHERE user_id = {p} ORDER BY id DESC LIMIT 3", (uid,))
    recent_notifications = fetchall_as_dict(cursor)
    parttime_count = 0
    total_hours = 0
    cursor.execute(f'SELECT start, "end" FROM {PT_SOURCE} WHERE user_id = {p}', (uid,))
    for row in cursor.fetchall():
        try:
            start_h, start_m = map(int, row[0].split(":"))
            end_h, end_m = map(int, row[1].split(":"))
            hours = (end_h * 60 + end_m - start_h * 60 - start_m) / 60
            total_hours += hours
            parttime_count += 1
        except:
            pass
    conn.close()
    lang = session.get("lang", "ja")
    t = TRANSLATIONS[lang]
    return render_template("dashboard.html", today_display=today_display, homework_undone=homework_undone, homework_overdue=homework_overdue, schedules=schedules, upcoming_homeworks=upcoming_homeworks, recent_notifications=recent_notifications, parttime_count=parttime_count, total_hours=round(total_hours, 1), t=t)


@app.route("/push/vapid-key")
def vapid_key():
    return jsonify({"publicKey": VAPID_PUBLIC_KEY})

@app.route("/push/subscribe", methods=["POST"])
def push_subscribe():
    if "user_id" not in session:
        return jsonify({"error": "not logged in"}), 401
    sub = request.get_json()
    uid = get_user_id()
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    cursor.execute(f"INSERT INTO push_subscriptions (user_id, subscription) VALUES ({p}, {p})", (uid, json.dumps(sub)))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

# --- Graph ---
@app.route("/graph")
def graph():
    today = date.today().isoformat()
    uid = get_user_id()
    p = ph()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE done = 1 AND user_id = {p}", (uid,))
    homework_done = cursor.fetchone()[0]
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE done = 0 AND deadline >= {p} AND user_id = {p}", (today, uid))
    homework_undone = cursor.fetchone()[0]
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE done = 0 AND deadline < {p} AND user_id = {p}", (today, uid))
    homework_overdue = cursor.fetchone()[0]
    cursor.execute(f'SELECT date, start, "end", place FROM {PT_SOURCE} WHERE user_id = {p} ORDER BY date', (uid,))
    parttime_rows = cursor.fetchall()
    conn.close()
    parttime_labels = []
    parttime_hours = []
    total_hours = 0
    for row in parttime_rows:
        try:
            start_h, start_m = map(int, row[1].split(":"))
            end_h, end_m = map(int, row[2].split(":"))
            hours = round((end_h * 60 + end_m - start_h * 60 - start_m) / 60, 1)
            parttime_labels.append(f"{row[0]} {row[3]}")
            parttime_hours.append(hours)
            total_hours += hours
        except:
            pass
    lang = session.get("lang", "ja")
    t = TRANSLATIONS[lang]
    return render_template("graph.html", homework_done=homework_done, homework_undone=homework_undone, homework_overdue=homework_overdue, parttime_labels=parttime_labels, parttime_hours=parttime_hours, total_hours=round(total_hours, 1), t=t)

# --- AI提案 ---
@app.route("/ai")
def ai():
    from datetime import timedelta
    today = date.today()
    today_str = today.isoformat()
    uid = get_user_id()
    p = ph()
    suggestions = []
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE done = 0 AND deadline < {p} AND user_id = {p}", (today_str, uid))
    overdue_count = cursor.fetchone()[0]
    if overdue_count > 0:
        suggestions.append({"level": "danger", "icon": "⚠️", "message": f"期限切れの宿題が{overdue_count}件あります。早急に対応しましょう。"})
    three_days_later = (today + timedelta(days=3)).isoformat()
    cursor.execute(f"SELECT subject, task, deadline FROM homeworks WHERE done = 0 AND deadline >= {p} AND deadline <= {p} AND user_id = {p}", (today_str, three_days_later, uid))
    for hw in fetchall_as_dict(cursor):
        deadline_date = date.fromisoformat(hw["deadline"])
        days_left = (deadline_date - today).days
        if days_left == 0:
            msg = f"「{hw['subject']} / {hw['task']}」の締め切りは今日です！"
        elif days_left == 1:
            msg = f"「{hw['subject']} / {hw['task']}」の締め切りは明日です！"
        else:
            msg = f"「{hw['subject']} / {hw['task']}」の締め切りまであと{days_left}日です。"
        suggestions.append({"level": "warning", "icon": "📝", "message": msg})
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE done = 0 AND user_id = {p}", (uid,))
    undone_count = cursor.fetchone()[0]
    if undone_count >= 3:
        suggestions.append({"level": "warning", "icon": "📚", "message": f"未完了の宿題が{undone_count}件あります。優先順位をつけて取り組みましょう。"})
    total_hours = 0
    cursor.execute(f'SELECT start, "end" FROM {PT_SOURCE} WHERE user_id = {p}', (uid,))
    for row in cursor.fetchall():
        try:
            start_h, start_m = map(int, row[0].split(":"))
            end_h, end_m = map(int, row[1].split(":"))
            total_hours += (end_h * 60 + end_m - start_h * 60 - start_m) / 60
        except:
            pass
    if total_hours >= 20:
        suggestions.append({"level": "warning", "icon": "💼", "message": f"アルバイトの合計時間が{round(total_hours, 1)}時間あります。勉強時間もしっかり確保しましょう。"})
    elif total_hours > 0:
        suggestions.append({"level": "info", "icon": "💼", "message": f"今週のアルバイトは{round(total_hours, 1)}時間です。バランスよく勉強も進めましょう。"})
    conn.close()
    if not suggestions:
        suggestions.append({"level": "success", "icon": "✅", "message": "今のところ問題はありません。この調子で頑張りましょう！"})
    lang = session.get("lang", "ja")
    t = TRANSLATIONS[lang]
    return render_template("ai.html", suggestions=suggestions, t=t)

# --- 履歴書 ---
@app.route("/resume", methods=["GET", "POST"])
def resume():
    if request.method == "POST":
        data = {k: request.form.get(k, "") for k in ["name", "name_kana", "birthday", "gender", "address", "phone", "email", "education", "work", "motivation", "skills", "pr"]}
        session["resume_data"] = data
        return render_template("resume_preview.html", data=data)
    data = session.get("resume_data", {})
    return render_template("resume_form.html", data=data)

@app.route("/resume/blank")
def resume_blank():
    return render_template("resume_preview.html", data={})


# --- プロフィール ---
@app.route("/profile")
def profile():
    if "user_id" not in session:
        return redirect("/login")
    uid = get_user_id()
    p = ph()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(f"SELECT * FROM users WHERE id = {p}", (uid,))
    user = fetchone_as_dict(cursor)
    cursor.execute(f"SELECT COUNT(*) FROM schedules WHERE user_id = {p}", (uid,))
    schedule_count = cursor.fetchone()[0]
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE user_id = {p}", (uid,))
    homework_count = cursor.fetchone()[0]
    cursor.execute(f"SELECT COUNT(*) FROM {PT_SOURCE} WHERE user_id = {p}", (uid,))
    parttime_count = cursor.fetchone()[0]
    conn.close()
    lang = session.get("lang", "ja")
    return render_template("profile.html", user=user, schedule_count=schedule_count, homework_count=homework_count, parttime_count=parttime_count, lang=lang, pw_error=None, pw_success=None)

@app.route("/profile/change_password", methods=["POST"])
def change_password():
    if "user_id" not in session:
        return redirect("/login")
    uid = get_user_id()
    lang = session.get("lang", "ja")
    current_password = request.form["current_password"]
    new_password = request.form["new_password"]
    new_password_confirm = request.form["new_password_confirm"]
    p = ph()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(f"SELECT * FROM users WHERE id = {p}", (uid,))
    user = fetchone_as_dict(cursor)
    cursor.execute(f"SELECT COUNT(*) FROM schedules WHERE user_id = {p}", (uid,))
    schedule_count = cursor.fetchone()[0]
    cursor.execute(f"SELECT COUNT(*) FROM homeworks WHERE user_id = {p}", (uid,))
    homework_count = cursor.fetchone()[0]
    cursor.execute(f"SELECT COUNT(*) FROM {PT_SOURCE} WHERE user_id = {p}", (uid,))
    parttime_count = cursor.fetchone()[0]
    if not check_password_hash(user["password"], current_password):
        conn.close()
        pw_error = {"ja": "現在のパスワードが違います", "en": "Current password is incorrect"}.get(lang)
        return render_template("profile.html", user=user, schedule_count=schedule_count, homework_count=homework_count, parttime_count=parttime_count, lang=lang, pw_error=pw_error, pw_success=None)
    if len(new_password) < 6:
        conn.close()
        pw_error = {"ja": "新しいパスワードは6文字以上にしてください", "en": "New password must be at least 6 characters"}.get(lang)
        return render_template("profile.html", user=user, schedule_count=schedule_count, homework_count=homework_count, parttime_count=parttime_count, lang=lang, pw_error=pw_error, pw_success=None)
    if new_password != new_password_confirm:
        conn.close()
        pw_error = {"ja": "新しいパスワードが一致しません", "en": "New passwords do not match"}.get(lang)
        return render_template("profile.html", user=user, schedule_count=schedule_count, homework_count=homework_count, parttime_count=parttime_count, lang=lang, pw_error=pw_error, pw_success=None)
    cursor.execute(f"UPDATE users SET password = {p} WHERE id = {p}", (generate_password_hash(new_password), uid))
    conn.commit()
    conn.close()
    pw_success = {"ja": "パスワードを変更しました", "en": "Password changed successfully"}.get(lang)
    user["password"] = generate_password_hash(new_password)
    return render_template("profile.html", user=user, schedule_count=schedule_count, homework_count=homework_count, parttime_count=parttime_count, lang=lang, pw_error=None, pw_success=pw_success)

# ---------- データのバックアップ（自分のデータをダウンロード） ----------
BACKUP_TABLES = ["schedules", "homeworks", "notifications", "job_places", "job_wage_rules", "job_shifts", "salary_records", "other_incomes"]

@app.route("/backup/download")
def backup_download():
    from flask import Response
    conn = get_db_connection()
    cursor = conn.cursor()
    p = ph()
    data = {"app": "StuPlan", "exported_at": date.today().isoformat(), "username": session.get("username")}
    for table in BACKUP_TABLES:
        try:
            cursor.execute(f"SELECT * FROM {table} WHERE user_id={p} ORDER BY id", (get_user_id(),))
            data[table] = fetchall_as_dict(cursor)
        except Exception:
            conn.rollback() if hasattr(conn, "rollback") else None
            data[table] = []
    conn.close()
    body = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    name = f"stuplan_backup_{date.today().isoformat()}.json"
    return Response(body, mimetype="application/json", headers={"Content-Disposition": f"attachment; filename={name}"})

@app.route("/set_language_stay/<lang>")
def set_language_stay(lang):
    if lang in ["ja", "en"]:
        session["lang"] = lang
    return redirect("/profile")
