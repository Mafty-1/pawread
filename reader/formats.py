# -*- coding: utf-8 -*-
"""多格式解析：把各种电子书 / 文献读成阅读器统一的 book 结构。

统一结构（与 reader_server.parse_docx / parse_txt 一致）：
    {
      "title": str, "subtitle": str, "meta": str, "name": str, "kind": str,
      "intro":    [{"t": "p"|"h2"|"small", "x": str}],
      "sections": [{"num": str, "title": str, "vol": str, "blocks": [{"t","x"}]}],
      "chars":    int,
    }

支持的格式见 SUPPORTED_EXTS；图片型（cbz/cbr/djvu）与专有格式（caj 等）
会抛出 Unsupported，由上层显示成人话，而不是静默失败。
"""
import io
import os
import re
import struct
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

# ---------------------------------------------------------------- 公共工具

SUPPORTED_EXTS = (
    ".txt", ".md", ".markdown", ".rst", ".org",
    ".docx", ".pdf",
    ".epub", ".kepub", ".mobi", ".azw", ".azw3",
    ".fb2", ".fbz",
    ".html", ".htm", ".xhtml", ".odt", ".rtf",
)
CONVERTIBLE = (".doc", ".lit", ".chm", ".pdb", ".prc")
IMAGE_ONLY = (".cbz", ".cbr", ".djvu", ".djv", ".pdfimg")

HEAD_END = "。！？，、；：…—·\"”]】"
CHAPTER_RE = re.compile(
    r"^\s*(第\s*[0-9零一二三四五六七八九十百千两〇]{1,8}\s*[章回节卷部篇]"
    r"|(?:chapter|part|section)\s+[0-9ivxlcdm]+"
    r"|序章|楔子|引子|尾声|终章|后记|附录|番外)",
    re.I)
PROSE_START = "，。；！？…—）】」』"


class Unsupported(Exception):
    """这个格式读不了 —— 消息直接给用户看。"""


DEBUG_LAST = {}


def _local(tag):
    return tag.split("}")[-1] if isinstance(tag, str) else ""


def _clean(text):
    t = text or ""
    # 先去掉行首尾空白，再把「被换行拆开的中日韩文字」接回去，
    # 行内本来就有的空格（如「第一章 开端」）保留
    t = re.sub(r"[ \t\r\f\v]*\n\s*", "\n", t)
    t = re.sub(r"(?<=[\u3000-\u9fff\uff00-\uffef])\n+(?=[\u3000-\u9fff\uff00-\uffef])", "", t)
    t = t.replace("\n", " ")
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


def decode_bytes(raw, hint=""):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def title_from_name(path):
    s = os.path.splitext(os.path.basename(path))[0]
    s = s.replace("《", "").replace("》", "")
    s = re.sub(r"(作者|著者)\s*[:：].*$", "", s)
    s = re.sub(r"[\(（][^)）]{0,20}[\)）]\s*$", "", s)
    return s.strip() or os.path.basename(path)


# ---------------------------------------------------------------- 组装

def build_book(path, kind, chapters, title="", subtitle="", meta="", intro=None):
    """把各解析器吐出的「章节草稿」编号并组装成统一结构。

    chapters: [{"title": str, "vol": str, "blocks": [{"t","x"}]}]
    """
    book = {
        "title": title or title_from_name(path),
        "subtitle": subtitle or "",
        "meta": meta or "",
        "name": os.path.basename(path),
        "kind": kind,
        "intro": intro or [],
        "sections": [],
        "chars": 0,
    }
    has_vol = any((c.get("vol") or "").strip() for c in chapters)
    vol_i = 0
    chap_i = 0
    cur_vol = None
    for ch in chapters:
        blocks = [b for b in ch.get("blocks") or [] if (b.get("x") or "").strip()]
        if not blocks and not (ch.get("title") or "").strip():
            continue
        vol = (ch.get("vol") or "").strip()
        if has_vol:
            if vol and vol != cur_vol:
                vol_i += 1
                chap_i = 0
                cur_vol = vol
            elif not vol and cur_vol:
                pass
            chap_i += 1
            num = "%d.%d" % (vol_i, chap_i) if vol_i else str(chap_i)
        else:
            chap_i += 1
            num = str(chap_i)
        book["sections"].append({
            "num": num,
            "title": (ch.get("title") or "").strip() or ("第 %s 节" % num),
            "vol": vol,
            "blocks": blocks,
        })
        book["chars"] += sum(len(b["x"]) for b in blocks)

    if not book["sections"]:
        book["sections"].append({"num": "1", "title": "全文", "vol": "",
                                 "blocks": book["intro"] or [{"t": "p", "x": "（这个文件里没有可读的文本）"}]})
        book["intro"] = []
    return book


