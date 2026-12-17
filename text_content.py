"""Convert external descriptions and model replies into displayable plain text."""
from html.parser import HTMLParser
import re


class PostingText(HTMLParser):
    BLOCKS = {"p", "div", "section", "article", "ul", "ol", "blockquote"}
    HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    HIDDEN = {"script", "style", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = None

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        if tag in self.HIDDEN:
            self.skip = tag
        elif tag in self.HEADINGS:
            self.parts.append("\n\n## ")
        elif tag == "li":
            self.parts.append("\n• ")
        elif tag == "br":
            self.parts.append("\n")
        elif tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip:
                self.skip = None
            return
        if tag in self.BLOCKS or tag in self.HEADINGS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(re.sub(r"\s+", " ", data))


def posting_text(html, plain):
    if html:
        parser = PostingText()
        parser.feed(html)
        parser.close()
        text = "".join(parser.parts)
        text = "\n".join(line.strip() for line in text.splitlines())
        if text.strip():
            return re.sub(r"\n{3,}", "\n\n", text).strip()
    return str(plain or "").strip()


def model_text(value):
    value = value.strip()
    value = re.sub(r"^\x60{3}(?:text|markdown|md)?\s*|\s*\x60{3}$", "", value, flags=re.I)
    return re.sub(r"(\*\*|__)(\S.*?)(\1)", r"\2", value)


def description_blocks(value):
    """Give the template paragraphs, section titles and lists, never HTML."""
    blocks = []
    for line in value.splitlines():
        line = line.strip()
        if not line:
            if blocks and blocks[-1][0] == "list":
                blocks.append(("space", ""))
        elif line.startswith("## "):
            blocks.append(("heading", line[3:].strip()))
        elif re.match(r"^(?:[•*-]|\d+[.)])\s+", line):
            item = re.sub(r"^(?:[•*-]|\d+[.)])\s+", "", line)
            if blocks and blocks[-1][0] == "list":
                blocks[-1][1].append(item)
            else:
                blocks.append(("list", [item]))
        elif len(line) <= 420:
            blocks.append(("paragraph", line))
        else:
            paragraph = []
            length = 0
            for sentence in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÜÑ])", line):
                if paragraph and length + len(sentence) > 420:
                    blocks.append(("paragraph", " ".join(paragraph)))
                    paragraph, length = [], 0
                paragraph.append(sentence)
                length += len(sentence) + 1
            blocks.append(("paragraph", " ".join(paragraph)))
    return [block for block in blocks if block[0] != "space"]
