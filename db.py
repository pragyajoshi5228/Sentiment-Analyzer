import sqlite3

conn = sqlite3.connect("database.db")
cursor = conn.cursor()

print("---- USERS ----")
cursor.execute("SELECT * FROM users")
for row in cursor.fetchall():
    print(row)

print("\n---- COMMENTS ----")
cursor.execute("SELECT * FROM comments")
for row in cursor.fetchall():
    print(row)

conn.close()