def split_by_headings(lines, allow_soft=True):
    """把纯文本行切成章节：先认「第X章 / Chapter N」，再认手工小标题。"""
    chapters = []
    cur = None
    vol = ""
    for i, raw in enumerate(lines):
        s = _clean(raw)
        if not s:
            continue
        m = CHAPTER_RE.match(s)
        if m and len(s) <= 80:
            rest = s[m.end():].strip()
            if rest and rest[0] in PROSE_START:
                m = None
        if m:
            is_vol = bool(re.search(r"[卷部篇]\s*$", s[:m.end()]) or
                          re.match(r"^第\s*[0-9零一二三四五六七八九十百千两〇]+\s*[卷部篇]", s))
            if is_vol and len(s) <= 30:
                vol = s
                continue
            cur = {"title": s, "vol": vol, "blocks": []}
            chapters.append(cur)
            continue
        if allow_soft and cur is not None and _soft_head(lines, i, raw):
            cur = {"title": s, "vol": vol, "blocks": []}
            chapters.append(cur)
            continue
        if cur is None:
            cur = {"title": "", "vol": vol, "blocks": []}
            chapters.append(cur)
        cur["blocks"].append({"t": "p", "x": s})
    return chapters


def _soft_head(lines, i, raw):
    if raw[:1] in ("\u3000", " ", "\t"):
        return False
    s = raw.strip()
    if not s or len(s) > 26 or any(c in s for c in HEAD_END):
        return False
    if s[-1] in ".!?;,:：":
        return False
    prev_blank = (i == 0) or not lines[i - 1].strip()
    if not prev_blank:
        return False
    # 找下一行有内容的，必须缩进（说明上一行是标题，不是正文末行）
    for j in range(i + 1, min(i + 4, len(lines))):
        nxt = lines[j]
        if not nxt.strip():
            continue
        return nxt[:1] in ("\u3000", " ", "\t")
    return False


# ---------------------------------------------------------------- HTML

_SKIP_TAGS = {"script", "style", "head", "nav", "svg", "math", "template"}
_BLOCK_TAGS = {"p", "div", "br", "li", "tr", "td", "th", "blockquote", "section",
               "article", "pre", "dd", "dt", "figcaption", "hr", "center", "main"}
_HEAD_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


class _HTMLBlocks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.buf = []
        self.skip = 0
        self.head = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self.skip += 1
        elif tag in _HEAD_TAGS:
            self.flush()
            self.head = _HEAD_TAGS[tag]
        elif tag in _BLOCK_TAGS:
            self.flush()

    def handle_startendtag(self, tag, attrs):
        if tag.lower() in _BLOCK_TAGS:
            self.flush()

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag in _HEAD_TAGS:
            self.flush()
            self.head = 0
        elif tag in _BLOCK_TAGS:
            self.flush()

    def handle_data(self, data):
        if self.skip:
            return
        self.buf.append(data)

    def flush(self):
        text = _clean("".join(self.buf))
        self.buf = []
        if not text:
            return
        self.blocks.append(("h2" if self.head else "p", text))

    def close(self):
        super().close()
        self.flush()


def html_blocks(html_text):
    p = _HTMLBlocks()
    try:
        p.feed(html_text)
        p.close()
    except Exception:
        pass
    return p.blocks


