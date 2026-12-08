"""英語表示用：画面のHTMLにある日本語を英語に置きかえる（lang == "en" のとき）

新しく作った画面（シフト・給料・お金・バイト先など）は日本語で書いてあるので、
表示する直前に、この辞書で「文字のかたまり」単位で英語にする。
文の一部だけを置きかえることはしないので、予定名や会社名などの入力内容は変わらない。
"""
import os
import re

# 画面の文字（そのまま一致したときだけ置きかえる）
WORDS = {'なし': 'None', '完了を切り替え': 'Mark done / not done', 'StuPlan - お金': 'StuPlan - Income', 'StuPlan - シフト': 'StuPlan - Shifts', 'StuPlan - シフトを直す': 'StuPlan - Edit shift', 'StuPlan - シフトを追加': 'StuPlan - Add shift', 'StuPlan - バイト先': 'StuPlan - Workplaces', 'StuPlan - バイト先を編集': 'StuPlan - Edit workplace', 'StuPlan - バイト先を追加': 'StuPlan - Add workplace', 'StuPlan - プロフィール': 'StuPlan - Profile', 'StuPlan - ページが見つかりません': 'StuPlan - Page not found', 'StuPlan - 問題が起きました': 'StuPlan - Something went wrong', 'StuPlan - 給料': 'StuPlan - Salary', 'StuPlan - 言語選択': 'StuPlan - Language', 'ページが見つかりません': 'Page not found', '問題が起きました': 'Something went wrong', 'URLが間違っているか、ページが削除された可能性があります。': 'The address may be wrong, or the page may have been removed.', '少し時間をおいて、もう一度お試しください。何度も起きる場合は管理者に知らせてください。': 'Please wait a moment and try again. If it keeps happening, please tell the administrator.', 'ホームに戻る': 'Back to Home', '前の画面に戻る': 'Go back', '← ホーム': '← Home', '← シフト': '← Shifts', '← バイト先': '← Workplaces', '← 給料': '← Salary', '← 戻る': '← Back', '← 前の月': '← Prev', '次の月 →': 'Next →', '月を選ぶ': 'Choose a month', 'メニュー': 'Menu', '修正する': 'Edit', '削除する': 'Delete', '保存する': 'Save', '保存': 'Save', '更新': 'Update', '追加する': 'Add', '今日': 'Today', '済': 'Done', '毎週': 'Weekly', 'シフト': 'Shifts', 'シフト一覧': 'Shift list', 'シフトを直す': 'Edit shift', 'シフトを追加': 'Add shift', '＋ シフトを追加': '＋ Add shift', 'バイト先': 'Workplace', 'バイト先と時給': 'Workplaces & wages', 'バイト先を編集': 'Edit workplace', 'バイト先を追加': 'Add workplace', '＋ バイト先を追加': '＋ Add workplace', '＋ 新しいバイト先を登録': '＋ Add a new workplace', 'この会社のシフト': 'Shifts at this workplace', '給料': 'Salary', '給料を見る →': 'See salary →', 'お金': 'Income', 'お金（収入）': 'Income', '日付': 'Date', '出勤': 'Start', '退勤': 'End', '休憩': 'Break', '休憩 開始': 'Break start', '休憩 終了': 'Break end', '休憩2 開始': 'Break 2 start', '休憩2 終了': 'Break 2 end', '（あとで入れてもOK）': '(you can add it later)', '＋ 休憩をもう1回': '＋ Add another break', 'メモ': 'Memo', '（任意）': '(optional)', '例：早番': 'e.g. early shift', '毎週くり返す': 'Repeat weekly', 'いつまで': 'Until', '同じ曜日・同じ時間のシフトを、毎週まとめて入れます（あとで1日ずつ直せます）。': 'Adds the same shift every week on the same day and time. You can still edit each day later.', 'この日の給料': 'Pay for this day', 'この日のシフトを削除': 'Delete this shift', 'この日以降のくり返しを削除': 'Delete this and later repeats', 'この日のシフトを削除しますか？': 'Delete this shift?', 'この日以降のくり返しシフトを全部削除しますか？': 'Delete this and all later repeating shifts?', '名前': 'Name', '例：ローソン': 'e.g. Lawson', '基本の時給（円）': 'Base hourly wage (yen)', '例：1100': 'e.g. 1100', '例：1200': 'e.g. 1200', '深夜（22時〜翌5時）は自動で25%増しで計算します。': 'Late night (22:00–5:00) is paid 25% extra automatically.', '締め日と給料日': 'Closing day and payday', '締め日': 'Closing day', '給料日の月': 'Payday month', '給料日': 'Payday', '末日': 'Last day', '締め': 'closing', '当月': 'same month', '翌月': 'next month', '払い': 'payday', '例：「15日締め・当月25日払い」なら、11/16〜12/15に働いた分を12/25にもらいます。わからなければ、そのままでOKです。': 'Example: “closing on the 15th, paid on the 25th of the same month” means work from 11/16 to 12/15 is paid on 12/25. If you are not sure, leave it as it is.', '時給は時間や曜日で変わりますか？': 'Does the wage change by time or day?', '同じ': 'Same', '変わる': 'Changes', '基本と違う時給の時間を足してください。時間を空にすると「一日中」になります。': 'Add the times when the wage is different. Leave the time empty for all day.', '「＋○円プラス」は、その時の時給に足します（例：土日祝 ＋50円）。': '“＋ extra yen” is added to the wage at that time (e.g. weekends & holidays ＋50 yen).', '曜日': 'Days', '毎日': 'Every day', '平日': 'Weekdays', '土日': 'Weekends', '土日祝': 'Weekends & holidays', '祝日': 'Holidays', '決め方': 'Type', 'この時給にする': 'Set this wage', '＋○円プラス': '＋ extra yen', '時給（円）': 'Wage (yen)', 'プラスする金額（円）': 'Extra amount (yen)', '時間': 'Time', '（空なら一日中）': '(empty = all day)', 'この行を消す': 'Remove this row', '＋ 時給の行を追加': '＋ Add a wage row', '重なったときは「祝日 → 土日祝 → 土日 → 平日 → 毎日」の順で優先します。「この時給にする」と「＋○円プラス」は一緒に使えます。': 'When rows overlap, the order is: holidays → weekends & holidays → weekends → weekdays → every day. “Set this wage” and “＋ extra yen” can be used together.', '次の給料日': 'Next payday', 'バイト先ごと': 'By workplace', '計算': 'Calculated', 'もらった': 'Received', 'もらった：': 'Received:', '実際にもらった：': 'Actually received:', '（計算との差': '(difference', 'もらった金額を入力': 'Enter the amount received', '給料日ごとの給料・もらった金額の入力 →': 'Pay by payday / enter amount received →', 'もらったお金を収入として見る（お金） →': 'See money received as income →', '月ごとの記録（もらう月）': 'By month (month paid)', '合計': 'Total', '月': 'Month', 'この月の給料（計算）': "This month's pay (calculated)", 'シフトの修正・削除は、': 'To edit or delete a shift, use the “⋯” menu on the', 'シフト画面': 'Shifts screen', 'の「⋯」からできます。': '.', '収入の一覧': 'Income list', 'この月の収入はまだありません。': 'No income this month yet.', 'その他の収入を追加': 'Add other income', '種類': 'Type', '仕送り': 'Allowance from family', '奨学金': 'Scholarship', 'その他': 'Other', 'バイト代': 'Part-time pay', '金額（円）': 'Amount (yen)', '例：30000': 'e.g. 30000', '例：12月分の仕送り': 'e.g. December allowance', 'バイト代は、給料画面で「もらった金額」を入れると自動でここに入ります。': 'Part-time pay appears here automatically when you enter the amount received on the Salary screen.', '給料画面で入力 →': 'Enter on the Salary screen →', 'この収入を削除しますか？': 'Delete this income?', '給料画面から自動': 'from the Salary screen', '6文字以上': '6 characters or more', '🇯🇵 日本語': '🇯🇵 Japanese', '日本語': 'Japanese', '英語': 'English'}

