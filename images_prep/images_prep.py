"""Подготовка снимков и ZIP-архивов для анализа охранной зоны."""

import json
import logging
from collections.abc import Generator, Sequence
from contextlib import closing
from hashlib import file_digest
from io import BytesIO
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import BinaryIO
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageOps

OUTPUT_NAME = "PPL_field.zip"
MAX_SIDE = 2048
JPEG_QUALITY = 85
EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}
SOURCE_EXTENSIONS = EXTENSIONS | {".zip"}

logger = logging.getLogger(__name__)


def browse_directory(value: str | Path = "") -> dict[str, object]:
    """Вернуть содержимое папки и путь к ней для навигации.

    Пустой путь открывает домашнюю папку. Скрытые элементы и недоступные
    записи пропускаются. Обычные файлы помечаются по поддержке формата.
    """
    directory = Path(value).resolve() if value else Path.home()
    folders = []
    files = []
    for path in sorted(
        directory.iterdir(), key=lambda entry: entry.name.casefold()
    ):
        if path.name.startswith("."):
            continue
        try:
            is_directory = path.is_dir()
            is_file = not is_directory and path.is_file()
        except OSError:
            # На смонтированном диске отдельные системные файлы недоступны.
            continue
        if is_directory or is_file:
            entries = folders if is_directory else files
            entries.append(
                {
                    "name": path.name,
                    "path": str(path),
                    "directory": is_directory,
                    "selectable": (
                        is_file and path.suffix.lower() in SOURCE_EXTENSIONS
                    ),
                }
            )

    return {
        "path": str(directory),
        "parent": str(directory.parent)
        if directory != directory.parent
        else None,
        "breadcrumbs": [
            {"name": ancestor.name or str(ancestor), "path": str(ancestor)}
            for ancestor in (*reversed(directory.parents), directory)
        ],
        "entries": folders + files,
    }


def _raise_walk_error(error: OSError) -> None:
    # Path.walk по умолчанию пропускает ошибки чтения подкаталогов.
    raise error


def _iter_images(
    paths: Sequence[Path],
) -> Generator[tuple[str, Path | BinaryIO], None, None]:
    for path in paths:
        if path.is_dir():
            for directory, subdirectories, filenames in path.walk(
                on_error=_raise_walk_error
            ):
                subdirectories.sort()
                for filename in sorted(filenames):
                    entry = directory / filename
                    if entry.suffix.lower() in EXTENSIONS and entry.is_file():
                        yield entry.relative_to(path).as_posix(), entry
        elif path.suffix.lower() == ".zip":
            with ZipFile(path) as archive:
                for entry in sorted(
                    archive.infolist(), key=lambda item: item.filename
                ):
                    suffix = Path(entry.filename).suffix.lower()
                    if not entry.is_dir() and suffix in EXTENSIONS:
                        # Поток остаётся открытым, пока Pillow читает снимок.
                        with archive.open(entry) as image_file:
                            yield entry.filename, image_file
        else:
            yield path.name, path


def process_images(
    input_paths: Path | Sequence[Path], output_zip: Path
) -> None:
    """Конвертировать снимки без EXIF и записать ZIP с разметкой.

    Источниками могут быть снимки, папки с подкаталогами и ZIP-архивы.
    Готовый ZIP заменяет прежний результат только после успешной обработки.
    При пустом или неподдерживаемом наборе источников возникает ValueError.
    """
    if output_zip.suffix.lower() != ".zip":
        raise ValueError("Укажите имя файла с расширением .zip.")

    paths = [input_paths] if isinstance(input_paths, Path) else input_paths
    if not paths or any(
        not (
            path.is_dir()
            or (path.is_file() and path.suffix.lower() in SOURCE_EXTENSIONS)
        )
        for path in paths
    ):
        raise ValueError("Выберите существующие снимки, папки или ZIP-архивы.")

    destination = output_zip.resolve()
    if any(path.resolve() == destination for path in paths):
        raise ValueError(
            "Выберите путь для результата отдельно от источников."
        )

    # Временный файл на том же диске позволяет заменить результат атомарно.
    with TemporaryDirectory(dir=output_zip.parent) as temp_directory:
        staged_zip = Path(temp_directory) / OUTPUT_NAME
        _write_archive(paths, staged_zip)
        staged_zip.replace(output_zip)


def _write_archive(paths: Sequence[Path], output_zip: Path) -> None:
    corridors = []
    with (
        closing(_iter_images(paths)) as images,
        ZipFile(output_zip, "w", compression=ZIP_DEFLATED) as archive,
    ):
        for image_id, (source_name, source) in enumerate(images, start=1):
            filename = f"{image_id:02d}.jpg"
            archive_path = f"data/images/{filename}"
            # Поворот переносится в пиксели до удаления EXIF.
            with (
                Image.open(source) as original,
                ImageOps.exif_transpose(original).convert("RGB") as image,
            ):
                original_size = image.size
                image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
                new_size = image.size
                with BytesIO() as buffer:
                    # Без аргумента exif Pillow записывает JPEG без EXIF.
                    image.save(
                        buffer,
                        format="JPEG",
                        quality=JPEG_QUALITY,
                        optimize=True,
                    )
                    jpeg = buffer.getvalue()

            archive.writestr(archive_path, jpeg)
            # Шаблон полосы задаётся в процентах от размеров кадра.
            corridors.append(
                {
                    "image_id": image_id,
                    "file_name": filename,
                    "description": f"Участок трассы #{image_id:02d}",
                    "polygon_pct": [
                        [35.0, 0.0],
                        [65.0, 0.0],
                        [65.0, 100.0],
                        [35.0, 100.0],
                    ],
                }
            )
            logger.info(
                "[%02d] %s -> %s | %dx%d -> %dx%d | %.0f КБ",
                image_id,
                source_name,
                archive_path,
                *original_size,
                *new_size,
                len(jpeg) / 1024,
            )

        if not corridors:
            raise ValueError(
                "По указанным путям нет изображений подходящего формата."
            )

        corridors_json = json.dumps(corridors, ensure_ascii=False, indent=2)
        archive.writestr("data/corridors.json", corridors_json.encode("utf-8"))


def save_archive(prepared_zip: Path, folder: str | Path, name: str) -> str:
    """Сохранить готовый ZIP и вернуть его путь, размер и SHA-256.

    Существующий файл защищён от перезаписи. При ошибке копирования
    частично записанный файл удаляется.
    """
    directory = Path(folder)
    if not folder or not directory.is_dir():
        raise ValueError("Выберите существующую папку.")
    if Path(name).name != name or Path(name).suffix.lower() != ".zip":
        raise ValueError("Укажите имя файла с расширением .zip.")

    destination = directory / name
    with prepared_zip.open("rb") as source:
        target = destination.open("xb")
        try:
            with target:
                copyfileobj(source, target)
        except (OSError, KeyboardInterrupt):
            destination.unlink()
            raise

    with destination.open("rb") as archive:
        digest = file_digest(archive, "sha256").hexdigest()
    size = destination.stat().st_size
    return (
        f"Архив сохранён: {destination.resolve()}\n"
        f"Размер: {size / (1024 * 1024):.2f} МБ\n"
        f'FIELD_ARCHIVE_SHA256 = "{digest}"'
    )