def blocks_to_chapters(blocks, max_title_len=80):
    """把 (kind, text) 块按 h2 切成章节；没有标题就整篇一章。"""
    chapters = []
    cur = {"title": "", "vol": "", "blocks": []}
    for kind, text in blocks:
        if kind == "h2" and len(text) <= max_title_len:
            if cur["blocks"] or cur["title"]:
                chapters.append(cur)
            cur = {"title": text, "vol": "", "blocks": []}
            continue
        cur["blocks"].append({"t": "p", "x": text})
    if cur["blocks"] or cur["title"]:
        chapters.append(cur)
    return chapters


# ---------------------------------------------------------------- EPUB

def _read_zip_text(z, name):
    try:
        return decode_bytes(z.read(name))
    except KeyError:
        return ""


def _opf_meta(root):
    title = creator = publisher = date = ""
    for el in root.iter():
        if _local(el.tag) != "metadata":
            continue
        for child in el:
            name = _local(child.tag)
            val = _clean("".join(child.itertext()))
            if name == "title" and not title:
                title = val
            elif name == "creator" and not creator:
                creator = val
            elif name == "publisher" and not publisher:
                publisher = val
            elif name == "date" and not date:
                date = val
    return title, creator, publisher, date


def _ncx_toc(xml_text):
    """返回 {文件名: (标题, 顶层卷标题)}，以及顶层顺序。"""
    out = {}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    navmap = None
    for el in root.iter():
        if _local(el.tag) == "navMap":
            navmap = el
            break
    if navmap is None:
        return out

    def walk(node, top_title):
        for point in node:
            if _local(point.tag) != "navPoint":
                continue
            label = ""
            src = ""
            for c in point.iter():
                ln = _local(c.tag)
                if ln == "text" and not label:
                    label = _clean("".join(c.itertext()))
                elif ln == "content" and not src:
                    src = c.get("src") or ""
            href = src.split("#")[0]
            # 先走子节点：同一个 href 时，细的章标题盖过卷标题
            walk(point, top_title or label)
            if href and label:
                out.setdefault(href, (label, top_title))

    walk(navmap, "")
    return out


def _nav_toc(html_text):
    """EPUB3 nav.xhtml → {href: (标题, 顶层卷标题)}"""
    out = {}
    try:
        root = ET.fromstring(html_text)
    except ET.ParseError:
        # 不是合法 XML 就当普通 HTML 处理
        return out

    def walk(node, top_title):
        for li in node:
            if _local(li.tag) != "li":
                # nav 里可能先套一层 <ol>，或者有 <h1> 之类的标题
                if _local(li.tag) == "ol":
                    walk(li, top_title)
                continue
            a = None
            sub = None
            for c in li:
                if _local(c.tag) == "a" and a is None:
                    a = c
                elif _local(c.tag) == "ol" and sub is None:
                    sub = c
            label = _clean("".join(a.itertext())) if a is not None else ""
            href = (a.get("href") or "").split("#")[0] if a is not None else ""
            # 先走子节点：同一个 href 时，更细的章标题要盖过卷标题
            if sub is not None:
                walk(sub, top_title or label)
            if href and label:
                out.setdefault(href, (label, top_title))

    for el in root.iter():
        if _local(el.tag) == "nav":
            for child in el:
                if _local(child.tag) == "ol":
                    walk(child, "")
    return out


