"""Локальный HTTP-интерфейс для библиотеки подготовки снимков."""

import json
import logging
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from zipfile import BadZipFile

from images_prep import (
    OUTPUT_NAME,
    browse_directory,
    process_images,
    save_archive,
)

PROJECT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class ArchiveServer(ThreadingHTTPServer):
    """Хранить временный архив и состояние сеанса веб-интерфейса."""

    daemon_threads = False

    def __init__(self, temporary_dir: Path) -> None:
        """Запустить сервер на свободном локальном порту."""
        super().__init__(("127.0.0.1", 0), RequestHandler)
        self.token = secrets.token_urlsafe(24)
        self.prepared_zip = temporary_dir / OUTPUT_NAME
        self.archive_id: str | None = None
        self.lock = Lock()

    def process(self, values: list[str]) -> dict[str, str]:
        """Подготовить архив и вернуть идентификатор результата."""
        paths = [Path(value) for value in values]
        # Блокировка защищает общий временный архив и его идентификатор.
        with self.lock:
            process_images(paths, self.prepared_zip)
            self.archive_id = secrets.token_urlsafe(12)
            return {"archive": self.archive_id, "name": OUTPUT_NAME}

    def save(self, archive_id: str, folder: str, name: str) -> dict[str, str]:
        """Сохранить только тот результат, который открыл браузер."""
        with self.lock:
            if self.archive_id is None or archive_id != self.archive_id:
                raise ValueError("Подготовьте архив заново.")
            return {
                "description": save_archive(self.prepared_zip, folder, name)
            }


class RequestHandler(BaseHTTPRequestHandler):
    """Отдавать страницу и принимать команды браузера по HTTP."""

    server: ArchiveServer

    def setup(self) -> None:
        """Ограничить время ожидания данных от клиента."""
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, _format, *args) -> None:
        """Пропустить служебный журнал HTTP-запросов."""

    def respond(self, status: int, content_type: str, body: bytes) -> None:
        """Отправить HTTP-ответ с общими заголовками."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_response(self, status: int, data: dict) -> None:
        """Закодировать ответ сервера в JSON."""
        self.respond(
            status, "application/json", json.dumps(data).encode("utf-8")
        )

    def do_GET(self) -> None:
        """Отдать страницу или один из файлов интерфейса."""
        asset = (
            "/" if self.path == f"/session/{self.server.token}/" else self.path
        )
        if asset not in ASSETS:
            self.json_response(404, {"error": "Страница не найдена."})
            return
        filename, content_type = ASSETS[asset]
        self.respond(
            200, content_type, (PROJECT / "web" / filename).read_bytes()
        )

    def do_POST(self) -> None:
        """Проверить ключ сеанса и выполнить команду интерфейса."""
        token = self.headers.get("X-Images-Prep-Key", "").encode("latin-1")
        if not secrets.compare_digest(
            token, self.server.token.encode("ascii")
        ):
            self.json_response(403, {"error": "Откройте ссылку из терминала."})
            return

        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1024 * 1024:
                raise ValueError("Некорректный размер запроса.")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise TypeError("Некорректный запрос.")
            if self.path == "/browse" and isinstance(data.get("path"), str):
                result = browse_directory(data["path"])
            elif (
                self.path == "/process"
                and isinstance(data.get("paths"), list)
                and all(
                    isinstance(path, str) and path for path in data["paths"]
                )
            ):
                result = self.server.process(data["paths"])
            elif self.path == "/save" and all(
                isinstance(data.get(key), str)
                for key in ("archive", "folder", "name")
            ):
                result = self.server.save(
                    data["archive"], data["folder"], data["name"]
                )
            else:
                raise ValueError("Некорректный запрос.")
        except FileExistsError:
            self.json_response(
                409,
                {
                    "error": (
                        "Файл уже существует. Выберите другое имя или папку."
                    )
                },
            )
        except (
            BadZipFile,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            self.json_response(400, {"error": str(error)})
        else:
            self.json_response(200, result)


def main() -> None:
    """Запустить локальный веб-интерфейс до нажатия Ctrl+C."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with (
        TemporaryDirectory() as temporary_dir,
        ArchiveServer(Path(temporary_dir)) as server,
    ):
        url = f"http://127.0.0.1:{server.server_port}/session/{server.token}/"
        print(
            f"Откройте в браузере {url}\nДля остановки нажмите Ctrl+C.",
            flush=True,
        )
        Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nСервер остановлен.")


if __name__ == "__main__":
    main()
