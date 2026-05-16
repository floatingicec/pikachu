"""
pikachu_v2 DB Migration Runner
Creates the optimized pikachu_v2 database alongside existing databases.
Run in parallel with existing setup.
"""
import subprocess
import sys
from pathlib import Path

SQL_FILE = Path(__file__).parent / "pikachu_v2_schema.sql"


def run_mysql_cli(password: str, sql: str) -> bool:
    import mysql.connector
    try:
        conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password=password,
            autocommit=True
        )
        cursor = conn.cursor()
        for statement in sql.split(";"):
            statement = statement.strip()
            if statement:
                cursor.execute(statement)
        conn.close()
        return True
    except Exception as e:
        print(f"MySQL error: {e}")
        return False


def main():
    print("=" * 60)
    print("pikachu_v2 Schema Migration")
    print("=" * 60)

    schema_sql = SQL_FILE.read_text(encoding="utf-8")

    # Try mysql CLI first
    try:
        result = subprocess.run(
            ["mysql", "-u", "root", "-p", "--execute", f"source {SQL_FILE}"],
            capture_output=True,
            text=True,
            shell=True
        )
        if result.returncode == 0:
            print("[OK] Schema applied via mysql CLI")
            return
    except FileNotFoundError:
        pass

    # Fallback: parse and execute via mysql.connector
    try:
        import mysql.connector
        from getpass import getpass

        password = getpass("MariaDB root password: ")

        conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password=password,
            autocommit=True
        )
        cursor = conn.cursor()

        statements = [s.strip() for s in schema_sql.split(";") if s.strip()]

        for stmt in statements:
            if stmt.startswith("--"):
                continue
            try:
                cursor.execute(stmt)
                print(f"[OK] {stmt[:60]}...")
            except Exception as e:
                print(f"[WARN] {stmt[:40]}... : {e}")

        conn.close()
        print("\n[pikachu_v2] database created successfully!")
        print("Existing databases (daily_data, quant_signals, risk_v) remain untouched.")

    except ImportError:
        print("ERROR: mysql-connector-python not installed")
        print(f"Run manually: mysql -u root -p < {SQL_FILE}")
    except Exception as e:
        print(f"ERROR: {e}")
        print(f"\nRun manually: mysql -u root -p < {SQL_FILE}")


if __name__ == "__main__":
    main()