def parse_epub(path):
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise Unsupported("这个 epub 不是有效的 zip 包，可能文件损坏。")

    with z:
        names = z.namelist()
        opf_path = ""
        container = _read_zip_text(z, "META-INF/container.xml")
        if container:
            try:
                root = ET.fromstring(container)
                for el in root.iter():
                    if _local(el.tag) == "rootfile" and el.get("full-path"):
                        opf_path = el.get("full-path")
                        break
            except ET.ParseError:
                pass
        if not opf_path:
            cands = [n for n in names if n.lower().endswith(".opf")]
            if not cands:
                raise Unsupported("epub 里找不到 OPF 清单文件。")
            opf_path = cands[0]

        base = os.path.dirname(opf_path)
        opf_text = _read_zip_text(z, opf_path)
        try:
            opf = ET.fromstring(opf_text)
        except ET.ParseError:
            raise Unsupported("epub 的 OPF 清单解析失败。")

        title, creator, publisher, date = _opf_meta(opf)
        manifest = {}
        spine = []
        nav_path = ""
        ncx_path = ""
        for el in opf.iter():
            name = _local(el.tag)
            if name == "item":
                iid = el.get("id")
                href = el.get("href") or ""
                media = (el.get("media-type") or "").lower()
                props = (el.get("properties") or "").lower()
                full = os.path.normpath(os.path.join(base, href)).replace("\\", "/")
                manifest[iid] = (full, media)
                if "nav" in props:
                    nav_path = full
                if media == "application/x-dtbncx+xml":
                    ncx_path = full
            elif name == "spine":
                for c in el:
                    if _local(c.tag) == "itemref" and c.get("idref"):
                        spine.append(c.get("idref"))

        toc = {}
        if ncx_path and ncx_path in names:
            toc = _ncx_toc(_read_zip_text(z, ncx_path))
        if not toc and nav_path and nav_path in names:
            toc = _nav_toc(_read_zip_text(z, nav_path))

        chapters = []
        for iid in spine:
            full, media = manifest.get(iid, ("", ""))
            if not full or full not in names:
                continue
            if "html" not in media and not full.lower().endswith((".html", ".htm", ".xhtml", ".xml")):
                continue
            blocks = html_blocks(_read_zip_text(z, full))
            if not blocks:
                continue
            key = full
            title_hit = toc.get(key) or toc.get(os.path.basename(full))
            if not title_hit:
                # 文件名带 hash 的、或者 toc 用相对路径的，按 basename 再找一次
                for k, v in toc.items():
                    if os.path.basename(k) == os.path.basename(full):
                        title_hit = v
                        break
            if title_hit:
                chap_title, vol = title_hit
            else:
                chap_title, vol = "", ""
                for kind, text in blocks:
                    if kind == "h2":
                        chap_title = text
                        break
            # 一个 spine 文件里常常塞了好几章（Gutenberg 那种按大块切分的 epub），
            # 再按「CHAPTER XI.」「第X章」这类标题把它拆开
            chapters.extend(_epub_split(blocks, chap_title, vol))

    if not chapters:
        raise Unsupported("epub 里没读到正文（可能全是图片）。")
    meta = "　".join(x for x in [creator and ("作者：" + creator), publisher, date] if x)
    return build_book(path, "epub", chapters, title=title, meta=meta)


def _epub_split(blocks, nav_title, vol):
    """把单个 XHTML 文档按章标题拆成若干章；没有章标题就整块一章。"""
    chunks = []
    cur = {"title": "", "blocks": []}
    for kind, text in blocks:
        if kind == "h2" and len(text) <= 80 and CHAPTER_RE.match(text):
            if cur["blocks"] or cur["title"]:
                chunks.append(cur)
            cur = {"title": text, "blocks": []}
            continue
        cur["blocks"].append({"t": kind, "x": text})
    if cur["blocks"] or cur["title"]:
        chunks.append(cur)
    if not chunks:
        return []

    if not chunks[0]["title"]:
        chunks[0]["title"] = nav_title or ""
    for c in chunks:
        c["vol"] = vol
        # 正文第一块若是标题本身，去掉
        if c["blocks"] and c["blocks"][0]["x"] == c["title"]:
            c["blocks"] = c["blocks"][1:]
    return chunks


# ---------------------------------------------------------------- FB2

def _fb2_text(el):
    parts = []
    for node in el.iter():
        if _local(node.tag) in ("p", "v", "subtitle", "empty-line"):
            t = _clean("".join(node.itertext()))
            if t:
                parts.append(t)
    return parts


def _fb2_walk(section, vol, out):
    title = ""
    for c in section:
        if _local(c.tag) == "title":
            title = _clean(" ".join("".join(p.itertext()) for p in c if _local(p.tag) == "p"))
            break
    paras = []
    for c in section:
        if _local(c.tag) == "p":
            t = _clean("".join(c.itertext()))
            if t:
                paras.append(t)
        elif _local(c.tag) == "subtitle":
            t = _clean("".join(c.itertext()))
            if t:
                paras.append(t)
    if title or paras:
        out.append({"title": title, "vol": vol,
                    "blocks": [{"t": "p", "x": x} for x in paras]})
    for c in section:
        if _local(c.tag) == "section":
            _fb2_walk(c, vol, out)


