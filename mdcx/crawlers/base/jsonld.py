import json
import re
from datetime import date

from parsel import Selector

from mdcx.number import numbers_match, split_number

from .types import CralwerException


def product_code(number: str, width: int) -> str:
    """仅调整流水号的补零宽度，保留 T38 等前缀和分版后缀。"""
    code = number.strip().upper()
    suffix = ""
    if re.search(r"\d[A-Z]$", code):
        code, suffix = code[:-1], code[-1]
    parts = split_number(code)
    if not parts:
        raise CralwerException(f"不支持的番号格式: {number}")
    prefix, digits = parts
    return f"{prefix}-{digits.lstrip('0').zfill(width)}{suffix}"


def read_work(html: Selector, kind: str, number: str) -> dict:
    """从 JSON-LD 中选出与请求番号一致的作品，跳过页面导航等其他对象。"""
    identifiers = []
    for raw in html.css('script[type="application/ld+json"]::text').getall():
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            graph = node.get("@graph")
            for item in graph if isinstance(graph, list) else [node]:
                if not isinstance(item, dict) or item.get("@type") != kind:
                    continue
                code = item.get("identifier")
                if not isinstance(code, str) or not code.strip():
                    continue
                if not number or numbers_match(number, code):
                    return item
                identifiers.append(code)
    if identifiers:
        raise CralwerException(f"详情页番号不符，预期 {number}，实际 {', '.join(identifiers)}")
    raise CralwerException(f"未找到带番号的 {kind} 作品数据")


def names(value: object) -> list[str]:
    result = []
    for item in value if isinstance(value, list) else [value]:
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip() not in ("", "—", "-"):
            result.append(name.strip())
    return list(dict.fromkeys(result))


def release_date(value: object) -> str:
    if isinstance(value, str) and (m := re.search(r"(\d{4})[-年](\d{1,2})[-月](\d{1,2})", value)):
        try:
            return date(*map(int, m.groups())).isoformat()
        except ValueError:
            pass
    return ""
