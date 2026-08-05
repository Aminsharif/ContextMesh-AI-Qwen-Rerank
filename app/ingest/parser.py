import re
from typing import Generator

from bs4 import BeautifulSoup, Doctype, NavigableString, Tag


def _normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def _clean_markdown_artifacts(text: str) -> str:
    cleaned = re.sub(r"!\[[^\]]*]\([^)]*\)", "", text)
    cleaned = re.sub(r"\[(.*?)\]\(#.*?\)", r"\1", cleaned)
    cleaned = re.sub(r"\[\s*]\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"(?m)^\s{0,3}#{1,6}\s*$", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def langchain_docs_extractor(soup: BeautifulSoup | str) -> str:
    if isinstance(soup, str):
        soup = BeautifulSoup(soup, "lxml")
    escape_tags = ["nav", "footer", "aside", "script", "style"]
    [tag.decompose() for tag in soup.find_all(escape_tags)]

    def get_text(tag: Tag) -> Generator[str, None, None]:
        for child in tag.children:
            if isinstance(child, Doctype):
                continue

            if isinstance(child, NavigableString):
                yield child
            elif isinstance(child, Tag):
                if child.name in ["h1", "h2", "h3", "h4", "h5", "h6"]:
                    heading = _normalize_whitespace(child.get_text(" ", strip=True))
                    if heading:
                        level = int(child.name[1])
                        yield f"{'#' * level} {heading}\n\n"
                elif child.name == "a":
                    href = str(child.get("href") or "").strip()
                    text = _normalize_whitespace(child.get_text(" ", strip=True))
                    if not text:
                        continue
                    if href.startswith("#"):
                        yield text
                        continue
                    yield text
                elif child.name == "img":
                    alt = _normalize_whitespace(str(child.get("alt") or ""))
                    if alt:
                        yield alt
                elif child.name in ["strong", "b"]:
                    yield f"**{child.get_text(strip=False)}**"
                elif child.name in ["em", "i"]:
                    yield f"_{child.get_text(strip=False)}_"
                elif child.name == "br":
                    yield "\n"
                elif child.name == "code":
                    parent = child.find_parent()
                    if parent is not None and parent.name == "pre":
                        classes = parent.attrs.get("class", "")

                        language = next(
                            filter(lambda x: re.match(r"language-\w+", x), classes),
                            None,
                        )
                        if language is None:
                            language = ""
                        else:
                            language = language.split("-")[1]

                        lines: list[str] = []
                        for span in child.find_all("span", class_="token-line"):
                            line_content = "".join(
                                token.get_text() for token in span.find_all("span")
                            )
                            lines.append(line_content)

                        code_content = "\n".join(lines)
                        yield f"```{language}\n{code_content}\n```\n\n"
                    else:
                        yield f"`{child.get_text(strip=False)}`"

                elif child.name == "p":
                    yield from get_text(child)
                    yield "\n\n"
                elif child.name == "ul":
                    for li in child.find_all("li", recursive=False):
                        yield "- "
                        yield from get_text(li)
                        yield "\n\n"
                elif child.name == "ol":
                    for i, li in enumerate(child.find_all("li", recursive=False)):
                        yield f"{i + 1}. "
                        yield from get_text(li)
                        yield "\n\n"
                elif child.name == "div" and "tabs-container" in child.attrs.get(
                    "class", [""]
                ):
                    tabs = child.find_all("li", {"role": "tab"})
                    tab_panels = child.find_all("div", {"role": "tabpanel"})
                    for tab, tab_panel in zip(tabs, tab_panels):
                        tab_name = tab.get_text(strip=True)
                        yield f"{tab_name}\n"
                        yield from get_text(tab_panel)
                elif child.name == "table":
                    thead = child.find("thead")
                    header_exists = isinstance(thead, Tag)
                    if header_exists:
                        headers = thead.find_all("th")
                        if headers:
                            yield "| "
                            yield " | ".join(header.get_text() for header in headers)
                            yield " |\n"
                            yield "| "
                            yield " | ".join("----" for _ in headers)
                            yield " |\n"

                    tbody = child.find("tbody")
                    tbody_exists = isinstance(tbody, Tag)
                    if tbody_exists:
                        for row in tbody.find_all("tr"):
                            yield "| "
                            yield " | ".join(
                                cell.get_text(strip=True) for cell in row.find_all("td")
                            )
                            yield " |\n"

                    yield "\n\n"
                elif child.name in ["button"]:
                    continue
                else:
                    yield from get_text(child)

    joined = "".join(get_text(soup))
    joined = re.sub(r"\n\n+", "\n\n", joined).strip()
    return _clean_markdown_artifacts(joined)