def parse_fb2(path):
    data = open(path, "rb").read()
    if path.lower().endswith(".fbz"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                inner = [n for n in z.namelist() if n.lower().endswith(".fb2")]
                if not inner:
                    raise Unsupported("这个 fbz 里没有 .fb2 文件。")
                data = z.read(inner[0])
        except zipfile.BadZipFile:
            raise Unsupported("fbz 文件损坏。")

    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise Unsupported("fb2 不是合法 XML：%s" % e)

    title = creator = ""
    for el in root.iter():
        if _local(el.tag) == "title-info":
            for c in el:
                if _local(c.tag) == "book-title" and not title:
                    title = _clean("".join(c.itertext()))
                elif _local(c.tag) == "author" and not creator:
                    bits = [_clean("".join(x.itertext())) for x in c
                            if _local(x.tag) in ("first-name", "middle-name", "last-name", "nickname")]
                    creator = " ".join(b for b in bits if b)
            break

    chapters = []
    for body in root:
        if _local(body.tag) != "body":
            continue
        for section in body:
            if _local(section.tag) == "section":
                _fb2_walk(section, "", chapters)
    if not chapters:
        raise Unsupported("fb2 里没读到正文。")
    return build_book(path, "fb2", chapters, title=title,
                      meta=("作者：" + creator) if creator else "")


# ---------------------------------------------------------------- ODT

def parse_odt(path):
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise Unsupported("这个 odt 不是有效的 zip 包。")
    with z:
        content = _read_zip_text(z, "content.xml")
        meta_xml = _read_zip_text(z, "meta.xml")
    if not content:
        raise Unsupported("odt 里没有 content.xml。")

    title = ""
    if meta_xml:
        try:
            mroot = ET.fromstring(meta_xml)
            for el in mroot.iter():
                if _local(el.tag) == "title" and not title:
                    title = _clean("".join(el.itertext()))
        except ET.ParseError:
            pass

    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise Unsupported("odt 的 content.xml 解析失败：%s" % e)

    body = None
    for el in root.iter():
        if _local(el.tag) == "text":
            body = el
            break
    if body is None:
        raise Unsupported("odt 里没有正文。")

    chapters = []
    cur = {"title": "", "vol": "", "blocks": []}
    for el in body.iter():
        name = _local(el.tag)
        if name == "h":
            text = _clean("".join(el.itertext()))
            if not text:
                continue
            level = el.get("{urn:oasis:names:tc:opendocument:xmlns:text:1.0}outline-level") or "1"
            try:
                level = int(level)
            except ValueError:
                level = 1
            if level <= 1:
                if cur["blocks"] or cur["title"]:
                    chapters.append(cur)
                cur = {"title": text, "vol": "", "blocks": []}
            else:
                cur["blocks"].append({"t": "h2", "x": text})
        elif name == "p":
            text = _clean("".join(el.itertext()))
            if text:
                cur["blocks"].append({"t": "p", "x": text})
    if cur["blocks"] or cur["title"]:
        chapters.append(cur)
    if not chapters:
        raise Unsupported("odt 里没读到文字。")
    return build_book(path, "odt", chapters, title=title)


# ---------------------------------------------------------------- RTF

_RTF_DEST_SKIP = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
                  "header", "footer", "footnote", "annotation", "listtable",
                  "listoverridetable", "rsidtbl", "generator", "themedata",
                  "colorschememapping", "latentstyles", "datastore", "xmlnstbl"}


