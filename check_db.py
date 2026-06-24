import sqlite3
import pandas as pd
import os

DB_PATH = "database.db"

# Check DB exists
if not os.path.exists(DB_PATH):
    print("❌ database.db not found")
    exit()

conn = sqlite3.connect(DB_PATH)

# ================= USERS =================
print("\n" + "="*50)
print("👤 USERS TABLE")
print("="*50)

try:
    df_users = pd.read_sql("SELECT id, name, email, password FROM users", conn)

    if df_users.empty:
        print("No users found ❌")
    else:
        print(df_users.to_string(index=False))

except Exception as e:
    print("Error in users table:", e)


# ================= COMMENTS =================
print("\n" + "="*50)
print("💬 COMMENTS TABLE")
print("="*50)

try:
    df_comments = pd.read_sql("""
        SELECT id, text, sentiment, confidence, source
        FROM comments
        ORDER BY id DESC
    """, conn)

    if df_comments.empty:
        print("No comments found ❌")
    else:
        df_comments["text"] = df_comments["text"].apply(
            lambda x: x[:40] + "..." if len(str(x)) > 40 else x
        )
        print(df_comments.to_string(index=False))

except Exception as e:
    print("Error in comments table:", e)

conn.close()

print("\n✅ Done!")