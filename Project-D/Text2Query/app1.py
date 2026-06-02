import streamlit as st
import mysql.connector
import pandas as pd
import re
import ollama

# ---------------- PAGE CONFIG ----------------
st.set_page_config(page_title="Prompt to Query", layout="wide")

# ---------------- DB UTILS ----------------
def connect_db(host, user, password, database):
    return mysql.connector.connect(
        host=host, user=user, password=password, database=database
    )

def get_tables(conn):
    cur = conn.cursor(buffered=True)
    cur.execute("SHOW TABLES;")
    tables = [r[0] for r in cur.fetchall()]
    cur.close()
    return tables

def get_schema(conn):
    cur = conn.cursor(buffered=True)
    cur.execute("""
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = DATABASE()
        ORDER BY table_name;
    """)
    rows = cur.fetchall()
    cur.close()

    schema = {}
    for t, c in rows:
        schema.setdefault(t, []).append(c)

    schema_text = ""
    for t, cols in schema.items():
        schema_text += f"Table {t}: {', '.join(cols)}\n"
    return schema_text

# ---------------- LLM SQL GENERATOR ----------------
def generate_sql_with_ollama(user_prompt, schema_text):
    system_prompt = f"""
You are a MySQL SQL generator.

Allowed operations:
- SELECT
- DELETE

Rules:
- Generate exactly ONE SQL statement.
- Do NOT use UPDATE, INSERT, ALTER, DROP, TRUNCATE.
- Do NOT use markdown.
- Do NOT explain anything.
- Use only these tables and columns:
{schema_text}
- End with a semicolon.
"""

    response = ollama.chat(
        model="phi3:mini",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]
    )
    return response["message"]["content"].strip()

# ---------------- SQL SAFETY ----------------
def clean_sql(sql_text):
    sql_text = re.sub(r"```sql|```", "", sql_text, flags=re.IGNORECASE).strip()
    return sql_text

def is_allowed_sql(sql):
    blocked = ["update", "insert", "alter", "drop", "truncate"]
    return not any(word in sql.lower() for word in blocked)

def is_single_statement(sql):
    return sql.count(";") == 1

def is_select(sql):
    return sql.lower().startswith("select") or sql.lower().startswith("show")

def is_delete(sql):
    return sql.lower().startswith("delete")

# ---------------- UI ----------------
st.title("AI-Powered Smart Data Retreival with MySQL")

c1, c2 = st.columns(2)

with c1:
    host = st.text_input("Host", "localhost")
    user = st.text_input("User", "root")
    password = st.text_input("Password", type="password")
    database = st.text_input("Database")

    if st.button("Connect"):
        try:
            st.session_state.conn = connect_db(host, user, password, database)
            st.success("Connected to database")
        except Exception as e:
            st.error(e)

with c2:
    prompt = st.text_area(
        "Enter instruction in English",
        placeholder="show students table where marks 50 and above"
    )

    if st.button("Generate SQL (AI)"):
        if "conn" not in st.session_state:
            st.error("Connect to database first")
            st.stop()

        schema_text = get_schema(st.session_state.conn)

        with st.spinner("AI is generating SQL..."):
            raw_sql = generate_sql_with_ollama(prompt, schema_text)
            sql = clean_sql(raw_sql)

        if not is_single_statement(sql):
            st.error("AI produced invalid SQL (multiple statements).")
            st.stop()

        if not is_allowed_sql(sql):
            st.error("AI attempted a blocked operation.")
            st.stop()

        st.session_state.generated_sql = sql

# ---------------- EXECUTION ----------------
if "generated_sql" in st.session_state:
    sql = st.session_state.generated_sql

    st.subheader("Generated SQL")
    st.code(sql, language="sql")

    cur = st.session_state.conn.cursor(buffered=True)

    if is_select(sql):
        cur.execute(sql)
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description]
        st.dataframe(pd.DataFrame(rows, columns=cols))

    elif is_delete(sql):
        if st.checkbox("Confirm deletion"):
            try:
                cur.execute(sql)
                st.session_state.conn.commit()
                st.success("Rows deleted successfully")
            except mysql.connector.Error as e:
                st.error(e)

    cur.close()
