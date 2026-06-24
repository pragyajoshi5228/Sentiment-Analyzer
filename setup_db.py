import sqlite3

conn = sqlite3.connect("database.db")
cursor = conn.cursor()

cursor.execute("""
CREATE TABLE comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT,
    sentiment TEXT
)
""")

cursor.execute("INSERT INTO comments (text, sentiment) VALUES ('Good product', 'Positive')")
cursor.execute("INSERT INTO comments (text, sentiment) VALUES ('Bad service', 'Negative')")
cursor.execute("INSERT INTO comments (text, sentiment) VALUES ('Okay', 'Neutral')")

conn.commit()
conn.close()

print("Database ready ✅")