# 数字などが入る文（正規表現）
MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
WEEK = {"月": "Mon", "火": "Tue", "水": "Wed", "木": "Thu", "金": "Fri", "土": "Sat", "日": "Sun"}
DAYS = {"毎日": "Every day", "平日": "Weekdays", "土日": "Weekends", "土日祝": "Weekends & holidays", "祝日": "Holidays"}


def _day_en(v):
    return "the last day" if v == "末日" else "the " + _ordinal(int(v[:-1]))


def _ordinal(n):
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def cycle_en(m):
    when = "same month" if m.group(2) == "当月" else "next month"
    return f"closes on {_day_en(m.group(1))}, paid on {_day_en(m.group(3))} of the {when}"


PATTERNS = [
    (re.compile(r"(\d+)件"), r"\1"),
    (re.compile(r"今月 (\d+)件"), r"\1 this month"),
    (re.compile(r"(\d+)年"), r"\1"),
    (re.compile(r"(\d+)月"), lambda m: MONTHS[int(m.group(1))]),
    (re.compile(r"(\d+)日"), r"\1"),
    (re.compile(r"(\d{4})年(\d+)月"), lambda m: f"{MONTHS[int(m.group(2))]} {m.group(1)}"),
    (re.compile(r"(\d{4})年 (\d+)月"), lambda m: f"{MONTHS[int(m.group(2))]} {m.group(1)}"),
    (re.compile(r"(📅 )(\d{4})年(\d+)月(\d+)日"), lambda m: f"{m.group(1)}{MONTHS[int(m.group(3))]} {m.group(4)}, {m.group(2)}"),
    (re.compile(r"\(([月火水木金土日])\)"), lambda m: "(" + WEEK[m.group(1)] + ")"),
    (re.compile(r"([+\-]?)([\d,]+)円"), r"\1¥\2"),
    (re.compile(r"予定 ([\d,]+)円"), r"planned ¥\1"),
    (re.compile(r"(\d{4})年(\d+)月にもらう給料（計算）"), lambda m: f"Pay received in {MONTHS[int(m.group(2))]} {m.group(1)} (calculated)"),
    (re.compile(r"(\d{4})年(\d+)月にもらう給料のシフトはありません。"), lambda m: f"No shifts paid in {MONTHS[int(m.group(2))]} {m.group(1)}."),
    (re.compile(r"(\d{4})年(\d+)月のシフトはまだありません。"), lambda m: f"No shifts in {MONTHS[int(m.group(2))]} {m.group(1)} yet."),
    (re.compile(r"(\d{4})年(\d+)月の収入"), lambda m: f"Income in {MONTHS[int(m.group(2))]} {m.group(1)}"),
    (re.compile(r"(\d{4})年の合計："), r"Total for \1:"),
    (re.compile(r"(\d{4})年の月ごとの収入"), r"Income by month in \1"),
    (re.compile(r"(\S+) の(メニュー)"), r"Menu for \1"),
    (re.compile(r"(\S+) もらった金額"), r"Amount received from \1"),
    (re.compile(r"(\S+) を削除しますか？シフトと給料の記録も全部消えます。"), r"Delete \1? All its shifts and salary records will also be deleted."),
    (re.compile(r"(\d+/\d+) のシフトを削除しますか？"), r"Delete the shift on \1?"),
    (re.compile(r"(\d+/\d+)　(.+)"), r"\1　\2"),
    (re.compile(r"(.+)（(\d+)月締め分）"), lambda m: f"{m.group(1)} (closing {MONTHS[int(m.group(2))]})"),
    (re.compile(r"(\d+/\d+) (.+) の給料（予定 ([\d,]+)円）がまだ入力されていません。"), r"\1 \2: pay (planned ¥\3) has not been entered yet."),
    (re.compile(r"休憩 (\d+)分"), r"Break \1 min"),
    (re.compile(r"実働 ([\d.]+)h"), r"Worked \1h"),
    (re.compile(r"時給 ([\d,]+)円（深夜は25%増し）"), r"Wage ¥\1 (late night +25%)"),
    (re.compile(r"・(末日|\d+日)締め・(当月|翌月)(末日|\d+日)払い"), lambda m: "・" + cycle_en(m)),
    (re.compile(r"・(毎日|平日|土日|土日祝|祝日) (一日中|\d+:\d+〜\d+:\d+) ([+\d,]+)円"), lambda m: f"・{DAYS[m.group(1)]} {'all day' if m.group(2) == '一日中' else m.group(2)} {'+¥' + m.group(3)[1:] if m.group(3).startswith('+') else '¥' + m.group(3)}"),
    (re.compile(r"(\d+)日 ／ 実働 ([\d.]+)時間 ／ 時給 ([\d,]+)円"), r"\1 days / worked \2 h / wage ¥\3"),
    (re.compile(r"給料日 (\d+/\d+) ／ 働いた期間 (\S+)（(\d+)日・([\d.]+)h）"), r"Payday \1 / work period \2 (\3 days, \4 h)"),
    (re.compile(r"今日までの分 ([\d,]+)円（残りは予定）"), r"Up to today ¥\1 (the rest is planned)"),
    (re.compile(r"(\d+)日 ／ 実働 ([\d.]+)時間"), r"\1 days / worked \2 h"),
    (re.compile(r"エラー番号：(\d+)"), r"Error code: \1"),
    (re.compile(r"📝 Due：(.+)"), r"📝 Due: \1"),
    (re.compile(r"「(.+)」の締め切りは今日です！"), r"“\1” is due today!"),
    (re.compile(r"「(.+)」の締め切りは明日です！"), r"“\1” is due tomorrow!"),
    (re.compile(r"「(.+)」の締め切りまであと(\d+)日です。"), r"“\1” is due in \2 days."),
    (re.compile(r"期限切れの宿題が(\d+)件あります。早急に対応しましょう。"), r"You have \1 overdue homework items. Please take care of them soon."),
    (re.compile(r"未完了の宿題が(\d+)件あります。優先順位をつけて取り組みましょう。"), r"You have \1 unfinished homework items. Decide which to do first."),
    (re.compile(r"アルバイトの合計時間が([\d.]+)時間あります。勉強時間もしっかり確保しましょう。"), r"You have \1 hours of part-time work. Make sure you also keep time for studying."),
    (re.compile(r"今週のアルバイトは([\d.]+)時間です。バランスよく勉強も進めましょう。"), r"You have \1 hours of part-time work this week. Keep a good balance with studying."),
    (re.compile(r"今のところ問題はありません。この調子で頑張りましょう！"), r"Everything looks fine. Keep it up!"),
]

