import csv
import io
import json
import os
import sqlite3
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "desafio10s.db")
HTML_PATH = os.path.join(BASE_DIR, "jogo_10s_pro (1).html")
PORT = int(os.environ.get("PORT", "8000"))


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts INTEGER NOT NULL,
                nome TEXT NOT NULL,
                cor TEXT NOT NULL,
                ms INTEGER NOT NULL,
                diff INTEGER NOT NULL,
                modo TEXT NOT NULL DEFAULT 'classic',
                player_id TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts INTEGER NOT NULL,
                nome TEXT NOT NULL,
                cor TEXT NOT NULL,
                placar TEXT NOT NULL,
                player_id TEXT NOT NULL DEFAULT ''
            )
            """
        )
        for tbl in ("attempts", "matches"):
            try:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN player_id TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass
        conn.commit()


def csv_safe(val):
    text = str(val)
    if text and text[0] in ("=", "+", "-", "@"):
        text = "'" + text
    return text


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        path = self.path.split("?")[0]

        if path in ("/", "/index.html"):
            if not os.path.exists(HTML_PATH):
                self.send_error(HTTPStatus.NOT_FOUND, "HTML principal nao encontrado.")
                return
            with open(HTML_PATH, "rb") as f:
                content = f.read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)
            return

        if path == "/api/data":
            with get_conn() as conn:
                attempts = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT id, ts, nome, cor, ms, diff, modo, player_id FROM attempts ORDER BY ts ASC, id ASC"
                    ).fetchall()
                ]
                matches = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT id, ts, nome, cor, placar, player_id FROM matches ORDER BY ts ASC, id ASC"
                    ).fetchall()
                ]
            self._send_json(
                {
                    "engine": "sqlite",
                    "dbFile": os.path.basename(DB_PATH),
                    "attempts": attempts,
                    "matches": matches,
                }
            )
            return

        if path == "/api/export.csv":
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT ts, nome, cor, ms, diff, modo FROM attempts ORDER BY ts ASC, id ASC"
                ).fetchall()

            buf = io.StringIO()
            writer = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_ALL)
            writer.writerow(
                ["Data/Hora", "Nome", "Cor", "Tempo (s)", "Diferenca Absoluta (s)", "Desvio (s)", "Modo"]
            )
            for r in rows:
                dt = datetime.fromtimestamp(r["ts"] / 1000.0).strftime("%d/%m/%Y %H:%M:%S")
                tempo = f"{r['ms'] / 1000:.3f}".replace(".", ",")
                diff_abs = f"{r['diff'] / 1000:.3f}".replace(".", ",")
                desvio = f"{(r['ms'] - 10000) / 1000:.3f}".replace(".", ",")
                writer.writerow(
                    [
                        csv_safe(dt),
                        csv_safe(r["nome"]),
                        csv_safe(r["cor"]),
                        tempo,
                        diff_abs,
                        csv_safe(desvio),
                        csv_safe(r["modo"]),
                    ]
                )

            payload = ("\ufeff" + buf.getvalue()).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="desafio10s_resultados.csv"')
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            data = self._read_json()
        except Exception as exc:
            self._send_json({"error": f"JSON invalido: {exc}"}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/attempts":
            items = data.get("attempts")
            if items is None and "nome" in data:
                items = [data]
            if not isinstance(items, list):
                self._send_json({"error": "Lista 'attempts' obrigatoria."}, status=HTTPStatus.BAD_REQUEST)
                return

            with get_conn() as conn:
                for item in items:
                    conn.execute(
                        "INSERT INTO attempts (ts, nome, cor, ms, diff, modo, player_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            int(item["ts"]),
                            str(item["nome"]).strip(),
                            str(item["cor"]),
                            int(item["ms"]),
                            int(item["diff"]),
                            str(item.get("modo", "classic")),
                            str(item.get("player_id", "")),
                        ),
                    )
                conn.commit()
                total = conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
            self._send_json({"ok": True, "totalAttempts": total})
            return

        if path == "/api/matches":
            with get_conn() as conn:
                conn.execute(
                    "INSERT INTO matches (ts, nome, cor, placar, player_id) VALUES (?, ?, ?, ?, ?)",
                    (
                        int(data["ts"]),
                        str(data["nome"]).strip(),
                        str(data["cor"]),
                        str(data["placar"]),
                        str(data.get("player_id", "")),
                    ),
                )
                conn.commit()
            self._send_json({"ok": True})
            return

        if path == "/api/import":
            attempts = data.get("attempts") or []
            matches = data.get("matches") or []
            with get_conn() as conn:
                existing_a = conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
                existing_m = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
                if existing_a == 0:
                    for item in attempts:
                        conn.execute(
                            "INSERT INTO attempts (ts, nome, cor, ms, diff, modo, player_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (
                                int(item["ts"]),
                                str(item["nome"]).strip(),
                                str(item["cor"]),
                                int(item["ms"]),
                                int(item["diff"]),
                                str(item.get("modo", "classic")),
                                str(item.get("player_id", "")),
                            ),
                        )
                if existing_m == 0:
                    for item in matches:
                        conn.execute(
                            "INSERT INTO matches (ts, nome, cor, placar, player_id) VALUES (?, ?, ?, ?, ?)",
                            (
                                int(item["ts"]),
                                str(item["nome"]).strip(),
                                str(item["cor"]),
                                str(item["placar"]),
                                str(item.get("player_id", "")),
                            ),
                        )
                conn.commit()
            self._send_json({"ok": True})
            return

        if path == "/api/clear":
            with get_conn() as conn:
                conn.execute("DELETE FROM attempts")
                conn.execute("DELETE FROM matches")
                conn.commit()
            self._send_json({"ok": True})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main():
    init_db()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), AppHandler)
    print(f"Servidor ativo em http://localhost:{PORT} (SQLite: {DB_PATH})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
