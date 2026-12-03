#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""艺人索引辅助：多艺人拆分 + 别名归并 + 首字索引字母。

索引规则（与站点一致）：
    · 拉丁字母开头 → 该字母（徐嘉良 → X）
    · 汉字开头     → 首字拼音首字母（徐嘉良 → X，谭旋 → T）
    · 韩文 / 片假名 / 数字等无法用字母识别的 → #

归并规则：
    · 繁简同名的艺人合并，保留简体写法
    · 带括号的别名统一写成「艺人名（别名）」
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

_PINYIN_TABLE: dict[str, str] = {}
_TABLE_PATH = Path(__file__).resolve().parent / "pinyin_initials.json"
if _TABLE_PATH.exists():
    try:
        _PINYIN_TABLE = json.loads(_TABLE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        _PINYIN_TABLE = {}

_T2S_TABLE: dict[str, str] = {}
_T2S_PATH = Path(__file__).resolve().parent / "t2s_map.json"
if _T2S_PATH.exists():
    try:
        _T2S_TABLE = json.loads(_T2S_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        _T2S_TABLE = {}

# 不可见字符（零宽空格、左右标记等）
INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
# 结尾的括号别名，如 '下村阳子（Yoko Shimomura）'
ALIAS_RE = re.compile(r"\s*[（(]\s*([^（()（）]{1,48})\s*[)）]\s*$")


def to_simplified(text: str) -> str:
    """繁体转简体（仅映射表覆盖的汉字）。"""
    if not text:
        return ""
    return "".join(_T2S_TABLE.get(c, c) for c in text)


def split_alias(name: str) -> tuple[str, str]:
    """'下村阳子（Yoko Shimomura）' → ('下村阳子', 'Yoko Shimomura')。"""
    s = (name or "").strip()
    m = ALIAS_RE.search(s)
    if not m:
        return s, ""
    base = s[: m.start()].strip()
    alias = m.group(1).strip()
    if not base:
        return s, ""
    return base, alias


def canonical_artist(name: str) -> str:
    """单个艺人名的规范写法：简体 + 「（别名）」。"""
    base, alias = split_alias(name)
    simple_base = to_simplified(base)
    simple_alias = to_simplified(alias)
    if alias and simple_alias.lower() != simple_base.lower():
        return f"{simple_base}（{alias}）"
    return simple_base


def artist_group_key(name: str) -> str:
    """归并键：去掉别名后的简体名（忽略大小写）。"""
    base, _ = split_alias(name)
    return to_simplified(base).strip().lower()


def build_artist_canonical(names) -> dict[str, str]:
    """把繁简 / 带别名的同名艺人合并，保留「艺人名（别名）」写法。"""
    groups: dict[str, list[str]] = {}
    for n in names:
        if not n:
            continue
        groups.setdefault(artist_group_key(n), []).append(n)
    mapping: dict[str, str] = {}
    for variants in groups.values():
        with_alias = [v for v in variants if split_alias(v)[1]]
        pick = min(with_alias, key=len) if with_alias else min(variants, key=len)
        display = canonical_artist(pick)
        for v in variants:
            mapping[v] = display
    return mapping


def clean_artist_name(name: str) -> str:
    """去掉前导 '#'、空白与不可见字符。"""
    s = INVISIBLE_RE.sub("", (name or "").strip())
    s = s.lstrip("#").strip()
    return s


def is_cjk_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x4E00 <= cp <= 0x9FFF
        or 0x3400 <= cp <= 0x4DBF
        or 0xF900 <= cp <= 0xFAFF
        or 0x3040 <= cp <= 0x30FF  # 日文假名
        or 0xAC00 <= cp <= 0xD7AF  # 韩文
    )


def _first_letter(text: str) -> str:
    s = clean_artist_name(text)
    if not s:
        return "#"
    ch = s[0]
    # 拉丁字母（带音标先折算）
    folded = "".join(
        c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c)
    )
    if folded.isascii() and folded.isalpha():
        return folded.upper()
    if ch in _PINYIN_TABLE:
        return _PINYIN_TABLE[ch]
    return "#"


def artist_letter(name: str) -> str:
    """艺人索引字母：中文取首字拼音首字母，纯韩文等归到 #。

    带括号别名时以别名为准：'김준성 (金俊成)' → J，'구자완 (Jawan Koo)' → J；
    别名本身无法字母识别时回退到主名（'曹英沃 (조영욱)' → S）。
    """
    base, alias = split_alias(name)
    if alias and not re.fullmatch(r"[\d\s\.\-/]+", alias):
        letter = _first_letter(alias)
        if letter != "#":
            return letter
    return _first_letter(base)


def _split_amp(chunk: str) -> list[str]:
    """按 '&' 拆分：无空格紧贴，或左侧为中日韩文字时才算多位艺人。"""
    if "&" not in chunk:
        return [chunk.strip()]
    parts = re.split(r"\s*&\s*", chunk)
    if len(parts) == 1:
        return [chunk.strip()]
    out: list[str] = []
    for part in parts:
        part = part.strip()
        if part:
            out.append(part)
    # 判断这次拆分是否合理：原文里 & 紧贴，或左侧以中日韩字符结尾
    idx = chunk.find("&")
    prev_char = chunk[idx - 1] if idx > 0 else ""
    tight = bool(prev_char) and not prev_char.isspace()
    left = chunk[:idx].rstrip()
    cjk_left = bool(left) and is_cjk_char(left[-1])
    if tight or cjk_left:
        return out
    return [chunk.strip()]


def _split_dot(chunk: str) -> list[str]:
    """按 '.' 拆分：避开 'J. Richard' 这类首字母缩写。"""
    if "." not in chunk:
        return [chunk.strip()]
    out: list[str] = []
    buf = ""
    i = 0
    while i < len(chunk):
        ch = chunk[i]
        if ch == ".":
            token = buf.rstrip().split(" ")[-1] if buf.strip() else ""
            # 单字母缩写（'J.' / 'V.'）不拆
            if len(token) == 1 and token.isalpha():
                buf += ch
                i += 1
                continue
            left = buf.strip()
            right = chunk[i + 1:]
            if left and right.strip():
                out.append(left)
                buf = right
                i = len(chunk)
                continue
        buf += ch
        i += 1
    if buf.strip():
        out.append(buf.strip())
    return [x for x in out if len(x) >= 2] or [chunk.strip()]


def split_artists(value: str) -> list[str]:
    """拆分多艺人字段：/ ; & | 、 , . 均视为分隔符（数字间的逗号除外）。"""
    if not value:
        return []
    seen: set[str] = set()
    result: list[str] = []
    # 逗号只在非数字之间断开（保护 '10,000 Watts of Iron'）
    for chunk in re.split(r"[/;；|、]|,(?!\d)|(?<!\d),", value):
        chunk = chunk.strip()
        if not chunk:
            continue
        for amp in _split_amp(chunk):
            for piece in _split_dot(amp):
                name = clean_artist_name(piece)
                if not name or len(name) < 2:
                    continue
                if name not in seen:
                    seen.add(name)
                    result.append(name)
    return result
