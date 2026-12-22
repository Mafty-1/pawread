# -*- coding: utf-8 -*-
"""生成各格式的测试样本（纯合成内容，不含任何真实书籍），用来验证 formats.py。

    python reader/tools/make_test_files.py     # 输出到 reader/samples/
"""
import io
import os
import struct
import zipfile

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")
os.makedirs(OUT, exist_ok=True)


def w(name, data):
    p = os.path.join(OUT, name)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    print("wrote", name, os.path.getsize(p))


# ---------------------------------------------------------------- epub
VOLS = [
    ("第一卷 出发", ["第一章 清晨", "第二章 站台", "第三章 车厢", "第四章 隧道"]),
    ("第二卷 途中", ["第一章 山口", "第二章 雪线", "第三章 夜宿"]),
    ("第三卷 抵达", ["第一章 城门", "第二章 集市", "第三章 归途"]),
]


def make_epub():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>""")

        items, spine, nav, files = [], [], [], []
        idx = 0
        for vol, chaps in VOLS:
            sub = []
            first_idx = idx + 1
            for chap in chaps:
                idx += 1
                name = "c%d.xhtml" % idx
                items.append('<item id="c%d" href="%s" media-type="application/xhtml+xml"/>' % (idx, name))
                spine.append('<itemref idref="c%d"/>' % idx)
                sub.append('<li><a href="%s">%s</a></li>' % (name, chap))
                body = "".join(
                    "<p>　　这是第 %d 段，用来观察行距与缩进。</p>" % (k + 1) for k in range(4))
                files.append((name, """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>%s</title></head>
<body><h1>%s</h1>%s</body></html>""" % (chap, chap, body)))
            nav.append('<li><a href="c%d.xhtml">%s</a><ol>%s</ol></li>'
                       % (first_idx, vol, "".join(sub)))

        z.writestr("OEBPS/content.opf", """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>长夜将尽</dc:title><dc:creator>示例作者</dc:creator>
    <dc:publisher>示例出版社</dc:publisher><dc:date>2026</dc:date>
    <dc:identifier id="uid">sample-epub</dc:identifier>
  </metadata>
  <manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
  %s</manifest>
  <spine>%s</spine>
</package>""" % ("".join(items), "".join(spine)))
        z.writestr("OEBPS/nav.xhtml", """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>目录</title></head><body><nav epub:type="toc"><ol>%s</ol></nav></body></html>"""
                   % "".join(nav))
        for name, content in files:
            z.writestr("OEBPS/" + name, content)
    w("长夜将尽.epub", buf.getvalue())


# ---------------------------------------------------------------- fb2
def make_fb2():
    xml = """<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">
<description><title-info>
  <book-title>短篇两种</book-title>
  <author><first-name>张</first-name><last-name>三</last-name></author>
</title-info></description>
<body>
  <section><title><p>第一篇 山中来信</p></title>
    <p>信是从山下来的，纸角还带着潮气。</p><p>他读了三遍，才把信折好。</p>
    <section><title><p>附记</p></title><p>这封信后来丢了。</p></section>
  </section>
  <section><title><p>第二篇 河边的下午</p></title><p>河水比昨天浅了一寸。</p></section>
</body></FictionBook>"""
    w("短篇两种.fb2", xml)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("book.fb2", xml)
    w("短篇两种.fbz", buf.getvalue())


# ---------------------------------------------------------------- odt
def make_odt():
    content = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
 xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
<office:body><office:text>
  <text:h text:outline-level="1">一、排版样本</text:h>
  <text:p>这一段用来说明 ODT 的段落读取。</text:p>
  <text:p>第二段。</text:p>
  <text:h text:outline-level="2">小节</text:h>
  <text:p>小标题下面的正文。</text:p>
  <text:h text:outline-level="1">二、再一章</text:h>
  <text:p>最后一章只有一段。</text:p>
</office:text></office:body></office:document-content>"""
    meta = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:dc="http://purl.org/dc/elements/1.1/">