def parse_rtf(path):
    raw = open(path, "rb").read()
    text = raw.decode("latin-1", "replace")

    # 代码页：\ansicpg936 → gb18030
    cp = "cp1252"
    m = re.search(r"\\ansicpg(\d+)", text)
    if m:
        cp = {"936": "gb18030", "950": "big5", "65001": "utf-8",
              "1252": "cp1252", "1251": "cp1251", "932": "cp932"}.get(m.group(1), "cp1252")

    out = []
    i = 0
    n = len(text)
    depth_skip = 0
    pending_skip_dest = False
    while i < n:
        ch = text[i]
        if ch == "{":
            # 看这个组是不是要整组丢掉（字体表、图片之类）
            m2 = re.match(r"\{\\\*?\\?([a-zA-Z]+)", text[i:i + 40])
            if m2 and m2.group(1) in _RTF_DEST_SKIP:
                depth_skip += 1
                pending_skip_dest = True
            elif depth_skip:
                depth_skip += 1
            i += 1
            continue
        if ch == "}":
            if depth_skip:
                depth_skip -= 1
            i += 1
            continue
        if depth_skip:
            i += 1
            continue
        if ch == "\\":
            m2 = re.match(r"\\([a-zA-Z]+)(-?\d+)? ?", text[i:])
            if m2:
                word, arg = m2.group(1), m2.group(2)
                i += m2.end()
                if word == "par" or word == "line":
                    out.append("\n")
                elif word == "tab":
                    out.append(" ")
                elif word == "u" and arg is not None:
                    code = int(arg)
                    if code < 0:
                        code += 65536
                    out.append(chr(code))
                    # \uN 后面通常跟一个替代字符，跳过
                    if i < n and text[i] == "?":
                        i += 1
                continue
            m2 = re.match(r"\\'([0-9a-fA-F]{2})", text[i:])
            if m2:
                out.append(bytes([int(m2.group(1), 16)]).decode(cp, "replace"))
                i += m2.end()
                continue
            i += 2
            continue
        if ch in "\r\n":
            out.append("\n")
            i += 1
            continue
        out.append(ch)
        i += 1

    plain = "".join(out)
    # 代码页解码后中文可能是乱码，再试一次整体重解
    if "\ufffd" in plain:
        plain = "".join(out).encode("latin-1", "replace").decode("gb18030", "replace")
    DEBUG_LAST["rtf"] = plain
    lines = [ln for ln in plain.split("\n")]
    chapters = split_by_headings(lines)
    if not chapters:
        raise Unsupported("rtf 里没读到文字。")
    return build_book(path, "rtf", chapters)


# ---------------------------------------------------------------- HTML 单文件

def parse_html(path):
    html_text = decode_bytes(open(path, "rb").read())
    blocks = html_blocks(html_text)
    if not blocks:
        raise Unsupported("这个 html 里没有正文（可能只有脚本/图片）。")
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.I | re.S)
    if m:
        title = _clean(re.sub(r"<[^>]+>", "", m.group(1)))
    chapters = blocks_to_chapters(blocks)
    return build_book(path, "html", chapters, title=title)


# ---------------------------------------------------------------- MOBI / AZW3

def _palmdoc_decompress(data):
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        b = data[i]
        i += 1
        if 1 <= b <= 8:
            out += data[i:i + b]
            i += b
        elif b < 0x80:
            out.append(b)
        elif b >= 0xC0:
            out.append(0x20)
            out.append(b ^ 0x80)
        else:
            if i >= n:
                break
            b2 = data[i]
            i += 1
            pair = (b << 8) | b2
            distance = (pair >> 3) & 0x7FF
            length = (pair & 7) + 3
            if distance == 0 or distance > len(out):
                continue
            start = len(out) - distance
            for k in range(length):
                out.append(out[start + k] if start + k < len(out) else 0x20)
    return bytes(out)


