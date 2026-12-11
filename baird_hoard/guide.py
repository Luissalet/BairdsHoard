"""Self-contained, searchable illustrated guides from moments of one saved recording."""
import base64
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from .errors import BairdError


def save_guide(library, args):
    source = library.path_of(args.name)
    original = source.stat()
    info = library.describe(source)
    if info["kind"] != "video":
        raise BairdError("invalid", "Elige un vídeo de la biblioteca.")
    title = args.title.strip() or source.stem
    points = sorted(args.steps, key=lambda step: step.seconds)
    stamps = [round(step.seconds * 1000) for step in points]
    if len(set(stamps)) != len(points):
        raise BairdError("invalid", "Elige instantes distintos para cada paso.")
    with TemporaryDirectory(prefix=".baird-guide-", dir=source.parent) as temp:
        staged = Path(temp) / "guide.html"
        with staged.open("w", encoding="utf-8") as page:
            page.write(f'<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                       f'<title>{escape(title)}</title><style>body{{margin:2em auto;padding:0 1em;max-width:70em;font:16px/1.5 system-ui;'
                       'color:#202631;background:white;overflow-wrap:anywhere}img{max-width:100%;height:auto}section{break-inside:avoid;'
                       'padding:1em 0;border-top:1px solid #ccc}h2{display:inline;margin-right:1em}pre{white-space:pre-wrap;font:inherit}'
                       'a{color:#165e97}nav a{margin-right:1em}</style>'
                       f'<h1>{escape(title)}</h1><p data-baird-video="{escape(source.name)}">{escape(source.name)}</p><nav>')
            for n in range(1, len(points) + 1):
                page.write(f'<a href="#paso-{n}">Paso {n}</a>')
            page.write('</nav>\n')
            for n, (step, ms) in enumerate(zip(points, stamps), 1):
                frame = library.frame_jpeg(source, 2048, at_seconds=step.seconds)
                stamp = f"{ms // 60000:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"
                label = escape(step.note.strip() or f"Paso {n}")
                page.write(f'<div id="paso-{n}"></div>\n<section><h2>{stamp}</h2>'
                           f'<a href="{quote(source.name)}#t={step.seconds}">Ver en el vídeo</a>'
                           f'<pre>{label}</pre><img alt="Paso {n}" src="data:image/jpeg;base64,{base64.b64encode(frame).decode()}"></section>\n')
            page.write('</html>')
        with library._lock:
            current = library.path_of(args.name)
            stat = current.stat()
            if current != source or stat.st_mtime_ns != original.st_mtime_ns or stat.st_size != original.st_size:
                raise BairdError("conflict", "El vídeo ha cambiado. Vuelve a abrirlo.")
            target = library._new_path("Guía", ".html", folder=source.parent)
            staged.rename(target)
            return library._remember(target, origin="guide")
