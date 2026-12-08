"""StuPlan の全データをバックアップする（管理者用）

使い方（Macのターミナル）:
    cd ~/Desktop/stuplan_new
    DATABASE_URL='RenderのDATABASE_URLと同じ値' python3 backup_db.py

backups/ フォルダに、日付つきのJSONファイルができます。
パスワード（暗号化済み）も入るので、このファイルは人に渡さず、GitHubにも入れないでください。
"""
import json
import os
import sys
from datetime import date

try:
    import psycopg2
    import psycopg2.extras
except ImportError:
    sys.exit("psycopg2 がありません。 pip3 install psycopg2-binary を実行してください。")

url = os.environ.get("DATABASE_URL")
if not url:
    sys.exit("DATABASE_URL が設定されていません。上の使い方を見てください。")

conn = psycopg2.connect(url)
cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY table_name")
tables = [r["table_name"] for r in cur.fetchall()]
data = {"exported_at": date.today().isoformat(), "tables": {}}
for t in tables:
    cur.execute(f'SELECT * FROM "{t}"')
    data["tables"][t] = cur.fetchall()
    print(f"{t}: {len(data['tables'][t])}件")
conn.close()

os.makedirs("backups", exist_ok=True)
path = os.path.join("backups", f"stuplan_all_{date.today().isoformat()}.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2, default=str)
print("保存しました:", path)