def parse_mobi(path):
    data = open(path, "rb").read()
    if len(data) < 78:
        raise Unsupported("mobi 文件太小，读不了。")
    num_records = struct.unpack(">H", data[76:78])[0]
    if num_records <= 0 or num_records > 100000:
        raise Unsupported("mobi 的 PDB 头不对。")
    rec_offsets = []
    pos = 78
    for _ in range(num_records):
        if pos + 8 > len(data):
            break
        off = struct.unpack(">I", data[pos:pos + 4])[0]
        rec_offsets.append(off)
        pos += 8
    if len(rec_offsets) < 2:
        raise Unsupported("mobi 里没有文本记录。")
    rec_offsets.append(len(data))

    rec0 = data[rec_offsets[0]:rec_offsets[1]]
    if len(rec0) < 16:
        raise Unsupported("mobi 记录 0 损坏。")
    compression, _, text_length, text_records = struct.unpack(">HHIH", rec0[:10])

    if compression not in (1, 2):
        raise Unsupported("这个 mobi 用的是 HUFF/CDIC 压缩，本阅读器暂不支持；"
                          "可以用 Calibre 转成 epub 再拖进来。")

    encoding = 65001
    book_name = ""
    if len(rec0) >= 20 and rec0[16:20] == b"MOBI":
        header_len = struct.unpack(">I", rec0[20:24])[0]
        if len(rec0) >= 28:
            encoding = struct.unpack(">I", rec0[24:28])[0]
        # 完整书名：MOBI 头偏移 84 处是 nameOffset，88 是 nameLength
        # （offset 相对记录 0 的起点，不是相对 MOBI 头）
        if header_len >= 92 and len(rec0) >= 92:
            name_off, name_len = struct.unpack(">II", rec0[84:92])
            if name_off and name_len and name_off + name_len <= len(rec0):
                raw_name = rec0[name_off:name_off + name_len]
                try:
                    book_name = raw_name.decode("utf-8" if encoding == 65001 else "cp1252",
                                                "replace").strip()
                except LookupError:
                    book_name = ""

    chunks = []
    for k in range(1, min(text_records, len(rec_offsets) - 1) + 1):
        rec = data[rec_offsets[k]:rec_offsets[k + 1]]
        if compression == 1:
            chunks.append(rec)
        else:
            chunks.append(_palmdoc_decompress(rec))
    raw = b"".join(chunks)[:text_length]

    try:
        html_text = raw.decode("utf-8" if encoding == 65001 else "cp1252", "replace")
    except LookupError:
        html_text = raw.decode("utf-8", "replace")

    html_text = re.sub(r"(?is)<head.*?</head>", " ", html_text)
    html_text = re.sub(r"(?i)<mbp:pagebreak\s*/?>", "\n@@PAGE@@\n", html_text)
    html_text = re.sub(r"(?i)<(/?)(p|div|br|li|tr|h[1-6])\b[^>]*>", r"\n", html_text)
    text = re.sub(r"<[^>]+>", " ", html_text)
    text = decode_bytes(text.encode("utf-8", "replace")) if False else text
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"'))

    chapters = []
    DEBUG_LAST["mobi"] = text
    for part in text.split("@@PAGE@@"):
        lines = part.split("\n")
        sub = split_by_headings(lines)
        for ch in sub:
            chapters.append(ch)
    if not chapters:
        raise Unsupported("这个 mobi 里没读到正文。")
    return build_book(path, "mobi", chapters, title=book_name)


# ---------------------------------------------------------------- PDF

def _pdf_outline(reader):
    """返回 [(标题, 起始页0基)]，失败返回 []"""
    try:
        outline = reader.outline
    except Exception:
        return []
    out = []

    def walk(items):
        for it in items:
            if isinstance(it, list):
                walk(it)
                continue
            title = getattr(it, "title", None)
            try:
                page = reader.get_destination_page_number(it)
            except Exception:
                continue
            if title and page is not None:
                out.append((_clean(str(title)), page))

    try:
        walk(outline)
    except Exception:
        return []
    return out


