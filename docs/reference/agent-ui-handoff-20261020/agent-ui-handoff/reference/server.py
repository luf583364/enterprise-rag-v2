"""Loopback-only design preview; streams authored examples, never model output."""

from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
BLOCKS = re.compile(r"<!-- stream:([a-z-]+)(:text)? -->(.*?)<!-- /stream -->", re.S)
ITEMS = re.compile(r"<!-- item:([a-z-]+) -->(.*?)<!-- /item -->", re.S)


def data_skeleton(markup):
    items = list(ITEMS.finditer(markup))
    keys = [match[1] for match in items]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate data item")

    def placeholder(match):
        key, fragment = match.groups()
        root = re.match(r'\s*<(td|tr|g)\b[^>]*\bdata-stream-item="' + re.escape(key) + r'"', fragment)
        if not root:
            raise ValueError("Invalid data item root")
        tag = root[1]
        content = ''
        if tag == 'td':
            content = '<span aria-label="等待接收数据">—</span><small>待接收</small>'
        elif tag == 'tr':
            heading = re.search(r'<th\b.*?</th>', fragment, re.S)
            if not heading:
                raise ValueError("Missing comparison label")
            content = heading[0] + '<td>待接收</td><td>待接收</td><td>待接收</td>'
        return f'<{tag} data-stream-item="{key}" class="data-pending">{content}</{tag}>'

    skeleton = ITEMS.sub(placeholder, markup)
    skeleton = re.sub(r'(\bdata-stream-status>).*?(</span>)',
                      lambda match: match[1] + f'正在接收 0/{len(items)}' + match[2], skeleton)
    return skeleton, [(match[1], match[2]) for match in items]


class TextSkeleton(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.texts = []

    def handle_starttag(self, tag, attrs):
        self.parts.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        self.parts.append(f"</{tag}>")

    def handle_startendtag(self, tag, attrs):
        self.parts.append(self.get_starttag_text())

    def handle_data(self, data):
        if not data.strip():
            self.parts.append(data)
            return
        self.parts.append(f'<span data-stream-node="{len(self.texts)}"></span>')
        self.texts.append(data)


def report_events(source):
    blocks = list(BLOCKS.finditer(source))
    ids = [match[1] for match in blocks]
    if not blocks or len(ids) != len(set(ids)):
        raise ValueError("Missing or duplicate preview blocks")
    steps = ("正在明确问题", "正在查询销售数据", "正在核对关联资料", "正在整理分析结果")
    for index, label in enumerate(steps):
        yield "step", {"index": index, "label": label}, 0.48
    for match in blocks:
        block_id, text_mode, markup = match.groups()
        if ITEMS.search(markup):
            skeleton, items = data_skeleton(markup)
            yield "block", {"id": block_id, "html": skeleton, "pending_items": len(items)}, 0.3
            for index, (key, fragment) in enumerate(items):
                yield "data_item", {"id": block_id, "key": key, "html": fragment,
                                    "completed": index + 1, "total": len(items)}, 0.55
            yield "block_end", {"id": block_id}, 0.12
            continue
        if not text_mode:
            yield "block", {"id": block_id, "html": markup}, 0.26
            continue
        parser = TextSkeleton()
        parser.feed(markup)
        parser.close()
        yield "block", {"id": block_id, "html": "".join(parser.parts), "writing": True}, 0.08
        for node, text in enumerate(parser.texts):
            for offset in range(0, len(text), 4):
                yield "delta", {"id": block_id, "node": node, "text": text[offset:offset + 4]}, 0.065
        yield "block_end", {"id": block_id}, 0.12
    yield "done", {"blocks": len(blocks)}, 0


class PreviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        if urlsplit(self.path).path != "/api/preview/stream":
            return super().do_GET()
        source = (ROOT / "index.html").read_text(encoding="utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            for kind, payload, delay in report_events(source):
                data = json.dumps(payload, ensure_ascii=False)
                self.wfile.write(f"event: {kind}\ndata: {data}\n\n".encode("utf-8"))
                self.wfile.flush()
                if delay:
                    time.sleep(delay)
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == "__main__":
    print("Design preview: http://127.0.0.1:5190/?play=1", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 5190), PreviewHandler).serve_forever()
