import argparse
import sqlite3
from contextlib import closing
from html import escape
from pathlib import Path
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server


def field(form, name, limit=20000):
    values = form.get(name, [])
    if len(values) != 1 or not values[0].strip() or len(values[0]) > limit:
        raise ValueError(f'请检查 {name}，需要一个非空值，最多 {limit} 个字符')
    return values[0].strip()


def number(value):
    if not value.isascii() or not value.isdigit() or len(value) > 18:
        raise ValueError('编号无效')
    return int(value)


def page(title, body):
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title>
    <style>
    *{{box-sizing:border-box}} body{{margin:0;background:#f4f5ef;color:#193333;font:16px/1.7 system-ui,sans-serif}}
    main,nav{{max-width:1040px;margin:auto;padding:18px 4%}}header{{background:#143938;color:white}}
    nav{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px}}nav a{{color:#fff}}
    h1,h2,h3{{line-height:1.35}} h1{{font-size:1.8rem}}h2{{font-size:1.25rem}}h3{{font-size:1.05rem}}
    .grid{{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr))}}
    section,article{{margin:16px 0;padding:20px;background:white;border:1px solid #d6dfda;border-radius:12px;overflow-wrap:anywhere}}
    section>:first-child,article>:first-child{{margin-top:0}}a{{color:#08665c;text-underline-offset:3px}}
    input,textarea,select,button{{font:inherit;border:1px solid #99b5b0;padding:9px;border-radius:6px}}
    textarea,input:not([type=checkbox]),select{{display:block;background:#fafcfb;width:100%;margin:6px 0 12px}}
    textarea{{min-height:122px;resize:vertical}}label{{display:block;margin-top:10px}}
    button{{background:#006759;color:white;border:none;cursor:pointer;padding:9px 18px;margin-top:10px}}
    button:hover{{background:#15443e}}small,summary{{color:#456364}}summary{{cursor:pointer}}
    blockquote{{margin:12px 0;padding:10px 16px;background:#edf5f1;border-left:3px solid #398274}}
    :target,mark{{background:#fff1c7}}.warn{{color:#8b4307}}.text{{white-space:pre-wrap}}
    table{{border-collapse:collapse;width:100%;table-layout:fixed}}td,th{{text-align:left;vertical-align:top;padding:10px;border-bottom:1px solid #d3ded9;overflow-wrap:anywhere}}
    @media(max-width:600px){{td,th{{padding:5px}}section,article{{padding:12px}}}}
    </style></head><body><header><nav><a href="/">{escape(title)}</a><span>单用户 · 本地规则演示</span></nav></header>
    <main>{body}</main></body></html>'''.encode()


def application(path, title, schema, route):
    def connect():
        database = sqlite3.connect(path)
        database.row_factory = sqlite3.Row
        database.execute('PRAGMA foreign_keys = ON')
        return database

    with closing(connect()) as database:
        database.executescript(schema)

    def handle(environ, start_response):
        headers = [('Content-Type', 'text/html; charset=utf-8'), ('Cache-Control', 'no-store'),
                   ('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")]
        status = '200 OK'
        try:
            method = environ['REQUEST_METHOD']
            form = None
            if method == 'POST':
                origin = environ.get('HTTP_ORIGIN')
                if origin and origin != 'http://' + environ.get('HTTP_HOST', ''):
                    raise ValueError('请从本地页面提交')
                length = number(environ.get('CONTENT_LENGTH') or '0')
                if length > 1000000 or not environ.get('CONTENT_TYPE', '').startswith('application/x-www-form-urlencoded'):
                    raise ValueError('请使用页面表单，提交大小限 1 MB')
                raw = environ['wsgi.input'].read(length).decode()
                form = parse_qs(raw, keep_blank_values=True, max_num_fields=50, errors='strict')
            elif method != 'GET':
                raise ValueError('请求方法不支持')
            with closing(connect()) as database, database:
                database.execute('BEGIN IMMEDIATE' if form is not None else 'BEGIN')
                content = route(database, environ['PATH_INFO'], form)
            if form is not None:
                headers.append(('Location', content))
                status, content = '303 See Other', ''
        except ValueError as error:
            status, content = '400 Bad Request', f'<h1>无法提交</h1><p>{escape(str(error))}</p><p>请返回上一页检查输入。</p>'
        except LookupError:
            status, content = '404 Not Found', '<h1>记录不存在</h1>'
        except sqlite3.Error:
            status, content = '503 Service Unavailable', '<h1>数据未保存，请检查本地数据库后重试。</h1>'
        result = page(title, content)
        start_response(status, headers)
        return [result]

    return handle


def serve(factory, port):
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=port)
    parser.add_argument('--db', default=Path(__file__).with_name('local.sqlite3'))
    args = parser.parse_args()
    with make_server('127.0.0.1', args.port, factory(args.db)) as server:
        print(f'打开 http://127.0.0.1:{server.server_port}/ ，按 Ctrl+C 结束', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return