<office:meta><dc:title>排版样本</dc:title></office:meta></office:document-meta>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr("content.xml", content)
        z.writestr("meta.xml", meta)
    w("排版样本.odt", buf.getvalue())


# ---------------------------------------------------------------- rtf
def make_rtf():
    body = (
        r"{\rtf1\ansi\ansicpg936\deff0{\fonttbl{\f0 SimSun;}}\f0\fs24 "
        r"\u31532?\u19968?\u31456?\par \u31532?\u19968?\u27573?\par "
        r"\u31532?\u20108?\u27573?\par }"
    )
    w("便签.rtf", body)


# ---------------------------------------------------------------- html
def make_html():
    html = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>网页文章</title>
<style>body{color:red}</style><script>var x=1;</script></head>
<body><h1>第一章 从网页里剪下来的</h1><p>第一段。</p><p>第二段。</p>
<h1>第二章 还有一章</h1><p>又一段。</p></body></html>"""
    w("网页文章.html", html)


# ---------------------------------------------------------------- pdf
def make_pdf():
    text = [
        "Chapter 1 Beginning",
        "This is the first paragraph of the sample PDF.",
        "It has several lines of plain text.",
        "Chapter 2 Continuation",
        "Another chapter follows here.",
        "End of the sample document.",
    ]
    content = "BT /F1 12 Tf 50 760 Td 16 TL\n"
    for t in text:
        content += "(%s) Tj T*\n" % t.replace("(", "\\(").replace(")", "\\)")
    content += "ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        "<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(("%d 0 obj\n%s\nendobj\n" % (i, body)).encode("latin-1"))
    xref = out.tell()
    out.write(("xref\n0 %d\n" % (len(objs) + 1)).encode())
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(("%010d 00000 n \n" % off).encode())
    out.write(("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
               % (len(objs) + 1, xref)).encode())
    w("白皮书.pdf", out.getvalue())


# ---------------------------------------------------------------- mobi
def palmdoc_compress(data):
    """最小可用的 PalmDOC 压缩：只发字面量，不做回指。"""
    out = bytearray()
    for i in range(0, len(data), 8):
        chunk = data[i:i + 8]
        out.append(len(chunk))
        out += chunk
    return bytes(out)


def make_mobi():
    body = ("<html><head><title>Mobi Sample</title></head><body>"
            "<h1>Chapter 1 Start</h1><p>First paragraph of the mobi sample.</p>"
            "<p>Second paragraph.</p><mbp:pagebreak/>"
            "<h1>Chapter 2 More</h1><p>Another paragraph.</p></body></html>")
    raw = body.encode("utf-8")
    comp = palmdoc_compress(raw)
    recs = [comp[i:i + 4096] for i in range(0, len(comp), 4096)]

    palm = struct.pack(">HHIHHHH", 2, 0, len(raw), len(recs), 4096, 0, 0)
    mobi = b"MOBI" + struct.pack(">I", 232) + struct.pack(">I", 2) + struct.pack(">I", 65001)
    mobi += b"\x00" * (232 - len(mobi))
    all_recs = [palm + mobi] + recs

    header = b"PocketBook" + b"\x00" * 22
    header += struct.pack(">HH", 0, 0) + b"\x00" * 4 + b"\x00" * 4
    header += b"\x00" * 4 + b"\x00" * 4 + b"\x00" * 8
    header += b"BOOK" + b"MOBI"
    header += struct.pack(">I", 0) + struct.pack(">I", 0)
    header += struct.pack(">H", len(all_recs))
    assert len(header) == 78, len(header)

    offset = 78 + 8 * len(all_recs) + 2
    offsets, pos = [], offset
    for r in all_recs:
        offsets.append(pos)
        pos += len(r)
    table = b"".join(struct.pack(">IB", o, 0) + b"\x00\x00\x00" for o in offsets) + b"\x00\x00"
    w("口袋书.mobi", header + table + b"".join(all_recs))


if __name__ == "__main__":
    make_epub()
    make_fb2()
    make_odt()
    make_rtf()
    make_html()
    make_pdf()
    make_mobi()