def parse_pdf(path):
    try:
        from pypdf import PdfReader
    except ImportError:
        raise Unsupported("没装 pypdf，读不了 pdf：pip install pypdf")

    try:
        reader = PdfReader(path)
    except Exception as e:
        raise Unsupported("pdf 打不开：%s" % e)

    pages = []
    for p in reader.pages:
        try:
            pages.append(p.extract_text() or "")
        except Exception:
            pages.append("")
    if not any(t.strip() for t in pages):
        raise Unsupported("这个 pdf 没有文本层（扫描件），需要先 OCR。")

    meta_title = ""
    try:
        info = reader.metadata or {}
        meta_title = _clean(str(info.get("/Title") or ""))
    except Exception:
        pass

    outline = _pdf_outline(reader)
    chapters = []
    if len(outline) >= 2:
        for k, (title, start) in enumerate(outline):
            end = outline[k + 1][1] if k + 1 < len(outline) else len(pages)
            if end <= start:
                continue
            body = "\n".join(pages[start:end])
            lines = body.split("\n")
            chapters.append({"title": title, "vol": "", "blocks": _pdf_blocks(lines)})
    else:
        # 没有书签：按行找章节标题；找不到就按 8 页一组
        all_lines = []
        for txt in pages:
            all_lines.extend(txt.split("\n"))
        heads = []
        for idx, ln in enumerate(all_lines):
            s = _clean(ln)
            if not s or len(s) > 60:
                continue
            if CHAPTER_RE.match(s):
                if heads and heads[-1][1] == s:
                    continue
                heads.append((idx, s))
        if len(heads) >= 2:
            if heads[0][0] > 0:
                heads.insert(0, (0, "开头"))
            for k, (idx, title) in enumerate(heads):
                end = heads[k + 1][0] if k + 1 < len(heads) else len(all_lines)
                body = all_lines[idx + 1:end]
                chapters.append({"title": title, "vol": "",
                                 "blocks": _pdf_blocks(body)})
        else:
            step = 8
            for start in range(0, len(pages), step):
                end = min(start + step, len(pages))
                body = "\n".join(pages[start:end])
                title = "第 %d 页" % (start + 1) if end - start == 1 else "第 %d–%d 页" % (start + 1, end)
                chapters.append({"title": title, "vol": "", "blocks": _pdf_blocks(body.split("\n"))})

    if not chapters:
        raise Unsupported("pdf 里没读到文字。")
    return build_book(path, "pdf", chapters, title=meta_title)


def _pdf_blocks(lines):
    blocks = []
    buf = []
    for ln in lines:
        s = _clean(ln)
        if not s:
            if buf:
                blocks.append({"t": "p", "x": _clean(" ".join(buf))})
                buf = []
            continue
        buf.append(s)
        if len(" ".join(buf)) > 400:
            blocks.append({"t": "p", "x": _clean(" ".join(buf))})
            buf = []
    if buf:
        blocks.append({"t": "p", "x": _clean(" ".join(buf))})
    return blocks


# ---------------------------------------------------------------- 外部转换（可选）

def _find_converter():
    import shutil
    for name in ("ebook-convert", "ebook-convert.exe"):
        p = shutil.which(name)
        if p:
            return p
    for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
        if base:
            p = os.path.join(base, "Calibre2", "ebook-convert.exe")
            if os.path.isfile(p):
                return p
    return ""


def parse_with_converter(path):
    conv = _find_converter()
    if not conv:
        raise Unsupported("这个格式需要 Calibre 转换：装上 Calibre（带 ebook-convert）后重试，"
                          "或者先自己转成 epub / docx。")
    import subprocess
    import tempfile
    out = os.path.join(tempfile.mkdtemp(prefix="pawread-"), "out.txt")
    try:
        subprocess.run([conv, path, out], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    except Exception as e:
        raise Unsupported("Calibre 转换失败：%s" % e)
    text = decode_bytes(open(out, "rb").read())
    chapters = split_by_headings(text.split("\n"))
    if not chapters:
        raise Unsupported("转换后没读到文字。")
    return build_book(path, os.path.splitext(path)[1].lstrip(".").lower(), chapters)


# ---------------------------------------------------------------- 入口

def parse(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".epub" or ext == ".kepub":
        return parse_epub(path)
    if ext in (".fb2", ".fbz"):
        return parse_fb2(path)
    if ext == ".odt":
        return parse_odt(path)
    if ext == ".rtf":
        return parse_rtf(path)
    if ext in (".html", ".htm", ".xhtml"):
        return parse_html(path)
    if ext in (".mobi", ".azw", ".azw3", ".prc", ".pdb"):
        return parse_mobi(path)
    if ext == ".pdf":
        return parse_pdf(path)
    if ext in CONVERTIBLE:
        return parse_with_converter(path)
    if ext in IMAGE_ONLY:
        raise Unsupported("这是图片型文件（漫画 / 扫描），没有文本层，读不了字；"
                          "要读的话先 OCR 或转成 epub。")
    raise Unsupported("不支持的格式：%s" % (ext or "（无扩展名）"))