# <script> の中の文字
SCRIPT = [
    ("pay.toLocaleString() + '円'", "'¥' + pay.toLocaleString()"),
    ("'実働 ' + d.work_hours + '時間'", "'Worked ' + d.work_hours + ' h'"),
    ("' ／ 休憩 ' + d.break_minutes + '分'", "' / break ' + d.break_minutes + ' min'"),
    ("'プラスする金額（円）' : '時給（円）'", "'Extra amount (yen)' : 'Wage (yen)'"),
    ("'例：50' : '例：1200'", "'e.g. 50' : 'e.g. 1200'"),
]

_JP = re.compile(r"[぀-ヿ一-鿿]")
MISSING = set()


def _tr(text):
    key = text.strip()
    if not key or not _JP.search(key):
        return text
    out = WORDS.get(key)
    if out is None:
        for pat, rep in PATTERNS:
            m = pat.fullmatch(key)
            if m:
                out = rep(m) if callable(rep) else m.expand(rep)
                break
    if out is None:
        if os.environ.get("I18N_COLLECT"):
            MISSING.add(key)
        return text
    lead = text[: len(text) - len(text.lstrip())]
    tail = text[len(text.rstrip()):]
    return lead + out + tail


def _text_nodes(html):
    return re.sub(r">([^<>]+)<", lambda m: ">" + _tr(m.group(1)) + "<", html)


def _attrs(html):
    html = re.sub(r'(placeholder|aria-label|title)="([^"]*)"', lambda m: f'{m.group(1)}="{_tr(m.group(2))}"', html)
    html = re.sub(r"confirm\('([^']*)'\)", lambda m: "confirm('" + _tr(m.group(1)).replace("'", "\\'") + "')", html)
    return html


def translate_html(html):
    # <script> と <style> の中は別に扱う
    parts = re.split(r"(<script\b.*?</script>|<style\b.*?</style>)", html, flags=re.S)
    out = []
    for p in parts:
        if p.startswith("<style"):
            out.append(p)
        elif p.startswith("<script"):
            for a, b in SCRIPT:
                p = p.replace(a, b)
            out.append(p)
        else:
            p = _text_nodes(p)
            p = _attrs(p)
            out.append(p)
    html = "".join(out)
    return html.replace('<html lang="ja">', '<html lang="en">', 1)
