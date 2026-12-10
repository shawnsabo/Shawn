"""多模态 AI 考点智能分类与课堂笔记融合插件引擎（支持 OpenAI 兼容多模态与本机 Ollama）"""
from __future__ import annotations

import base64
import dataclasses
import html as html_lib
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from PIL import Image, ImageEnhance, ImageOps

from ..core.exporter import export_questions_to_pdf, pack_to_zip, prefetch_and_inline_images, render_html_to_pdf_bytes
from ..core.formats import (
    _clean_xml_text,
    _col_index_to_letters,
    _docx_bytes_to_text,
    export_questions_to_json,
    html_to_plain_text,
    import_questions_from_file,
    is_choice_question,
    normalize_choice_answer_letters,
    parse_json_questions,
)
from ..core.http_utils import ResilientHttpSession
from ..core.integrity import (
    _render_text_or_html,
    build_export_document_html,
    has_visible_rich_content,
    safe_archive_segment,
    sha256_bytes,
    validate_questions,
)
from ..core.kernels import get_export_dir, load_settings, save_settings
from ..core.models import Option, Question

PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "builtin_local": {
        "label": "内置离线 AI（Qwen3 / Qwen2.5-VL · 免 Key 自动调度）",
        "provider": "openai",
        "base_url": "http://127.0.0.1:11435/v1",
        "model": "qwen3_1.7b",
    },
    "qwen_api": {
        "label": "阿里云百炼 · 通义千问 (qwen-vl-max)",
        "provider": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-vl-max-latest",
    },
    "workbuddy_cli": {
        "label": "腾讯 WorkBuddy / CodeBuddy 本机 CLI（免 Key 直呼）",
        "provider": "cli",
        "base_url": "codebuddy",
        "model": "auto",
    },
    "ollama": {
        "label": "本机 Ollama（离线开源多模态 · qwen2.5vl）",
        "provider": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5vl:7b",
    },
    "workbuddy_api": {
        "label": "腾讯混元 / WorkBuddy 开放接口 (hunyuan-vision)",
        "provider": "openai",
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "model": "hunyuan-vision",
    },
    "deepseek_api": {
        "label": "DeepSeek 官方接口 (deepseek-chat)",
        "provider": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "openai_siliconflow": {
        "label": "硅基流动 SiliconFlow (Qwen2.5-VL-72B)",
        "provider": "openai",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-VL-72B-Instruct",
    },
    "openai_custom": {
        "label": "自定义 OpenAI 兼容多模态服务 (OneAPI / vLLM)",
        "provider": "openai",
        "base_url": "http://127.0.0.1:8000/v1",
        "model": "gpt-4o-mini",
    },
}

WEB_ASSISTANT_PRESETS: dict[str, tuple[str, str]] = {
    "qianwen": ("通义千问（免 API 网页直连）", "https://www.qianwen.com/"),
    "doubao": ("豆包 AI 助手", "https://www.doubao.com/chat/"),
    "yuanbao": ("腾讯元宝 / WorkBuddy 助手", "https://yuanbao.tencent.com/"),
    "kimi": ("Kimi 长文本助手", "https://www.kimi.com/"),
    "deepseek": ("DeepSeek 网页助手", "https://chat.deepseek.com/"),
}

PROMPT_SCENARIO_PRESETS: dict[str, dict[str, str]] = {
    "standard": {
        "label": "🎯 考点精讲 + 配套真题（推荐）",
        "role": "你是一位擅长考前系统梳理的名师",
        "instruction": "按【核心考点】归纳，每个考点先给出直击要点的概念精讲与易错对比，再紧接对应真题编号，形成『讲完就练』闭环。",
    },
    "sprint": {
        "label": "🔥 考前急救冲刺（高频押题 + 口诀）",
        "role": "你是一位擅长考前48小时提分冲刺的金牌名师",
        "instruction": "严格按出题频次从高到低排列考点，每个考点提炼『必背短口诀』+『1分钟速记结论』+『命题人最爱挖的坑』，帮助考前快速抢分。",
    },
    "formula": {
        "label": "🧮 公式推导 & 计算题通解",
        "role": "你是一位擅长理工科计算题拆解的名师",
        "instruction": "重点提炼全部数学/物理/工程公式、每个符号的物理意义与单位换算陷阱，并归纳计算题『标准三步套路』，把涉及公式的真题集中归类。",
    },
    "feynman": {
        "label": "🧠 大白话讲透（零基础费曼版）",
        "role": "你是一位极擅长用生活例子讲懂复杂概念的助教",
        "instruction": "禁止直接堆砌教材黑话！请用最通俗的大白话和生活中的类比把每个考点彻底讲明白，顺带点破『为什么错选某选项』，彻底解决看完答案还是不会的问题。",
    },
}

_PRESET_COMPAT_ALIASES = {
    "openai_qwen": "qwen_api",
    "openai_zhipu": "openai_custom",
    "openai_official": "openai_custom",
}

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})
_CN_CLOUD_SUFFIXES = (".aliyuncs.com", ".siliconflow.cn", ".bigmodel.cn", ".volces.com", ".deepseek.com", ".baidubce.com", ".myqcloud.com", ".tencent.com")
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp"})
_NOTE_ONLY_EXTS = _IMAGE_EXTS | frozenset({".pdf", ".pptx"})
_QUESTION_ONLY_EXTS = frozenset({".xlsx", ".csv", ".tsv"})
_NOTE_NAME_HINTS = ("笔记", "讲义", "板书", "课件", "总结", "重点", "提纲", "大纲", "note", "lecture", "slides")
_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9_+-]{1,}")
_SLIDE_NUM_RE = re.compile(r"slide(\d+)\.xml$", re.I)
_Q_REF_TOKEN_RE = re.compile(r"(?:Q\s*(\d+)(?:\s*[-~～]\s*Q?\s*(\d+))?|第\s*(\d+)\s*题|#\s*(\d+))", re.I)


@dataclasses.dataclass
class ModelProfile:
    preset: str = "qwen_api"
    provider: str = "openai"  # "ollama" | "openai" | "cli"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key: str = ""
    model: str = "qwen-vl-max-latest"
    batch_size: int = 24
    custom_prompt: str = ""

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> ModelProfile:
        raw_preset = str(d.get("preset") or "qwen_api")
        preset = _PRESET_COMPAT_ALIASES.get(raw_preset, raw_preset)
        return cls(
            preset=preset,
            provider=str(d.get("provider") or ("ollama" if preset == "ollama" else ("cli" if preset == "workbuddy_cli" else "openai"))),
            base_url=str(d.get("base_url") or PROVIDER_PRESETS.get(preset, PROVIDER_PRESETS["qwen_api"])["base_url"]).strip().rstrip("/"),
            api_key=str(d.get("api_key") or "").strip(),
            model=str(d.get("model") or PROVIDER_PRESETS.get(preset, PROVIDER_PRESETS["qwen_api"])["model"]).strip(),
            batch_size=max(5, min(60, int(d.get("batch_size") or 24))),
            custom_prompt=str(d.get("custom_prompt") or "").strip(),
        )


@dataclasses.dataclass
class NoteItem:
    id: str
    title: str
    source_type: str  # "image" | "pdf" | "docx" | "pptx" | "md" | "txt"
    source_path: str = ""
    raw_text: str = ""
    image_data_uri: str = ""
    ocr_summary: str = ""
    key_points: list[str] = dataclasses.field(default_factory=list)
    formulas: list[str] = dataclasses.field(default_factory=list)
    suggested_topic: str = ""

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> NoteItem:
        raw_uri = str(d.get("image_data_uri") or "").strip()
        safe_uri = raw_uri if re.match(r"^data:image/(?:png|jpe?g|webp|gif|bmp);base64,[A-Za-z0-9+/=\s]+$", raw_uri, re.I) else ""
        return cls(
            id=str(d.get("id") or uuid.uuid4().hex[:10]),
            title=str(d.get("title") or "课堂笔记"),
            source_type=str(d.get("source_type") or "txt"),
            source_path=str(d.get("source_path") or ""),
            raw_text=str(d.get("raw_text") or ""),
            image_data_uri=safe_uri,
            ocr_summary=str(d.get("ocr_summary") or ""),
            key_points=[str(x) for x in (d.get("key_points") or []) if str(x).strip()],
            formulas=[str(x) for x in (d.get("formulas") or []) if str(x).strip()],
            suggested_topic=str(d.get("suggested_topic") or ""),
        )


@dataclasses.dataclass
class KnowledgeTopic:
    id: str
    name: str
    importance: str = "重要掌握"  # "核心高频" | "重要掌握" | "基础了解"
    summary_md: str = ""
    formulas: list[str] = dataclasses.field(default_factory=list)
    note_ids: list[str] = dataclasses.field(default_factory=list)
    question_ids: list[str] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> KnowledgeTopic:
        imp = str(d.get("importance") or "重要掌握")
        if imp not in ("核心高频", "重要掌握", "基础了解"):
            imp = "重要掌握"
        return cls(
            id=str(d.get("id") or f"tp_{uuid.uuid4().hex[:8]}"),
            name=str(d.get("name") or "未命名考点").strip() or "未命名考点",
            importance=imp,
            summary_md=str(d.get("summary_md") or ""),
            formulas=[str(x).strip() for x in (d.get("formulas") or []) if str(x).strip()],
            note_ids=[str(x) for x in (d.get("note_ids") or []) if str(x).strip()],
            question_ids=[str(x) for x in (d.get("question_ids") or []) if str(x).strip()],
        )


@dataclasses.dataclass
class KnowledgeWorkspace:
    title: str = "考点融合知识库"
    source_label: str = ""
    questions: list[Question] = dataclasses.field(default_factory=list)
    notes: list[NoteItem] = dataclasses.field(default_factory=list)
    topics: list[KnowledgeTopic] = dataclasses.field(default_factory=list)
    preprocess_report: dict = dataclasses.field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "version": 5,
            "title": self.title,
            "source_label": self.source_label,
            "questions": [dataclasses.asdict(q) for q in self.questions],
            "notes": [n.to_dict() for n in self.notes],
            "topics": [t.to_dict() for t in self.topics],
            "preprocess_report": self.preprocess_report,
        }


def load_workspace_from_json(raw_json: str) -> KnowledgeWorkspace:
    data = json.loads(raw_json)
    qs: list[Question] = []
    for item in data.get("questions") or []:
        if not isinstance(item, dict):
            continue
        opts = [
            Option(is_true=bool(o.get("is_true")), html=str(o.get("html") or ""))
            for o in (item.get("options") or [])
            if isinstance(o, dict)
        ]
        qs.append(
            Question(
                id=str(item.get("id") or ""),
                question_type=str(item.get("question_type") or "单选题"),
                subject_html=str(item.get("subject_html") or ""),
                answer=str(item.get("answer") or ""),
                has_options=bool(item.get("has_options")),
                options=opts,
                subject_name=str(item.get("subject_name") or ""),
                chapter_name=str(item.get("chapter_name") or ""),
                analysis_html=str(item.get("analysis_html") or ""),
                is_choice=bool(item.get("is_choice")),
                chapter_id=str(item.get("chapter_id") or ""),
                question_type_id=str(item.get("question_type_id") or ""),
            )
        )
    notes = [NoteItem.from_dict(n) for n in (data.get("notes") or []) if isinstance(n, dict)]
    topics = [KnowledgeTopic.from_dict(t) for t in (data.get("topics") or []) if isinstance(t, dict)]
    return KnowledgeWorkspace(
        title=str(data.get("title") or "考点融合知识库"),
        source_label=str(data.get("source_label") or ""),
        questions=qs,
        notes=notes,
        topics=topics,
        preprocess_report=dict(data.get("preprocess_report") or {}),
    )


def load_ai_config() -> ModelProfile:
    raw = load_settings().get("ai_plugin")
    if isinstance(raw, dict):
        return ModelProfile.from_dict(raw)
    return ModelProfile()


def save_ai_config(profile: ModelProfile) -> ModelProfile:
    save_settings({"ai_plugin": profile.to_dict()})
    return profile


def _is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in _LOCAL_HOSTS or host.startswith(("127.", "192.168.", "10."))


def _prefer_direct_for_url(url: str) -> bool:
    if _is_local_url(url):
        return True
    host = (urlparse(url).hostname or "").lower()
    return any(host.endswith(suf) or host == suf.lstrip(".") for suf in _CN_CLOUD_SUFFIXES)


def _decode_text_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _pptx_bytes_to_text(raw: bytes) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        slides = [n for n in zf.namelist() if _SLIDE_NUM_RE.search(n)]
        slides.sort(key=lambda n: int(_SLIDE_NUM_RE.search(n).group(1)))
        for idx, sname in enumerate(slides, 1):
            root = ET.fromstring(zf.read(sname))
            texts: list[str] = []
            for elem in root.iter():
                if elem.tag.endswith("}t") and elem.text and elem.text.strip():
                    texts.append(elem.text.strip())
            if texts:
                parts.append(f"[幻灯片 {idx}]\n" + "\n".join(texts))
    return "\n\n".join(parts)


def _pdf_bytes_to_text(raw: bytes) -> str:
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(raw))
    pages: list[str] = []
    for idx, page in enumerate(reader.pages, 1):
        txt = (page.extract_text() or "").strip()
        if txt:
            pages.append(f"[第 {idx} 页]\n{txt}")
    return "\n\n".join(pages)


def _encode_note_image_data_uri(raw: bytes, max_edge: int = 1600, enhance: bool = True) -> str:
    with Image.open(io.BytesIO(raw)) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        if max(im.size) > max_edge:
            im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        if enhance:
            # 轻度自适应对比度 + 锐化，提升手机拍板书/讲义暗光或偏灰照片清晰度
            try:
                im = ImageOps.autocontrast(im, cutoff=1)
                im = ImageEnhance.Sharpness(im).enhance(1.15)
            except Exception:
                pass
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=88, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"


def import_note_file(path: str | Path) -> NoteItem:
    """导入板书拍照图片、PDF/PPTX/Word 课件讲义或 Markdown/TXT 课堂笔记。"""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"未找到笔记文件：{p}")
    ext = p.suffix.lower()
    nid = f"note_{uuid.uuid4().hex[:10]}"
    raw = p.read_bytes()

    if ext in _IMAGE_EXTS:
        data_uri = _encode_note_image_data_uri(raw)
        return NoteItem(
            id=nid,
            title=p.stem,
            source_type="image",
            source_path=str(p),
            image_data_uri=data_uri,
        )
    if ext == ".pdf":
        text = _pdf_bytes_to_text(raw)
        if not text.strip():
            raise ValueError(f"「{p.name}」为纯扫描图片 PDF，可截图为 PNG/JPG 后直接以板书图片导入识别")
        return NoteItem(id=nid, title=p.stem, source_type="pdf", source_path=str(p), raw_text=text)
    if ext == ".pptx":
        text = _pptx_bytes_to_text(raw)
        if not text.strip():
            raise ValueError(f"「{p.name}」未提取到幻灯片文字，若为全图 PPT 请另存为图片导入")
        return NoteItem(id=nid, title=p.stem, source_type="pptx", source_path=str(p), raw_text=text)
    if ext == ".docx":
        text = _docx_bytes_to_text(raw)
        return NoteItem(id=nid, title=p.stem, source_type="docx", source_path=str(p), raw_text=text)
    if ext in (".md", ".markdown", ".txt", ".text"):
        return NoteItem(
            id=nid,
            title=p.stem,
            source_type=ext.lstrip(".")[:4],
            source_path=str(p),
            raw_text=_decode_text_bytes(raw),
        )
    raise ValueError(f"不支持的课堂笔记格式：{ext}（支持 PNG/JPG/WEBP、PDF、PPTX、DOCX、MD、TXT）")


def load_questions_from_task_snapshot(task_id: int) -> tuple[str, list[Question]]:
    snap = Path.home() / ".cctr_export" / "task_questions" / f"{task_id}.json"
    if not snap.exists():
        raise FileNotFoundError(f"任务 #{task_id} 尚无题库快照（请先导出该任务或直接导入对应题库文件）")
    return parse_json_questions(snap.read_text(encoding="utf-8"), f"任务 #{task_id}")


def load_questions_any_file(path: str | Path) -> tuple[str, list[Question]]:
    return import_questions_from_file(path)


def import_note_from_data_uri(title: str, data_uri: str) -> NoteItem:
    """将剪贴板粘贴的截图 Data URI 标准化压缩后转为课堂笔记/板书图片项。"""
    raw_uri = (data_uri or "").strip()
    if "," not in raw_uri:
        raise ValueError("剪贴板中未包含有效的图片数据")
    b64_part = raw_uri.split(",", 1)[1]
    raw_bytes = base64.b64decode(b64_part)
    clean_uri = _encode_note_image_data_uri(raw_bytes)
    clean_title = (title or "").strip() or f"剪贴板板书_{uuid.uuid4().hex[:4]}"
    return NoteItem(
        id=f"note_{uuid.uuid4().hex[:10]}",
        title=clean_title,
        source_type="image",
        source_path="clipboard",
        image_data_uri=clean_uri,
    )


def _expand_dropped_paths(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for raw in paths or []:
        p = Path(str(raw or "").strip())
        if not p.exists():
            continue
        candidates = [p] if p.is_file() else [sub for sub in sorted(p.iterdir()) if sub.is_file()]
        for item in candidates:
            key = str(item.resolve()).lower()
            if key not in seen:
                seen.add(key)
                out.append(item)
    return out


def classify_and_import_dropped_paths(paths: list[str], *, zone_hint: str = "auto") -> dict:
    """智能识别拖入的文件或文件夹，自动分流为【题库】、【课堂笔记/板书】或【可续编辑知识图谱】."""
    zone = (zone_hint or "auto").strip().lower()
    expanded = _expand_dropped_paths(paths)
    restored_ws: KnowledgeWorkspace | None = None
    questions: list[Question] = []
    question_titles: list[str] = []
    notes: list[NoteItem] = []
    errors: list[str] = []

    for p in expanded:
        ext = p.suffix.lower()
        try:
            if ext == ".json" and zone != "notes":
                raw_txt = _decode_text_bytes(p.read_bytes())
                parsed = json.loads(raw_txt)
                if isinstance(parsed, dict) and "topics" in parsed and "questions" in parsed:
                    restored_ws = load_workspace_from_json(raw_txt)
                    continue
                t, qs = import_questions_from_file(p)
                if qs:
                    question_titles.append(t)
                    questions.extend(qs)
                else:
                    notes.append(import_note_file(p))
                continue

            if ext in _NOTE_ONLY_EXTS:
                notes.append(import_note_file(p))
                continue

            if ext in _QUESTION_ONLY_EXTS and zone != "notes":
                t, qs = import_questions_from_file(p)
                question_titles.append(t)
                questions.extend(qs)
                continue

            if zone == "notes":
                notes.append(import_note_file(p))
                continue

            if zone in ("questions", "workspace"):
                t, qs = import_questions_from_file(p)
                question_titles.append(t)
                questions.extend(qs)
                continue

            # zone == "auto" 且扩展名为 .docx/.md/.txt：结合文件名与解析题目数自动判定
            name_low = p.stem.lower()
            if any(k in name_low for k in _NOTE_NAME_HINTS):
                notes.append(import_note_file(p))
                continue
            try:
                t, qs = import_questions_from_file(p)
            except Exception:
                qs = []
                t = p.stem
            if len(qs) >= 2:
                question_titles.append(t)
                questions.extend(qs)
            else:
                notes.append(import_note_file(p))
        except Exception as e:
            errors.append(f"{p.name}: {e}")

    return {
        "restored_ws": restored_ws,
        "questions": questions,
        "question_titles": question_titles,
        "notes": notes,
        "errors": errors,
    }


def _repair_llm_json_string(raw: str) -> str:
    """修复大模型在 JSON 字符串内直接输出未转义 LaTeX 反斜杠（如 \\ge, \\frac, \\times, \\(）或裸换行导致的解析失败。"""
    out: list[str] = []
    in_str = False
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if not in_str:
            if ch == '"':
                in_str = True
            out.append(ch)
            i += 1
            continue

        if ch == '"':
            in_str = False
            out.append(ch)
            i += 1
            continue
        if ch == "\n":
            out.append("\\n")
            i += 1
            continue
        if ch == "\r":
            i += 1
            continue
        if ch == "\t":
            out.append("\\t")
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                out.append("\\\\")
                i += 1
                continue
            nxt = raw[i + 1]
            if nxt in ('"', "\\", "/"):
                out.append("\\" + nxt)
                i += 2
                continue
            if nxt == "u" and i + 5 < n and re.match(r"^[0-9a-fA-F]{4}$", raw[i + 2 : i + 6]):
                out.append(raw[i : i + 6])
                i += 6
                continue
            # 区分真实 JSON 转义 (\n \r \t) 与以 n/r/t 开头的 LaTeX 命令 (\neq, \rightarrow, \times, \text, \theta 等)
            rest_slice = raw[i : min(n, i + 18)]
            is_nrt_latex = nxt in ("n", "r", "t") and bool(
                re.match(
                    r"^\\(?:neq|ne|nabla|nu|natural|nless|ngtr|rightarrow|Rightarrow|rho|rfloor|rceil|times|text|to|theta|tau|tan|top|triangle)(?![A-Za-z])",
                    rest_slice,
                )
            )
            if nxt in ("n", "r", "t") and not is_nrt_latex:
                out.append("\\" + nxt)
                i += 2
                continue
            # 其余所有单反斜杠（\ge, \omega, \frac, \times, \(, \), \[ 等）全部转义为字面反斜杠
            out.append("\\\\" + nxt)
            i += 2
            continue

        out.append(ch)
        i += 1
    return "".join(out)


def _extract_json_from_llm(text: str) -> dict | list:
    cleaned = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.I)
    if fence:
        cleaned = fence.group(1).strip()
    for start_ch, end_ch in (("{", "}"), ("[", "]")):
        i = cleaned.find(start_ch)
        j = cleaned.rfind(end_ch)
        if i != -1 and j > i:
            sub = cleaned[i : j + 1]
            for candidate in (
                sub,
                re.sub(r",\s*([}\]])", r"\1", sub),
                _repair_llm_json_string(re.sub(r",\s*([}\]])", r"\1", sub)),
            ):
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    continue
    return json.loads(_repair_llm_json_string(cleaned))


_LATEX_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    (r"\Longleftrightarrow", "⇔"),
    (r"\Leftrightarrow", "⇔"),
    (r"\leftrightarrow", "↔"),
    (r"\longrightarrow", "→"),
    (r"\rightarrow", "→"),
    (r"\Rightarrow", "⇒"),
    (r"\leftarrow", "←"),
    (r"\infty", "∞"),
    (r"\approx", "≈"),
    (r"\equiv", "≡"),
    (r"\propto", "∝"),
    (r"\geq", "≥"),
    (r"\ge", "≥"),
    (r"\leq", "≤"),
    (r"\le", "≤"),
    (r"\neq", "≠"),
    (r"\ne", "≠"),
    (r"\times", "×"),
    (r"\cdot", "·"),
    (r"\div", "÷"),
    (r"\pm", "±"),
    (r"\sum", "∑"),
    (r"\int", "∫"),
    (r"\partial", "∂"),
    (r"\nabla", "∇"),
    (r"\Delta", "Δ"),
    (r"\Omega", "Ω"),
    (r"\omega", "ω"),
    (r"\alpha", "α"),
    (r"\beta", "β"),
    (r"\gamma", "γ"),
    (r"\theta", "θ"),
    (r"\lambda", "λ"),
    (r"\mu", "μ"),
    (r"\pi", "π"),
    (r"\sigma", "σ"),
    (r"\tau", "τ"),
    (r"\phi", "φ"),
    (r"\to", "→"),
)

_SUBSCRIPT_MAP = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋ equals ()".replace(" equals ", "₌"))


def prettify_math_text(text: str) -> str:
    """将常见 LaTeX 行内/块级公式符号转换为清晰易读的数学排版字符（保留原语义，消除裸反斜杠与 \\( \\) 噪音）。"""
    s = str(text or "")
    if not s:
        return ""
    s = re.sub(r"\\\(\s*", "", s)
    s = re.sub(r"\s*\\\)", "", s)
    s = re.sub(r"\\\[\s*", "", s)
    s = re.sub(r"\s*\\\]", "", s)
    s = re.sub(r"\$\$([^$]+)\$\$", r"\1", s)
    s = re.sub(r"\$([^$\n]{1,120})\$", r"\1", s)
    s = re.sub(r"\\text\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\mathrm\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\mathbf\{([^{}]*)\}", r"\1", s)
    for _ in range(2):
        def _fmt_frac(m: re.Match) -> str:
            num, den = m.group(1).strip(), m.group(2).strip()
            ns = f"({num})" if re.search(r"[+\-\s]", num) else num
            ds = f"({den})" if re.search(r"[+\-\s]", den) else den
            return f"{ns}/{ds}"
        s = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", _fmt_frac, s)
    s = re.sub(r"\\sqrt\{([^{}]+)\}", r"√(\1)", s)
    s = re.sub(r"\\lim_\{([^{}]+)\}", r"lim(\1)", s)
    s = re.sub(r"\\(?:left|right)(?![A-Za-z])", "", s)
    for src, dst in _LATEX_REPLACEMENTS:
        s = re.sub(rf"{re.escape(src)}(?![A-Za-z])", dst, s)
    for fn_name in ("log", "lg", "ln", "sin", "cos", "tan"):
        s = re.sub(rf"\\{fn_name}(?![A-Za-z])", fn_name, s)
    s = re.sub(
        r"(?<![A-Za-z0-9_])([A-Za-z])_(?:\{([0-9]+)\}|([0-9]))(?![0-9A-Za-z])",
        lambda m: m.group(1) + (m.group(2) or m.group(3)).translate(_SUBSCRIPT_MAP),
        s,
    )
    s = re.sub(r"_\{([^{}]+)\}", r"_\1", s)
    s = re.sub(r"\^\{([^{}]+)\}", r"^(\1)", s)
    s = s.replace("<->", "↔")
    s = re.sub(r"(?<![<>=!])>=", "≥", s)
    s = re.sub(r"(?<![<>=!])<=", "≤", s)
    return s


def _formula_clause_keys(formula: str) -> list[str]:
    """提取公式中每个子等式/不等式的规范化签名，用于消除 f_s ≥ 2f_m 与 fs >= 2fm、T_s 与 Ts_max 等同义重复。"""
    cf = prettify_math_text(formula)
    cf_clean = re.sub(r"\[[^\]]*\]", "", cf)
    parts = [p.strip() for p in re.split(r"[;；,，]+", cf_clean) if p.strip()]
    keys: list[str] = []
    for p in parts:
        if not re.search(r"[=≈≥≤↔⇔∝→<>]", p):
            continue
        k = p.lower()
        k = k.replace("₀", "0").replace("₁", "1").replace("₂", "2")
        k = re.sub(r"_(?:max|min)\b", "", k)
        k = re.sub(r"(?:max|min)\b", "", k)
        k = re.sub(r"[\s()_·*]+", "", k)
        if len(k) >= 3:
            keys.append(k)
    if not keys:
        fallback = re.sub(r"[\s()_·*]+", "", cf_clean.lower())
        if len(fallback) >= 3:
            keys.append(fallback)
    return keys


def _dedupe_math_formulas(raw_formulas: list[str], limit: int = 8) -> list[str]:
    """对同一考点下的公式列表进行美化、合法性过滤与子句级语义去重。"""
    out: list[str] = []
    covered_clauses: set[str] = set()
    for raw_f in raw_formulas:
        cf = prettify_math_text(str(raw_f or "").strip())
        cf = re.sub(r"^(?:\d{1,2}[\.、\)]\s*)?[\u4e00-\u9fffA-Za-z\s]{1,12}[:：]\s*", "", cf).strip()
        if not (3 <= len(cf) <= 90) or not re.search(r"[=≈≥≤↔⇔∝→<>]", cf):
            continue
        if sum(1 for c in cf if "\u4e00" <= c <= "\u9fff") > 12:
            continue
        ckeys = _formula_clause_keys(cf)
        if not ckeys:
            continue
        if all(
            ck in covered_clauses or any((ck in ex or ex in ck) and min(len(ck), len(ex)) >= 5 for ex in covered_clauses)
            for ck in ckeys
        ):
            continue
        out.append(cf)
        covered_clauses.update(ckeys)
        if len(out) >= limit:
            break
    return out


def _render_inline_md(text: str) -> str:
    """安全转义 HTML 后渲染 **加粗** 与 `行内公式/代码`。"""
    esc = html_lib.escape(prettify_math_text(text))
    esc = re.sub(r"`([^`\n]+)`", r"<code class='md-code'>\1</code>", esc)
    esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
    return esc


def render_markdown_to_html(md_text: str) -> str:
    """将 AI 输出的轻量 Markdown + 数学符号渲染为整洁安全的排版 HTML（供 PDF / 交互 HTML / Anki 共用）。"""
    raw = str(md_text or "").strip()
    if not raw:
        return ""
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[str] = []
    list_tag = ""
    list_items: list[str] = []

    def _flush_list():
        nonlocal list_tag, list_items
        if list_items:
            blocks.append(f"<{list_tag} class='md-list'>{''.join(list_items)}</{list_tag}>")
            list_items = []
            list_tag = ""

    for ln in lines:
        s = ln.strip()
        if not s:
            _flush_list()
            continue
        m_head = re.match(r"^#{1,4}\s+(.+)$", s)
        if m_head:
            _flush_list()
            blocks.append(f"<div class='md-h'>{_render_inline_md(m_head.group(1).strip())}</div>")
            continue
        m_ul = re.match(r"^[-*•]\s+(.+)$", s)
        if m_ul:
            if list_tag and list_tag != "ul":
                _flush_list()
            list_tag = "ul"
            list_items.append(f"<li>{_render_inline_md(m_ul.group(1).strip())}</li>")
            continue
        m_ol = re.match(r"^(\d+)[.、)）]\s+(.+)$", s)
        if m_ol:
            if list_tag and list_tag != "ol":
                _flush_list()
            list_tag = "ol"
            list_items.append(f"<li>{_render_inline_md(m_ol.group(2).strip())}</li>")
            continue
        _flush_list()
        blocks.append(f"<p class='md-p'>{_render_inline_md(s)}</p>")

    _flush_list()
    return "".join(blocks)


def _candidate_cli_dirs() -> list[Path]:
    dirs: list[Path] = []
    home = Path.home()
    for env_key in ("APPDATA", "LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        val = os.environ.get(env_key, "").strip()
        if not val:
            continue
        base = Path(val)
        dirs.extend(
            [
                base / "npm",
                base / "Programs" / "WorkBuddy",
                base / "Programs" / "CodeBuddy",
                base / "WorkBuddy",
                base / "CodeBuddy",
                base / "Qwen",
            ]
        )
    dirs.extend([home / ".local" / "bin", home / ".codebuddy" / "bin", home / ".workbuddy" / "bin"])
    return [d for d in dirs if d.is_dir()]


_ALLOWED_CLI_NAMES = frozenset({"workbuddy", "codebuddy", "qwen"})


def _resolve_cli_command(preferred: str = "") -> str:
    names = []
    pref = (preferred or "").strip()
    if pref:
        stem = Path(pref).stem.lower()
        if stem in _ALLOWED_CLI_NAMES:
            p = Path(pref)
            if p.is_file() and p.suffix.lower() in (".exe", ".cmd", ".bat", ""):
                return str(p)
            names.append(stem)
    for fallback in ("workbuddy", "codebuddy", "qwen"):
        if fallback not in names:
            names.append(fallback)
    for name in names:
        hit = shutil.which(name)
        if hit and Path(hit).stem.lower() in _ALLOWED_CLI_NAMES:
            return hit
        for d in _candidate_cli_dirs():
            for ext in (".cmd", ".exe", ".bat", ""):
                cand = d / f"{name}{ext}"
                if cand.is_file():
                    return str(cand)
    return ""


def probe_local_cli_agents() -> list[dict]:
    """扫描本机已安装的 WorkBuddy / CodeBuddy / Qwen CLI 及 WorkBuddy 桌面客户端。"""
    found: list[dict] = []
    specs = [
        ("workbuddy", "WorkBuddy CLI（腾讯免 Key 智能体）", "workbuddy_cli"),
        ("codebuddy", "CodeBuddy CLI（腾讯智能体管道）", "workbuddy_cli"),
        ("qwen", "Qwen Code / 通义本地 CLI", "qwen_cli"),
    ]
    seen_paths: set[str] = set()
    for cmd_name, label, preset in specs:
        resolved = _resolve_cli_command(cmd_name)
        if resolved and resolved.lower() not in seen_paths:
            seen_paths.add(resolved.lower())
            found.append({"cmd": cmd_name, "path": resolved, "label": label, "preset": preset, "kind": "cli"})
    # 检测 WorkBuddy 桌面端 GUI 是否存在
    for d in _candidate_cli_dirs():
        exe = d / "WorkBuddy.exe"
        if exe.is_file() and str(exe).lower() not in seen_paths:
            seen_paths.add(str(exe).lower())
            found.append({"cmd": "WorkBuddy.exe", "path": str(exe), "label": "WorkBuddy 桌面客户端", "preset": "workbuddy_desktop", "kind": "gui"})
    return found


def get_handoff_dir() -> Path:
    d = Path.home() / ".cctr_export" / "ai_handoff"
    d.mkdir(parents=True, exist_ok=True)
    return d


class MultimodalModelClient:
    """统一多模态大模型调用客户端（兼容 OpenAI 多模态接口、本机 Ollama 与 WorkBuddy/CodeBuddy 本地 CLI）。"""

    def __init__(self, profile: ModelProfile):
        self.profile = profile

    @staticmethod
    def probe_ollama_models(base_url: str = "http://127.0.0.1:11434") -> list[dict]:
        base = (base_url or "http://127.0.0.1:11434").strip().rstrip("/")
        if base.endswith("/v1"):
            base = base[:-3]
        sess = ResilientHttpSession(timeout=4.0, prefer_direct=True)
        try:
            resp = sess.get(f"{base}/api/tags", timeout=4.0, retries=0)
            if resp.status_code != 200:
                raise RuntimeError(f"Ollama 服务返回 HTTP {resp.status_code}")
            data = resp.json()
            models = []
            for m in data.get("models") or []:
                name = str(m.get("name") or "").strip()
                if not name:
                    continue
                is_vision = any(tag in name.lower() for tag in ("vl", "vision", "llava", "minicpm", "moondream", "gemma3", "pixtral", "bakllava"))
                size_gb = round((m.get("size") or 0) / (1024**3), 1)
                models.append({"name": name, "vision": is_vision, "sizeGb": size_gb})
            return models
        finally:
            sess.close()

    @staticmethod
    def _strip_reasoning_tags(text: str) -> str:
        s = re.sub(r"<think>[\s\S]*?</think>", "", text or "", flags=re.I)
        s = re.sub(r"<think>[\s\S]*$", "", s, flags=re.I)
        return s.strip()

    def chat(self, prompt: str, *, image_data_uri: str = "", timeout: float = 120.0, json_mode: bool = False) -> str:
        if self.profile.provider == "cli":
            return self._strip_reasoning_tags(self._chat_cli(prompt, image_data_uri=image_data_uri, timeout=timeout))

        base = (self.profile.base_url or "").strip().rstrip("/")
        if not base:
            raise ValueError("请先配置模型 API 地址 (Base URL)")
        model = (self.profile.model or "").strip()
        if not model:
            raise ValueError("请先填写或选择模型名称")

        eff_prompt = prompt
        if json_mode and "qwen3" in model.lower() and "/no_think" not in eff_prompt:
            eff_prompt = f"{eff_prompt}\n/no_think"

        prefer_direct = _prefer_direct_for_url(base)
        sess = ResilientHttpSession(timeout=timeout, prefer_direct=prefer_direct)
        try:
            if self.profile.provider == "ollama":
                api_root = base[:-3] if base.endswith("/v1") else base
                msg: dict[str, object] = {"role": "user", "content": eff_prompt}
                if image_data_uri and "," in image_data_uri:
                    msg["images"] = [image_data_uri.split(",", 1)[1]]
                body: dict[str, object] = {
                    "model": model,
                    "messages": [msg],
                    "stream": False,
                    "options": {"temperature": 0.2},
                }
                if json_mode:
                    body["format"] = "json"
                headers = {"Content-Type": "application/json"}
                if self.profile.api_key:
                    headers["Authorization"] = f"Bearer {self.profile.api_key}"
                resp = sess.post(f"{api_root}/api/chat", json=body, headers=headers, timeout=timeout, retries=1)
                if resp.status_code == 404:
                    return self._strip_reasoning_tags(self._chat_openai(sess, f"{api_root}/v1", model, eff_prompt, image_data_uri, timeout, json_mode=json_mode))
                if resp.status_code >= 400:
                    raise RuntimeError(f"Ollama 调用失败 ({resp.status_code}): {resp.text[:300]}")
                data = resp.json()
                return self._strip_reasoning_tags(str(((data.get("message") or {}).get("content")) or "").strip())

            return self._strip_reasoning_tags(self._chat_openai(sess, base, model, eff_prompt, image_data_uri, timeout, json_mode=json_mode))
        finally:
            sess.close()

    def _chat_cli(self, prompt: str, *, image_data_uri: str = "", timeout: float = 180.0) -> str:
        cmd = _resolve_cli_command(self.profile.base_url)
        if not cmd:
            raise RuntimeError(
                "未检测到本机 WorkBuddy / CodeBuddy / Qwen CLI 命令行工具；"
                "可切换为上方「🤝 免 API 接入千问 / WorkBuddy」打开内置助手窗口直接一键处理，无需 API Key。"
            )
        work_dir = get_handoff_dir()
        full_prompt = prompt
        temp_files: list[Path] = []
        try:
            if image_data_uri and "," in image_data_uri:
                img_path = work_dir / f"_cli_img_{uuid.uuid4().hex[:8]}.jpg"
                img_path.write_bytes(base64.b64decode(image_data_uri.split(",", 1)[1]))
                temp_files.append(img_path)
                full_prompt = f"请先读取并识图该课堂板书图片文件：{img_path}\n\n{full_prompt}"
            if len(full_prompt) > 5500:
                task_md = work_dir / f"_cli_task_{uuid.uuid4().hex[:8]}.md"
                task_md.write_text(full_prompt, encoding="utf-8")
                temp_files.append(task_md)
                cli_arg = f"请阅读文件 {task_md} 中的完整指令与数据，并严格按其中要求输出结果。"
            else:
                cli_arg = full_prompt

            argv = [cmd, "-p", cli_arg]
            if self.profile.model and self.profile.model.lower() != "auto":
                argv.extend(["--model", self.profile.model])
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            proc = subprocess.run(
                argv,
                cwd=str(work_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=flags,
            )
            if proc.returncode != 0:
                err_msg = (proc.stderr or proc.stdout or f"退出码 {proc.returncode}").strip()[:320]
                raise RuntimeError(f"本地 CLI ({Path(cmd).name}) 执行失败：{err_msg}")
            out = (proc.stdout or "").strip()
            if not out:
                raise RuntimeError(f"本地 CLI ({Path(cmd).name}) 未返回输出内容")
            return out
        finally:
            for tf in temp_files:
                try:
                    tf.unlink(missing_ok=True)
                except OSError:
                    pass

    def _chat_openai(
        self,
        sess: ResilientHttpSession,
        base: str,
        model: str,
        prompt: str,
        image_data_uri: str,
        timeout: float,
        *,
        json_mode: bool = False,
    ) -> str:
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        if not self.profile.api_key and not _is_local_url(base):
            raise ValueError("请先填写 API Key（若使用本机免费离线模型，请切换上方预设为「本机 Ollama」）")
        if image_data_uri:
            content: object = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": image_data_uri}},
            ]
        else:
            content = prompt
        headers = {"Content-Type": "application/json"}
        if self.profile.api_key:
            headers["Authorization"] = f"Bearer {self.profile.api_key}"
        payload: dict = {
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.25,
        }
        if _is_local_url(base):
            payload["frequency_penalty"] = 0.35
            payload["max_tokens"] = 1500
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
        resp = sess.post(url, json=payload, headers=headers, timeout=timeout, retries=1)
        if resp.status_code >= 400:
            raise RuntimeError(f"模型接口返回错误 ({resp.status_code}): {resp.text[:360]}")
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("模型未返回 choices 结果")
        msg = choices[0].get("message") or {}
        raw_c = msg.get("content")
        if isinstance(raw_c, list):
            return "\n".join(str(p.get("text") or "") for p in raw_c if isinstance(p, dict)).strip()
        return str(raw_c or "").strip()


def analyze_note_item(note: NoteItem, client: MultimodalModelClient) -> NoteItem:
    """使用多模态模型识别课堂板书图片或提炼长文笔记的核心考点与公式。"""
    extra_hint = f"\n用户附加要求：{client.profile.custom_prompt}" if client.profile.custom_prompt else ""
    if note.source_type == "image" and note.image_data_uri:
        compact_uri = _downscale_image_data_uri(note.image_data_uri, max_edge=1024)
        prompt = (
            f"请仔细识别这张课堂板书/手写笔记图片（标题：{note.title}）中的全部文字、数学/专业公式、图示要点与重点标注。"
            f"{extra_hint}\n请严格只输出一个 JSON 对象（数学符号直接用 ≥、≤、×、ω、π、→）：\n"
            '{"suggested_topic": "建议归属的核心考点名称（10字以内）", '
            '"summary_md": "结构化整理后的完整笔记精要（Markdown，公式保留清晰写法）", '
            '"key_points": ["要点1", "要点2"], "formulas": ["公式或定义1"]}'
        )
        raw = client.chat(prompt, image_data_uri=compact_uri, timeout=120.0)
    else:
        body_text = (note.raw_text or "").strip()
        if not body_text:
            return note
        excerpt = body_text[:12000]
        prompt = (
            f"请提炼以下课堂笔记/讲义片段（来源：{note.title}）中的核心考点、关键公式与高频易错点。{extra_hint}\n"
            "请严格只输出一个 JSON 对象：\n"
            '{"suggested_topic": "核心考点名称", "summary_md": "结构化 Markdown 笔记精要", '
            '"key_points": ["要点1", "要点2"], "formulas": ["公式1"]}\n\n'
            f"【笔记正文】\n{excerpt}"
        )
        raw = client.chat(prompt, timeout=90.0, json_mode=True)

    try:
        obj = _extract_json_from_llm(raw)
        if isinstance(obj, dict):
            note.suggested_topic = prettify_math_text(str(obj.get("suggested_topic") or note.suggested_topic or note.title).strip())
            note.ocr_summary = prettify_math_text(str(obj.get("summary_md") or raw).strip())
            note.key_points = [prettify_math_text(str(x).strip()) for x in (obj.get("key_points") or []) if str(x).strip()]
            note.formulas = [prettify_math_text(str(x).strip()) for x in (obj.get("formulas") or []) if str(x).strip()]
            return note
    except Exception:
        pass
    note.ocr_summary = prettify_math_text(raw)
    note.suggested_topic = note.suggested_topic or note.title
    return note


def _question_brief(q: Question) -> str:
    stem = html_to_plain_text(q.subject_html)[:220].replace("\n", " ")
    ans = html_to_plain_text(q.answer)[:100].replace("\n", " ")
    opts = ""
    if q.options:
        opts = " | 选项: " + "; ".join(html_to_plain_text(o.html)[:45] for o in q.options[:4])
    return f"ID={q.id} | 章节={q.chapter_name} | 题型={q.question_type} | 题干={stem}{opts} | 答案={ans}"


def _tokenize_zh(text: str) -> set[str]:
    tokens = set()
    for m in _TOKEN_RE.findall(text or ""):
        ml = m.lower()
        tokens.add(ml)
        if len(ml) >= 4 and re.match(r"^[\u4e00-\u9fff]+$", ml):
            for i in range(len(ml) - 1):
                tokens.add(ml[i : i + 2])
    return tokens


_PAGE_LINE_RE = re.compile(r"^[-—–\s]*(?:第\s*\d+\s*页|page\s*\d+|\d+\s*/\s*\d+|\d+)[-—–\s]*$", re.I)
_CJK_LINE_END_RE = re.compile(r"[\u4e00-\u9fff，、；]$")
_CJK_OR_STRUCT_START_RE = re.compile(r"^(?:[#>\-\*•\[【（(]|(?:\d+|[一二三四五六七八九十]+)[.、\)）])")
_INLINE_FORMULA_RE = re.compile(r"\$\$([^$]+)\$\$|\$([^$\n]{2,100})\$|\\\[(.+?)\\\]")
_FORMULA_OP_RE = re.compile(r"[=≈∑∫Δ→∝≤≥±×÷√^]")
_KEYPOINT_HINT_RE = re.compile(
    r"(?:^#{1,4}\s+|^(?:\d+|[一二三四五六七八九十]+)[.、]|^[（(](?:\d+|[一二三四五六七八九十]+)[)）]|^[-*•]\s+|"
    r"(?:重点|考点|核心|注意|结论|定义|定理|公式|口诀|易错|必背|规律)[：:])"
)
_PREPROCESS_STOPWORDS = frozenset(
    {
        "下列", "关于", "正确", "错误", "说法", "选项", "题目", "其中", "属于", "不是", "可以",
        "进行", "一个", "没有", "以下", "以上", "主要", "包括", "相关", "问题", "答案", "解析",
        "什么", "哪些", "如何", "为什么", "一般", "通常", "如果", "由于", "因此", "以及", "或者",
        "称为", "是指", "常见", "基本", "重要", "特点", "作用", "影响", "方法", "过程", "系统",
        "特征", "关系", "条件", "情况", "说明", "描述", "判断", "选择", "填空", "简答", "论述",
        "单选题", "多选题", "判断题", "填空题", "简答题", "计算题", "综合性", "示意图", "如图",
        "所示", "已知", "求解", "得出", "能够", "不会", "可能", "应该", "需要", "通过", "采用",
        "实现", "具有", "分为", "组成", "存在", "产生", "造成", "引起", "表示", "代表", "用来",
        "照片", "板书", "课堂", "笔记", "讲义", "课件", "资料", "文档", "PDF", "pdf", "docx",
    }
)
_CJK_FUNC_SPLIT_RE = re.compile(
    r"(?:关于|下列|说法|正确|错误|满足|违背|决定|消除|引入|导致|混淆|结合|可知|属于|不是|具有|采用|通过|实现|进行|分析)"
    r"|[的了在是和与及或把被将对为于中上下第个种类题选有而其之这那每各都也仅只就并但若则等以从到由按使让给向]+"
)
_STEM_PREFIX_NOISE_RE = re.compile(
    r"^(?:(?:第\s*\d+\s*题|(?:\(|\[|（|【)?(?:单选题|多选题|判断题|填空题|简答题|计算题)(?:\)|\]|）|】)?|\d+[.、)）])\s*)+"
)
_TERM_SUFFIX_RE = re.compile(
    r"(?:定理|变换|公式|协议|算法|方程|矩阵|函数|模型|分析|频率|频谱|原理|控制|容量|机制|效应|曲线|电路|响应|信号|滤波|滤波器|极点|调制)$"
)
_ASCII_TERM_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{1,18}")
_ASCII_WEIGHTED_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{1,20}")
_CJK_CHUNK_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_PURE_CJK_RE = re.compile(r"^[\u4e00-\u9fff]+$")


def _extract_keyphrases(texts: list[str], top_k: int = 12) -> list[str]:
    """从中文题目与笔记文本中提取边界对齐的 2~7 字专业短语及英文术语，避免截断词中半截字。"""
    tf: Counter[str] = Counter()
    df: Counter[str] = Counter()
    natural_terms: set[str] = set()

    for raw in texts:
        s = (raw or "").strip()
        if not s:
            continue
        doc_terms: set[str] = set()
        for m in _ASCII_TERM_RE.findall(s):
            ml = m.lower()
            if ml in _PREPROCESS_STOPWORDS or len(ml) < 2:
                continue
            tf[m] += 1
            doc_terms.add(m)
            natural_terms.add(m)
        for cjk_chunk in _CJK_CHUNK_RE.findall(s):
            for seg in _CJK_FUNC_SPLIT_RE.split(cjk_chunk):
                seg = seg.strip()
                if len(seg) < 2:
                    continue
                if len(seg) <= 7:
                    if seg not in _PREPROCESS_STOPWORDS:
                        tf[seg] += 1
                        doc_terms.add(seg)
                        natural_terms.add(seg)
                else:
                    # 长实体块仅取首尾 4 字边界对齐词块，避免 6 字内切导致断词
                    candidates_sub = [seg[:4], seg[-4:]]
                    for sub in candidates_sub:
                        if len(sub) >= 2 and sub not in _PREPROCESS_STOPWORDS:
                            tf[sub] += 1
                            doc_terms.add(sub)
        for t in doc_terms:
            df[t] += 1

    scored: list[tuple[float, str]] = []
    for term, cnt in tf.items():
        d_cnt = df[term]
        is_cjk = bool(_PURE_CJK_RE.match(term))
        nat_bonus = 1.45 if term in natural_terms else 1.0
        len_bonus = 1.25 if (is_cjk and 3 <= len(term) <= 6) else 1.0
        sfx_bonus = 1.35 if (is_cjk and _TERM_SUFFIX_RE.search(term)) else 1.0
        score = cnt * (1.0 + 0.35 * d_cnt) * nat_bonus * len_bonus * sfx_bonus
        scored.append((score, term))
    scored.sort(key=lambda x: (-x[0], -len(x[1]), x[1]))

    selected: list[str] = []
    sel_bigrams: list[set[str]] = []
    for _sc, cand in scored:
        cl = cand.lower()
        if any(cl == s.lower() or cl in s.lower() or s.lower() in cl for s in selected):
            continue
        c_bg = {cl[i : i + 2] for i in range(len(cl) - 1)} if _PURE_CJK_RE.match(cl) else set()
        if c_bg and any(len(c_bg & s_bg) >= (1 if len(cl) <= 3 else 2) for s_bg in sel_bigrams):
            continue
        selected.append(cand)
        sel_bigrams.append(c_bg)
        if len(selected) >= top_k:
            break
    return selected


def _extract_weighted_tokens(text: str, boost: float = 1.0) -> dict[str, float]:
    """提取去停用词后的 2-gram/3-gram 中文词元与英文术语，用于 TF-IDF 余弦相似度匹配。"""
    weights: dict[str, float] = {}
    s = (text or "").strip()
    if not s:
        return weights

    def _add(tok: str, w: float):
        if tok in _PREPROCESS_STOPWORDS or tok.isdigit():
            return
        weights[tok] = weights.get(tok, 0.0) + w * boost

    for m in _ASCII_WEIGHTED_RE.findall(s):
        _add(m.lower(), 1.4)
    for cjk_chunk in _CJK_CHUNK_RE.findall(s):
        for seg in _CJK_FUNC_SPLIT_RE.split(cjk_chunk):
            slen = len(seg)
            if slen < 2:
                continue
            if 2 <= slen <= 6:
                _add(seg, 1.35)
            for i in range(slen - 1):
                bg = seg[i : i + 2]
                if bg not in _PREPROCESS_STOPWORDS:
                    _add(bg, 1.0)
            for i in range(slen - 2):
                _add(seg[i : i + 3], 1.15)
    return weights


class _TfidfIndex:
    """预建稀疏 TF-IDF 倒排索引：一次建索引 O(C*L)，单次查询 O(|q_terms|)。"""

    def __init__(self, candidates: list[tuple[str, str, str]]):
        self._cids: list[str] = []
        self._postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        if not candidates:
            self._idf: dict[str, float] = {}
            self._default_idf = 1.0
            return

        raw_vecs: list[dict[str, float]] = []
        df: Counter[str] = Counter()
        for cid, title_txt, body_txt in candidates:
            vec = _extract_weighted_tokens(body_txt, boost=1.0)
            if title_txt:
                for tok, w in _extract_weighted_tokens(title_txt, boost=2.2).items():
                    vec[tok] = vec.get(tok, 0.0) + w
            self._cids.append(cid)
            raw_vecs.append(vec)
            for tok in vec:
                df[tok] += 1

        n_docs = len(raw_vecs)
        self._default_idf = math.log((n_docs + 1.0) / 1.0) + 1.0
        self._idf = {
            tok: math.log((n_docs + 1.0) / (cnt + 0.5)) + 1.0
            for tok, cnt in df.items()
        }
        for doc_idx, vec in enumerate(raw_vecs):
            if not vec:
                continue
            weighted = {tok: val * self._idf[tok] for tok, val in vec.items()}
            norm = math.sqrt(sum(v * v for v in weighted.values())) or 1.0
            for tok, wv in weighted.items():
                self._postings[tok].append((doc_idx, wv / norm))

    def score_all(self, query_text: str) -> dict[str, float]:
        if not self._cids:
            return {}
        q_vec = _extract_weighted_tokens(query_text, boost=1.0)
        if not q_vec:
            return {}
        q_w = {tok: val * self._idf.get(tok, self._default_idf) for tok, val in q_vec.items()}
        q_norm = math.sqrt(sum(v * v for v in q_w.values())) or 1.0
        dots: dict[int, float] = {}
        for tok, qw in q_w.items():
            postings = self._postings.get(tok)
            if not postings:
                continue
            qn = qw / q_norm
            for doc_idx, dn in postings:
                dots[doc_idx] = dots.get(doc_idx, 0.0) + qn * dn
        return {self._cids[idx]: sim for idx, sim in dots.items()}

    def best_match(self, query_text: str) -> tuple[str | None, float]:
        scores = self.score_all(query_text)
        if not scores:
            return None, 0.0
        best_cid, best_sim = max(scores.items(), key=lambda kv: kv[1])
        return best_cid, best_sim

    def matches_above(self, query_text: str, threshold: float) -> list[tuple[str, float]]:
        return [(cid, sim) for cid, sim in self.score_all(query_text).items() if sim >= threshold]


def _tfidf_match_best(
    query_text: str,
    candidates: list[tuple[str, str, str]],
) -> tuple[str | None, float]:
    """在多个候选文档 (id, title_or_formula_text, body_text) 中返回 TF-IDF 余弦得分最高的项。"""
    return _TfidfIndex(candidates).best_match(query_text)


def _normalize_stem_fp(stem_text: str) -> str:
    txt = _STEM_PREFIX_NOISE_RE.sub("", (stem_text or "").strip())
    return re.sub(r"[\s\W_]+", "", txt.lower())


def _resolved_answer_fingerprint(q: Question) -> str:
    if q.options:
        true_texts = [html_to_plain_text(o.html).strip() for o in q.options if o.is_true]
        if true_texts:
            return re.sub(r"[\s\W_]+", "", "".join(true_texts).lower())
    return re.sub(r"[\s\W_]+", "", html_to_plain_text(q.answer).lower())


def _detect_near_duplicates(items: list[Question], threshold: float = 0.80) -> dict:
    """精确 + 2-gram 中文词片与答案/数值联合去重检测（全量保留题目不删题，识别同源改写重复题）。"""
    exact_fps: dict[str, int] = {}
    shingle_sets: list[set[str]] = []
    token_sets: list[set[str]] = []
    num_sigs: list[tuple[str, ...]] = []
    ans_fps: list[str] = []
    qtypes: list[str] = []
    shingle_index: dict[str, list[int]] = defaultdict(list)

    exact_dup = 0
    near_dup = 0
    dup_indices: set[int] = set()
    dup_pairs: list[dict] = []

    for idx, q in enumerate(items):
        raw_stem = _STEM_PREFIX_NOISE_RE.sub("", html_to_plain_text(q.subject_html).strip())
        fp = re.sub(r"[\s\W_]+", "", raw_stem.lower())
        num_sig = tuple(re.findall(r"\d+(?:\.\d+)?", raw_stem))
        ans_fp = _resolved_answer_fingerprint(q)
        toks = _tokenize_zh(raw_stem) - _PREPROCESS_STOPWORDS
        num_sigs.append(num_sig)
        ans_fps.append(ans_fp)
        qtypes.append((q.question_type or "").strip())
        token_sets.append(toks)
        if len(fp) < 4:
            shingle_sets.append(set())
            continue
        shingles = {fp[i : i + 2] for i in range(len(fp) - 1)} if len(fp) >= 2 else {fp}
        shingle_sets.append(shingles)

        if fp in exact_fps:
            first_i = exact_fps[fp]
            exact_dup += 1
            dup_indices.add(idx)
            if len(dup_pairs) < 10:
                dup_pairs.append({"q_a": first_i + 1, "q_b": idx + 1, "similarity": 1.0, "kind": "exact"})
            continue

        exact_fps[fp] = idx

        # 用倒排索引快速召回共享稀缺 bigram 的候选（跳过在 >80 题中反复出现的超频常见片）
        cand_counts: Counter[int] = Counter()
        for sh in shingles:
            bucket = shingle_index.get(sh)
            if bucket and len(bucket) <= 80:
                for prev_i in bucket:
                    cand_counts[prev_i] += 1

        matched_prev: int | None = None
        best_jac = 0.0
        for prev_i, hit in cand_counts.items():
            if hit < 2 or num_sigs[prev_i] != num_sig:
                continue
            s_prev = shingle_sets[prev_i]
            union_len = len(shingles | s_prev)
            if not union_len:
                continue
            jac = len(shingles & s_prev) / union_len
            same_non_trivial_ans = bool(
                len(ans_fp) >= 2
                and ans_fp not in ("对", "错", "正确", "错误", "true", "false")
                and ans_fps[prev_i] == ans_fp
                and qtypes[prev_i] == qtypes[idx]
            )
            if same_non_trivial_ans and toks and token_sets[prev_i]:
                t_union = len(toks | token_sets[prev_i])
                tok_jac = (len(toks & token_sets[prev_i]) / t_union) if t_union else 0.0
                sim_score = max(jac, tok_jac)
                eff_thresh = min(threshold, 0.36)
            else:
                sim_score = jac
                eff_thresh = threshold
            if sim_score >= eff_thresh and sim_score > best_jac:
                best_jac = sim_score
                matched_prev = prev_i

        if matched_prev is not None:
            near_dup += 1
            dup_indices.add(idx)
            if len(dup_pairs) < 10:
                dup_pairs.append({"q_a": matched_prev + 1, "q_b": idx + 1, "similarity": round(best_jac, 2), "kind": "near"})
        else:
            for sh in shingles:
                shingle_index[sh].append(idx)

    total_dup = exact_dup + near_dup
    return {
        "exact_duplicate_count": exact_dup,
        "near_duplicate_count": near_dup,
        "duplicate_count": total_dup,
        "unique_question_count": max(0, len(items) - total_dup),
        "duplicate_pairs": dup_pairs,
    }


def _cluster_uncategorized_questions(uncat_qs: list[Question], plain_cache: dict[str, tuple[str, str, str]] | None = None) -> dict[str, list[Question]]:
    """用判别性专业术语锚点把无章节散题聚合成语义专题（杜绝按“单选题/判断题”机械分组）。"""
    if len(uncat_qs) <= 1:
        return {"核心综合考点": list(uncat_qs)}

    def _get_plain(q: Question) -> tuple[str, str]:
        if plain_cache and q.id in plain_cache:
            st, ans, _ = plain_cache[q.id]
            return st, ans
        return html_to_plain_text(q.subject_html), html_to_plain_text(q.answer)

    stem_pairs = [_get_plain(q) for q in uncat_qs]
    stem_texts = [st for st, _ in stem_pairs]
    candidates = _extract_keyphrases(stem_texts, top_k=24)

    min_hits = 1 if len(uncat_qs) < 6 else 2
    max_hits = len(uncat_qs) if len(uncat_qs) < 6 else max(3, int(len(uncat_qs) * 0.55))
    max_anchors = 3 if len(uncat_qs) < 6 else 7
    anchors: list[str] = []
    for term in candidates:
        tl = term.lower()
        hits = sum(1 for st in stem_texts if tl in st.lower())
        if min_hits <= hits <= max_hits:
            anchors.append(term)
        if len(anchors) >= max_anchors:
            break

    if len(anchors) < 2:
        if anchors:
            return {f"专题：{anchors[0]}": list(uncat_qs)}
        return {"核心综合考点": list(uncat_qs)}

    anchor_index = _TfidfIndex([(f"专题：{a}", a, a) for a in anchors])
    clusters: dict[str, list[Question]] = defaultdict(list)
    for q, (st, ans) in zip(uncat_qs, stem_pairs):
        best_cid, sim = anchor_index.best_match(f"{st} {ans[:60]}")
        clusters[best_cid if (best_cid and sim >= 0.08) else "核心综合考点"].append(q)
    return clusters


def _clean_note_text(text: str) -> tuple[str, int]:
    """清洗 PPT/PDF/手打笔记中的页眉页脚重复行、孤立页码与中文断行粘连。"""
    raw = str(text or "")
    if not raw.strip():
        return "", 0

    norm = raw.replace("\r\n", "\n").replace("\r", "\n")
    norm = re.sub(r"[\u200b-\u200f\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]", "", norm)
    raw_lines = [re.sub(r"[ \t\u3000]+", " ", ln).strip() for ln in norm.split("\n")]

    # 统计短行频次，剔除幻灯片/PDF 跨页重复的页眉页脚（排除标题行与公式行）
    freq: Counter[str] = Counter()
    for ln in raw_lines:
        if 2 <= len(ln) <= 60 and not ln.startswith("#") and not _FORMULA_OP_RE.search(ln):
            freq[ln] += 1
    repeated_noise = {ln for ln, cnt in freq.items() if cnt >= 3}

    filtered: list[str] = []
    for ln in raw_lines:
        if not ln:
            filtered.append("")
            continue
        if ln in repeated_noise or _PAGE_LINE_RE.match(ln):
            continue
        filtered.append(ln)

    # 合并 PDF 抽取造成的中文句中断行
    merged: list[str] = []
    for ln in filtered:
        if (
            ln
            and merged
            and merged[-1]
            and not merged[-1].lstrip().startswith("#")
            and _CJK_LINE_END_RE.search(merged[-1])
            and re.match(r"^[\u4e00-\u9fff]", ln)
            and not _CJK_OR_STRUCT_START_RE.match(ln)
            and not _FORMULA_OP_RE.search(merged[-1])
            and not _FORMULA_OP_RE.search(ln)
        ):
            merged[-1] = merged[-1] + ln
        else:
            merged.append(ln)

    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(merged)).strip()
    saved = max(0, len(raw.strip()) - len(cleaned))
    return cleaned, saved


def _extract_note_structure(cleaned_text: str) -> dict:
    """从清洗后的笔记文本中离线抽取公式/结论、核心要点、建议主题与紧凑摘要。"""
    txt = str(cleaned_text or "").strip()
    if not txt:
        return {"formulas": [], "key_points": [], "suggested_topic": "", "digest": ""}

    formulas: list[str] = []
    seen_f: set[str] = set()

    def _add_formula(val: str, *, strict_math: bool = False):
        v = prettify_math_text(re.sub(r"\s+", " ", val).strip(" `"))
        v = re.sub(r"^(?:必考公式|核心公式|常用公式|公式|核心定理|定理|重点|结论)\s*[：:]\s*", "", v).strip()
        if not (3 <= len(v) <= 90) or re.match(r"^[-=_*#]{3,}$", v):
            return
        if not re.search(r"[=≈≥≤↔⇔∝<>]", v):
            return
        cjk_cnt = sum(1 for ch in v if "\u4e00" <= ch <= "\u9fff")
        if strict_math and cjk_cnt > 8:
            return
        norm_k = re.sub(r"[\s()_·*]+", "", v.lower())
        if norm_k not in seen_f:
            seen_f.add(norm_k)
            formulas.append(v)

    for m in _INLINE_FORMULA_RE.finditer(txt):
        _add_formula(m.group(1) or m.group(2) or m.group(3) or "", strict_math=False)

    key_points: list[str] = []
    seen_k: set[str] = set()
    suggested_topic = ""

    for ln in txt.splitlines():
        s = ln.strip()
        if not s:
            continue
        if not suggested_topic:
            m_head = re.match(r"^#{1,3}\s+(.+)$", s)
            if m_head:
                suggested_topic = m_head.group(1).strip()[:40]
            else:
                m_ch = re.match(r"^(?:第[一二三四五六七八九十\d]+[章节讲]\s*[:：]?\s*.+)$", s)
                if m_ch:
                    suggested_topic = s[:40]

        if (
            4 <= len(s) <= 90
            and _FORMULA_OP_RE.search(s)
            and re.search(r"[A-Za-z0-9]", s)
            and not s.lower().startswith(("http://", "https://"))
        ):
            _add_formula(s, strict_math=True)

        if len(key_points) < 16 and 5 <= len(s) <= 180 and _KEYPOINT_HINT_RE.search(s):
            clean_kp = re.sub(r"^#{1,4}\s+", "", s).strip()
            if clean_kp not in seen_k:
                seen_k.add(clean_kp)
                key_points.append(clean_kp)

    digest_parts: list[str] = []
    if key_points:
        digest_parts.extend(key_points[:8])
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or len("\n".join(digest_parts)) >= 1100:
            continue
        if s not in seen_k:
            digest_parts.append(s)
    digest = "\n".join(digest_parts)[:1200]
    return {
        "formulas": formulas[:12],
        "key_points": key_points[:16],
        "suggested_topic": suggested_topic,
        "digest": digest,
    }


def preprocess_workspace_materials(workspace: KnowledgeWorkspace) -> dict:
    """对工作区内的题库、课堂笔记和板书图片做本地清洗、去重检测、公式/要点抽取与知识画像。"""
    prev_note_saved = dict(workspace.preprocess_report.get("_note_saved") or {})
    note_saved_map: dict[str, int] = {}
    all_formulas: list[str] = []
    seen_formulas: set[str] = set()
    total_keypoints = 0
    image_note_count = 0

    for n in workspace.notes:
        if n.image_data_uri:
            image_note_count += 1
        if n.raw_text.strip():
            cleaned, saved = _clean_note_text(n.raw_text)
            n.raw_text = cleaned
            note_saved_map[n.id] = max(saved, int(prev_note_saved.get(n.id, 0) or 0))
            ext = _extract_note_structure(cleaned)
            merged_kp = list(dict.fromkeys([*(n.key_points or []), *ext["key_points"]]))[:16]
            merged_fm = list(dict.fromkeys([*(n.formulas or []), *ext["formulas"]]))[:12]
            n.key_points = merged_kp
            n.formulas = merged_fm
            if not n.suggested_topic and ext["suggested_topic"]:
                n.suggested_topic = ext["suggested_topic"]
        else:
            note_saved_map[n.id] = int(prev_note_saved.get(n.id, 0) or 0)

        total_keypoints += len(n.key_points)
        for fm in n.formulas:
            if fm not in seen_formulas:
                seen_formulas.add(fm)
                all_formulas.append(fm)

    items = validate_questions(workspace.questions)
    workspace.questions = items

    dup_info = _detect_near_duplicates(items, threshold=0.80)
    dup_count = dup_info["duplicate_count"]
    chap_counter: Counter[str] = Counter()
    qtype_counter: Counter[str] = Counter()
    corpus_texts: list[str] = []

    for q in items:
        plain_stem = html_to_plain_text(q.subject_html)
        corpus_texts.append(plain_stem)
        chap_counter[(q.chapter_name or "未分类章节").strip() or "未分类章节"] += 1
        qtype_counter[(q.question_type or "单选题").strip() or "单选题"] += 1

    for n in workspace.notes:
        sample_txt = f"{n.title} {n.suggested_topic} {' '.join(n.key_points)} {n.ocr_summary} {n.raw_text[:2500]}"
        corpus_texts.append(sample_txt)

    cleaned_saved = sum(note_saved_map.values())
    top_keywords = _extract_keyphrases(corpus_texts, top_k=12)
    chapter_summary = [{"name": k, "count": v} for k, v in chap_counter.most_common(8)]
    qtype_summary = [{"name": k, "count": v} for k, v in qtype_counter.most_common(8)]

    summary_bits: list[str] = []
    if items:
        dup_txt = (
            f"（含 {dup_count} 道重复/高度相似题：精确 {dup_info['exact_duplicate_count']} · 相似 {dup_info['near_duplicate_count']}）"
            if dup_count
            else "（无重复题）"
        )
        summary_bits.append(f"校验 {len(items)} 题{dup_txt}")
    if workspace.notes:
        summary_bits.append(f"{len(workspace.notes)} 份资料（{image_note_count} 张增强板书）")
    if cleaned_saved:
        summary_bits.append(f"清洗冗余噪声 {cleaned_saved} 字符")
    if all_formulas or total_keypoints:
        summary_bits.append(f"提取 {len(all_formulas)} 条公式 / {total_keypoints} 个核心要点")

    report = {
        "ready": bool(items or workspace.notes),
        "question_count": len(items),
        "unique_question_count": dup_info["unique_question_count"],
        "duplicate_count": dup_count,
        "exact_duplicate_count": dup_info["exact_duplicate_count"],
        "near_duplicate_count": dup_info["near_duplicate_count"],
        "duplicate_pairs": dup_info["duplicate_pairs"],
        "note_count": len(workspace.notes),
        "image_note_count": image_note_count,
        "cleaned_chars_saved": cleaned_saved,
        "formula_count": len(all_formulas),
        "keypoint_count": total_keypoints,
        "formulas_preview": all_formulas[:8],
        "top_keywords": top_keywords,
        "chapter_summary": chapter_summary,
        "qtype_summary": qtype_summary,
        "summary_text": " · ".join(summary_bits) if summary_bits else "等待载入题库或课堂笔记",
        "_note_saved": note_saved_map,
    }
    workspace.preprocess_report = report
    return report


_SECTION_SPLIT_HEAD_RE = re.compile(
    r"^(?:#{1,3}\s+(.+)|((?:第[一二三四五六七八九十\d]+[章节讲课部分]|专题[一二三四五六七八九十\d]+)\s*[:：·\s]*.+))$"
)
_NUMBERED_POINT_HEAD_RE = re.compile(r"^\d{1,2}[\.、\)]\s*([^:：]{2,20})[:：]\s*(.+)$")


def _split_note_sections(note: NoteItem) -> list[dict]:
    """将多讲/多章节讲义或跨章节板书 OCR 拆分为独立的知识小节，避免跨章节公式与摘要互相污染。"""
    txt = (note.raw_text or note.ocr_summary or "").strip()
    if not txt:
        return [
            {
                "note_id": note.id,
                "note_title": note.title,
                "heading": note.suggested_topic or note.title,
                "body": "",
                "formulas": _dedupe_math_formulas(list(note.formulas or []), limit=8),
                "key_points": list(note.key_points or [])[:8],
            }
        ]

    raw_secs: list[tuple[str, list[str]]] = []
    cur_head = note.suggested_topic or note.title
    cur_lines: list[str] = []
    for ln in txt.splitlines():
        s = ln.strip()
        m = _SECTION_SPLIT_HEAD_RE.match(s) if s else None
        if m:
            if cur_lines and any(x.strip() for x in cur_lines):
                raw_secs.append((cur_head, cur_lines))
            cur_head = (m.group(1) or m.group(2) or s).strip()[:42]
            cur_lines = []
        else:
            cur_lines.append(ln)
    if cur_lines and any(x.strip() for x in cur_lines):
        raw_secs.append((cur_head, cur_lines))

    # 若整份笔记（如全章重点板书 OCR）只有一个总标题，但内部包含多条「1. 主题：内容」编号条目，则按条目拆分为独立语义块
    if len(raw_secs) <= 1:
        numbered_secs: list[tuple[str, list[str]]] = []
        for ln in txt.splitlines():
            s = ln.strip()
            mp = _NUMBERED_POINT_HEAD_RE.match(s) if s else None
            if mp:
                numbered_secs.append((mp.group(1).strip(), [s]))
        if len(numbered_secs) >= 2:
            raw_secs = numbered_secs

    if len(raw_secs) <= 1:
        ext = _extract_note_structure(txt)
        return [
            {
                "note_id": note.id,
                "note_title": note.title,
                "heading": cur_head,
                "body": (note.ocr_summary or ext["digest"] or txt)[:900],
                "formulas": _dedupe_math_formulas([*(note.formulas or []), *ext["formulas"]], limit=8),
                "key_points": list(dict.fromkeys([*(note.key_points or []), *ext["key_points"]]))[:8],
            }
        ]

    sections: list[dict] = []
    for idx, (head, lns) in enumerate(raw_secs):
        body_str = "\n".join(lns).strip()
        if not body_str:
            continue
        ext = _extract_note_structure(f"# {head}\n{body_str}")
        sections.append(
            {
                "sec_id": f"{note.id}#s{idx}",
                "note_id": note.id,
                "note_title": note.title,
                "heading": head,
                "body": (ext["digest"] or body_str)[:800],
                "formulas": ext["formulas"][:8],
                "key_points": ext["key_points"][:8],
            }
        )
    return sections


def offline_classify_and_fuse(questions: list[Question], notes: list[NoteItem], title: str = "考点智能分类") -> KnowledgeWorkspace:
    """免 API 零成本稀疏 TF-IDF 倒排索引与章节/分节笔记融合分类（支持无章节散题精准归并至已有章节）。"""
    ws_tmp = KnowledgeWorkspace(title=title, questions=list(questions), notes=list(notes))
    report = preprocess_workspace_materials(ws_tmp)
    items = ws_tmp.questions
    notes = ws_tmp.notes

    # 预计算每道题的纯文本三元组 (stem, answer, analysis)，避免在章节聚类/公式路由阶段重复正则剥离 HTML
    q_plain: dict[str, tuple[str, str, str]] = {
        q.id: (
            html_to_plain_text(q.subject_html),
            html_to_plain_text(q.answer),
            html_to_plain_text(q.analysis_html),
        )
        for q in items
    }

    all_sections: list[dict] = []
    for n in notes:
        all_sections.extend(_split_note_sections(n))

    sec_candidates = [
        (
            f"sec_{i}",
            f"{sec['heading']} {' '.join(sec['formulas'])}",
            f"{sec['body']} {' '.join(sec['key_points'])}",
        )
        for i, sec in enumerate(all_sections)
    ]
    sec_by_cid = {f"sec_{i}": sec for i, sec in enumerate(all_sections)}
    sec_index = _TfidfIndex(sec_candidates)

    _GENERIC_CHAPS = {"", "未分类章节", "未分类", "全部题目", "默认章节", "无章节", "其他"}
    groups: dict[str, list[Question]] = defaultdict(list)
    pending_uncat: list[Question] = []
    for q in items:
        chap = (q.chapter_name or "").strip()
        if chap not in _GENERIC_CHAPS:
            groups[chap].append(q)
        else:
            pending_uncat.append(q)

    # 优先将无章节散题通过预建章节 TF-IDF 倒排索引路由至已有章节专题
    still_uncat: list[Question] = []
    if pending_uncat and groups:
        chap_index = _TfidfIndex(
            [
                (
                    cname,
                    cname,
                    " ".join(
                        f"{q_plain[gq.id][0][:160]} {q_plain[gq.id][1][:60]} {q_plain[gq.id][2][:80]}"
                        for gq in gqs[:10]
                    ),
                )
                for cname, gqs in groups.items()
            ]
        )
        for q in pending_uncat:
            st, ans, ana = q_plain[q.id]
            best_chap, c_sim = chap_index.best_match(f"{st} {ans[:80]} {ana[:100]}")
            if best_chap and c_sim >= 0.03:
                groups[best_chap].append(q)
            else:
                still_uncat.append(q)
    else:
        still_uncat = pending_uncat

    truly_uncat: list[Question] = []
    if still_uncat and sec_candidates:
        for q in still_uncat:
            st, ans, ana = q_plain[q.id]
            best_sid, sim = sec_index.best_match(f"{st} {ans[:80]} {ana[:100]}")
            if best_sid and sim >= 0.08 and best_sid in sec_by_cid:
                sec = sec_by_cid[best_sid]
                groups[sec["heading"] or sec["note_title"]].append(q)
            else:
                truly_uncat.append(q)
    else:
        truly_uncat = still_uncat

    if truly_uncat:
        for cname, q_sub in _cluster_uncategorized_questions(truly_uncat, plain_cache=q_plain).items():
            groups[cname].extend(q_sub)

    topics: list[KnowledgeTopic] = []
    for idx, (tname, q_list) in enumerate(groups.items(), 1):
        t_query = f"{tname} " + " ".join(
            f"{q_plain[q.id][0][:120]} {q_plain[q.id][1][:40]}"
            for q in q_list[:12]
        )
        matched_scores = sec_index.score_all(t_query) if all_sections else {}
        matched_secs: list[dict] = []
        for s_idx, sec in enumerate(all_sections):
            h = sec["heading"]
            if h and len(h) >= 3 and (h in tname or tname in h):
                matched_secs.append(sec)
                continue
            if matched_scores.get(f"sec_{s_idx}", 0.0) >= 0.11:
                matched_secs.append(sec)

        summary_lines = [f"本考点共汇集 **{len(q_list)}** 道真题。"]
        formulas: list[str] = []
        matched_note_ids: list[str] = []
        for sec in matched_secs:
            if sec["note_id"] not in matched_note_ids:
                matched_note_ids.append(sec["note_id"])
            snippet = (sec["body"] or "\n".join(f"- {kp}" for kp in sec["key_points"][:6])).strip()[:520]
            if snippet:
                label = sec["heading"] if sec["heading"] != sec["note_title"] else sec["note_title"]
                summary_lines.append(f"**课堂讲义《{label}》精要：**\n{prettify_math_text(snippet)}")
            formulas.extend(sec["formulas"])

        # 同时保留图像板书笔记的关联（若标题匹配或单图全局重点板书）
        for n in notes:
            if n.source_type == "image" and n.image_data_uri and n.id not in matched_note_ids:
                if any(k in n.title for k in ("黑板", "板书", "重点", "总览", "公式")) or tname in n.title:
                    matched_note_ids.append(n.id)

        high_thresh = max(4, (len(items) + 2) // 3) if len(items) <= 20 else max(8, len(items) // 4)
        imp = "核心高频" if len(q_list) >= high_thresh else ("重要掌握" if len(q_list) >= 3 else "基础了解")
        topics.append(
            KnowledgeTopic(
                id=f"tp_{idx}",
                name=tname,
                importance=imp,
                summary_md="\n\n".join(summary_lines),
                formulas=_dedupe_math_formulas(formulas, limit=8),
                note_ids=matched_note_ids,
                question_ids=[q.id for q in q_list],
            )
        )

    # 若存在跨章节全局板书提取出的 note.formulas，将每条公式通过预建索引路由至最匹配专题
    if len(topics) >= 2 and notes:
        topic_index = _TfidfIndex(
            [
                (
                    tp.id,
                    tp.name,
                    " ".join(
                        f"{q_plain[qid][0][:140]} {q_plain[qid][1][:60]}"
                        for qid in tp.question_ids[:10]
                        if qid in q_plain
                    )
                    + " "
                    + tp.summary_md[:300],
                )
                for tp in topics
            ]
        )
        tp_by_id = {tp.id: tp for tp in topics}
        for n in notes:
            for nf in (n.formulas or []):
                best_tid, f_sim = topic_index.best_match(prettify_math_text(nf))
                if best_tid and f_sim >= 0.05 and best_tid in tp_by_id:
                    tp_by_id[best_tid].formulas = _dedupe_math_formulas([*tp_by_id[best_tid].formulas, nf], limit=8)

    return KnowledgeWorkspace(
        title=title,
        source_label="本地 TF-IDF 语义与笔记融合",
        questions=items,
        notes=notes,
        topics=topics,
        preprocess_report=report,
    )


def _downscale_image_data_uri(data_uri: str, max_edge: int = 1024) -> str:
    if not data_uri or "," not in data_uri:
        return data_uri
    try:
        raw = base64.b64decode(data_uri.split(",", 1)[1])
        return _encode_note_image_data_uri(raw, max_edge=max_edge, enhance=False)
    except Exception:
        return data_uri


def ai_classify_and_fuse(
    questions: list[Question],
    notes: list[NoteItem],
    profile: ModelProfile,
    *,
    title: str = "AI 考点智能融合",
    scenario: str = "standard",
    smart_fast: bool = False,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> KnowledgeWorkspace:
    """使用多模态/本地内置大模型先识图读笔记，再按考点大纲对全量题目智能分类与知识点融合。"""
    ws_tmp = KnowledgeWorkspace(title=title, questions=list(questions), notes=list(notes))
    report = preprocess_workspace_materials(ws_tmp)
    items = ws_tmp.questions
    notes = ws_tmp.notes
    client = MultimodalModelClient(profile)

    def _report(pct: int, msg: str):
        if progress_cb:
            progress_cb(pct, msg)

    sc_key = scenario if scenario in PROMPT_SCENARIO_PRESETS else "standard"
    sc_cfg = PROMPT_SCENARIO_PRESETS[sc_key]

    if smart_fast:
        # 1. 仅在模型支持视觉（VL/Vision/多模态）时对未解析的板书图片识图；纯文本讲义直接用确定性分节结构，避免跨章节混同与冗余耗时
        model_l = (profile.model or "").lower()
        supports_vision = any(k in model_l for k in ("vl", "vision", "4o", "gemini", "claude", "pixtral", "llava", "minicpm-v"))
        processed_notes: list[NoteItem] = []
        for idx, note in enumerate(notes):
            if note.ocr_summary or note.source_type != "image" or not note.image_data_uri or not supports_vision:
                processed_notes.append(note)
                continue
            _report(10 + int(20 * idx / max(1, len(notes))), f"正在用内置视觉 AI 识别课堂板书：{note.title}…")
            compact_note = NoteItem(**{**note.to_dict(), "image_data_uri": _downscale_image_data_uri(note.image_data_uri, max_edge=1024)})
            try:
                analyzed = analyze_note_item(compact_note, client)
                analyzed.image_data_uri = note.image_data_uri
                processed_notes.append(analyzed)
            except Exception:
                processed_notes.append(note)

        # 2. 用本地 TF-IDF + 分节讲义对齐建立 100% 零漏题、零跨章污染基线分组
        _report(34, "正在用 TF-IDF 语义引擎无损聚合题库与分节讲义…")
        base_ws = offline_classify_and_fuse(items, processed_notes, title=title)
        raw_topics = list(base_ws.topics)
        if len(raw_topics) > 12:
            raw_topics.sort(key=lambda t: len(t.question_ids), reverse=True)
            kept = raw_topics[:11]
            tail = raw_topics[11:]
            merged_qids = [qid for t in tail for qid in t.question_ids]
            merged_nids = list(dict.fromkeys(nid for t in tail for nid in t.note_ids))
            kept.append(
                KnowledgeTopic(
                    id="tp_12",
                    name="其他综合考点与补充练习",
                    importance="基础了解",
                    summary_md="\n\n".join(t.summary_md for t in tail[:4] if t.summary_md)[:900],
                    formulas=list(dict.fromkeys(f for t in tail for f in t.formulas))[:6],
                    note_ids=merged_nids,
                    question_ids=merged_qids,
                )
            )
            raw_topics = kept

        q_by_id = {q.id: q for q in items}
        extra_hint = f"\n附加偏好：{profile.custom_prompt}" if profile.custom_prompt else ""

        enriched_topics: list[KnowledgeTopic] = []
        for idx, tp in enumerate(raw_topics, 1):
            pct = 40 + int(54 * (idx - 1) / max(1, len(raw_topics)))
            _report(pct, f"内置 AI 正在精讲第 {idx}/{len(raw_topics)} 个考点：{tp.name}…")
            q_samples = [q_by_id[qid] for qid in tp.question_ids[:6] if qid in q_by_id]
            sample_txt = "\n".join(
                f"- [{q.question_type}] {html_to_plain_text(q.subject_html)[:115]} "
                f"[答:{html_to_plain_text(q.answer)[:45]}"
                + (f" | 析:{html_to_plain_text(q.analysis_html)[:65]}" if q.analysis_html else "")
                + "]"
                for q in q_samples
            )
            scoped_note = tp.summary_md[:600] if "课堂讲义" in tp.summary_md else ""
            scoped_formulas = "；".join(tp.formulas[:5])
            prompt = (
                f"{sc_cfg['role']}（模式：{sc_cfg['label']}）。\n"
                f"请严格围绕当前唯一考点《{tp.name}》（共 {len(tp.question_ids)} 题）撰写考前精讲，严禁混入其他章节概念或编造题干未出现的结论，严格保持「最小/最低」与「最大/最高」及不等号方向与讲义真题完全一致！{sc_cfg['instruction']}{extra_hint}\n"
                "summary_md 请用清晰的分点 Markdown（包含 `- **核心原理**：...`、`- **解题抓手**：...`、`- **高频避坑**：...`，共 140~320 字）。\n"
                '请严格只输出一个 JSON 对象（数学符号直接用 ≥、≤、×、ω、π、→ 或纯文本表达式，不要使用反斜杠转义）：\n'
                '{"name": "精准考点标题(6~18字)", "importance": "核心高频|重要掌握|基础了解", '
                '"summary_md": "- **核心原理**：...\\n- **解题抓手**：...\\n- **高频避坑**：...", '
                '"formulas": ["公式1"]}\n\n'
                f"【当前考点】{tp.name}\n"
                + (f"【本节讲义摘录】\n{scoped_note}\n" if scoped_note else "")
                + (f"【已知核心公式】{scoped_formulas}\n" if scoped_formulas else "")
                + f"【本考点配套真题】\n{sample_txt}"
            )
            raw_out = ""
            try:
                raw_out = client.chat(prompt, timeout=90.0, json_mode=True)
                obj = _extract_json_from_llm(raw_out)
                if isinstance(obj, dict):
                    cand_name = re.sub(r"^第[一二三四五六七八九十\d]+[章节讲课]\s*", "", str(obj.get("name") or "").strip())[:26]
                    orig_clean = re.sub(r"^第[一二三四五六七八九十\d]+[章节讲课]\s*", "", tp.name).strip()
                    if cand_name and (
                        not orig_clean
                        or tp.name in ("综合核心考点", "未分类章节", "全部题目")
                        or bool(_tokenize_zh(cand_name) & _tokenize_zh(orig_clean))
                    ):
                        tp.name = cand_name
                    imp_val = str(obj.get("importance") or tp.importance).strip().split("|")[0].strip()
                    if imp_val in ("核心高频", "重要掌握", "基础了解") and tp.importance != "核心高频":
                        tp.importance = imp_val
                    cand_sum = prettify_math_text(str(obj.get("summary_md") or "").strip())
                    cand_sum = re.split(r"【(?:当前考点|本节讲义|已知核心公式|本考点配套真题)】", cand_sum)[0].strip()
                    cand_sum = re.sub(r'\s*,?\s*"?formulas"?\s*:\s*\[[\s\S]*$', "", cand_sum).strip()
                    cand_sum = re.sub(r"(?m)^#\s+第[一二三四五六七八九十\d]+[章节讲课][^\n]*\n?", "", cand_sum).strip()
                    cand_sum = re.sub(r"([。！？；.!?;])\s*(-\s+\*\*)", r"\1\n\2", cand_sum)
                    if len(cand_sum) >= 20 and not cand_sum.lstrip().startswith("{"):
                        tp.summary_md = cand_sum
                    if isinstance(obj.get("formulas"), list) and obj["formulas"]:
                        tp.formulas = _dedupe_math_formulas(
                            [*(tp.formulas or []), *(str(x).strip() for x in obj["formulas"])],
                            limit=8,
                        )
            except Exception:
                if raw_out.strip():
                    m_sum = re.search(r'"summary_md"\s*:\s*"((?:[^"\\]|\\.)+)"', raw_out)
                    if m_sum:
                        recovered = prettify_math_text(m_sum.group(1).replace("\\n", "\n").replace('\\"', '"').strip())
                        if len(recovered) >= 20:
                            tp.summary_md = recovered
                    else:
                        cleaned_out = prettify_math_text(re.sub(r"```[a-zA-Z]*", "", raw_out).replace("```", "").strip())
                        if len(cleaned_out) >= 24 and not cleaned_out.lstrip().startswith("{"):
                            tp.summary_md = cleaned_out[:1000]
            enriched_topics.append(tp)

        _report(98, f"内置 AI 已完成 {len(items)} 题 / {len(enriched_topics)} 个考点的精讲重组！")
        return KnowledgeWorkspace(
            title=title,
            source_label=f"内置 AI ({profile.model})",
            questions=items,
            notes=processed_notes,
            topics=enriched_topics,
            preprocess_report=report,
        )

    # 1. 多模态识别/提炼未分析的笔记
    processed_notes: list[NoteItem] = []
    for idx, note in enumerate(notes):
        if note.ocr_summary or (note.source_type != "image" and not note.raw_text.strip()):
            processed_notes.append(note)
            continue
        _report(10 + int(25 * idx / max(1, len(notes))), f"正在用多模态模型解析课堂笔记：{note.title}…")
        processed_notes.append(analyze_note_item(note, client))

    notes_digest = "\n".join(
        f"- 笔记ID={n.id} | 标题={n.title} | 建议考点={n.suggested_topic} | 精要={(n.ocr_summary or n.raw_text)[:360]} | 公式={'; '.join(n.formulas[:4])}"
        for n in processed_notes
    ) or "（暂无导入外部课堂笔记，请根据题目内容自身知识体系按核心考点归纳分类）"

    # 2. 构建统一考点大纲（对全题库按步长分层抽样，避免前 30 题偏置）
    _report(38, "正在综合课堂笔记与题库结构生成考点知识大纲…")
    if len(items) <= 36:
        sample_items = items
    else:
        step = len(items) / 36.0
        sample_items = [items[min(len(items) - 1, int(i * step))] for i in range(36)]
    sample_qs = "\n".join(_question_brief(q) for q in sample_items)
    extra_hint = f"\n用户附加要求：{profile.custom_prompt}" if profile.custom_prompt else ""
    outline_prompt = (
        f"你是一位擅长考前复习整理的名师，请结合【课堂笔记摘要】与【题库抽样】，设计一套清晰、互相不重叠的考试【考点知识大纲】（建议 4~14 个考点）。{extra_hint}\n"
        "请严格只输出一个 JSON 对象：\n"
        '{"topics": [{"name": "考点名称（简洁明确）", "importance": "核心高频|重要掌握|基础了解", '
        '"summary_md": "融合对应课堂笔记与考题规律的考点核心精要总结（Markdown）", '
        '"formulas": ["关键公式或核心结论1"], "note_ids": ["匹配笔记ID"]}]} \n\n'
        f"【课堂笔记摘要】\n{notes_digest}\n\n【题库抽样（共 {len(items)} 题）】\n{sample_qs}"
    )
    outline_raw = client.chat(outline_prompt, timeout=120.0)
    outline_obj = _extract_json_from_llm(outline_raw)
    raw_topics = outline_obj.get("topics") if isinstance(outline_obj, dict) else outline_obj
    if not isinstance(raw_topics, list) or not raw_topics:
        raise RuntimeError("模型未能生成有效考点大纲，请检查模型名称或切换文本/视觉能力更强的模型")

    topics: list[KnowledgeTopic] = []
    seen_names: set[str] = set()
    valid_note_ids = {n.id for n in processed_notes}
    for idx, rt in enumerate(raw_topics, 1):
        if not isinstance(rt, dict):
            continue
        t = KnowledgeTopic.from_dict(
            {
                "id": f"tp_{idx}",
                "name": rt.get("name") or f"考点 {idx}",
                "importance": rt.get("importance") or "重要掌握",
                "summary_md": rt.get("summary_md") or "",
                "formulas": rt.get("formulas") or [],
                "note_ids": [nid for nid in (rt.get("note_ids") or []) if nid in valid_note_ids],
                "question_ids": [],
            }
        )
        if t.name not in seen_names:
            seen_names.add(t.name)
            topics.append(t)

    if not topics:
        raise RuntimeError("模型未能生成有效考点大纲结构，请重试或切换其他模型")

    topic_names = [t.name for t in topics]
    topic_by_name = {t.name: t for t in topics}

    # 3. 批量智能分类全量题目（严格保证不丢一题）
    batch_size = max(5, profile.batch_size)
    assigned_map: dict[str, str] = {}
    total_batches = (len(items) + batch_size - 1) // batch_size

    for b_idx in range(total_batches):
        chunk = items[b_idx * batch_size : (b_idx + 1) * batch_size]
        pct = 45 + int(45 * b_idx / max(1, total_batches))
        _report(pct, f"正在按考点智能分类第 {b_idx + 1}/{total_batches} 批题目（{len(chunk)} 题）…")
        q_lines = "\n".join(_question_brief(q) for q in chunk)
        cls_prompt = (
            "请将下面每一道题精确分配到给定的【候选考点列表】中最匹配的一项。\n"
            f"候选考点列表：{json.dumps(topic_names, ensure_ascii=False)}\n"
            '请严格只输出 JSON：{"assignments": {"题目ID": "候选考点名称"}}\n\n'
            f"【待分类题目】\n{q_lines}"
        )
        try:
            cls_raw = client.chat(cls_prompt, timeout=120.0)
            cls_obj = _extract_json_from_llm(cls_raw)
            assigns = cls_obj.get("assignments") if isinstance(cls_obj, dict) else {}
            if isinstance(assigns, dict):
                for qid, tname in assigns.items():
                    qid_s = str(qid).strip()
                    tname_s = str(tname).strip()
                    if tname_s in topic_by_name:
                        assigned_map[qid_s] = tname_s
        except Exception:
            pass

    # 兜底：任何未被精确映射的题目按 TF-IDF 语义匹配至最相近考点，决不静默丢弃
    topic_candidates = [
        (t.name, f"{t.name} {' '.join(t.formulas)}", t.summary_md)
        for t in topics
    ]
    for q in items:
        target_name = assigned_map.get(q.id)
        if not target_name or target_name not in topic_by_name:
            q_txt = f"{q.chapter_name} {html_to_plain_text(q.subject_html)} {html_to_plain_text(q.answer)[:60]}"
            matched_t, _sim = _tfidf_match_best(q_txt, topic_candidates)
            target_name = matched_t or topic_names[0]
        topic_by_name[target_name].question_ids.append(q.id)

    non_empty_topics = [t for t in topics if t.question_ids or t.note_ids]
    _report(96, f"已完成 {len(items)} 道题目与 {len(processed_notes)} 份笔记的多模态考点融合！")
    return KnowledgeWorkspace(
        title=title,
        source_label=f"{profile.provider}:{profile.model}",
        questions=items,
        notes=processed_notes,
        topics=non_empty_topics or topics,
        preprocess_report=report,
    )


def _clean_tutor_reply(text: str) -> str:
    s = prettify_math_text((text or "").strip())
    s = re.sub(r"^(?:当然[，,！!]*|好的[，,！!]*|没问题[，,！!]*)?(?:我来|让我|下面)(?:为你|给同学|详细)?(?:解释|讲解|拆解|分析)[^。\n]*[。：:]\s*", "", s)
    s = re.sub(r"\n+(?:这样[，,]?同学们?就[^\n]+|希望(?:以上|这)[^\n]+)$", "", s).strip()
    return s


def explain_question_with_ai(
    question: Question,
    topic: KnowledgeTopic | None,
    notes: list[NoteItem],
    profile: ModelProfile,
    *,
    follow_up: str = "",
    history: list[dict] | None = None,
) -> dict:
    """单题大白话费曼精讲 + 支持连续追问答疑。"""
    client = MultimodalModelClient(profile)
    stem = prettify_math_text(html_to_plain_text(question.subject_html)[:500])
    opts_lines = "\n".join(
        f"  {'✅' if o.is_true else '  '} {chr(65 + i)}. {prettify_math_text(html_to_plain_text(o.html)[:120])}"
        for i, o in enumerate(question.options[:8])
    )
    ans = prettify_math_text(html_to_plain_text(question.answer)[:200])
    ana = prettify_math_text(html_to_plain_text(question.analysis_html)[:300])

    topic_ctx = ""
    if topic:
        f_txt = "；".join(topic.formulas[:6])
        topic_ctx = f"\n所属考点：{topic.name}\n考点要点：{(topic.summary_md or '')[:360]}" + (f"\n核心公式：{f_txt}" if f_txt else "")
        # 注入与当前考点匹配的讲义小节原文（如分贝公式、易错警示），杜绝追问时脱离物理/数学定义胡编
        t_q = f"{topic.name} {stem}"
        for n in notes:
            if topic.note_ids and n.id not in topic.note_ids:
                continue
            for sec in _split_note_sections(n):
                _bid, sim = _tfidf_match_best(t_q, [("s", f"{sec['heading']} {' '.join(sec['formulas'])}", sec["body"])])
                if sim >= 0.08 or (sec["heading"] and sec["heading"] in topic.name):
                    topic_ctx += f"\n讲义原文依据：{prettify_math_text(sec['body'][:260])}"
                    break

    hist_txt = ""
    if history:
        turns = [f"{'同学追问' if h.get('role') == 'user' else 'AI 助教'}：{str(h.get('content') or '')[:260]}" for h in history[-4:]]
        hist_txt = "\n\n【此前对话】\n" + "\n".join(turns)

    user_ask = (follow_up or "").strip()
    if user_ask:
        task_instruction = (
            f"现在同学针对这道题追问：「{user_ask}」。\n"
            "请严格依据上方【核心公式】与【讲义原文依据】给出科学准确的数学/物理本质解释，再配一个贴切的生活比喻（严禁违背数学定义瞎编数值！），不要寒暄，控制在 140~280 字。"
        )
    else:
        task_instruction = (
            "请直接切入正题（不要寒暄），用通俗透彻的大白话给同学讲透这道题，严格按以下 3 个小标题输出（共 160~300 字）：\n"
            "### 1. 为什么选这个答案\n"
            "结合核心公式与参考解析线索，一步步把具体换算和计算过程写清楚。\n"
            "### 2. 考场最易踩的坑\n"
            "只点破本题最典型的 1~2 个设错陷阱，**严禁把错误选项 A/B/C 逐条抄一遍说“不是某数”**！\n"
            "### 3. 一句口诀秒记\n"
            "总结一句 12~24 字对仗好记的通用做题方法口诀（例如“分贝除十作十幂，二底对数乘带宽”，严禁直接复读本题原数字！）。"
        )

    prompt = (
        "你是一位极其擅长把大学专业课讲得通透好懂的金牌助教。\n"
        f"【题目 ({question.question_type})】\n{stem}\n"
        + (f"【选项（✅ 为正确答案）】\n{opts_lines}\n" if opts_lines else "")
        + f"【标准答案】{ans}\n"
        + (f"【参考解析线索】{ana}\n" if ana else "")
        + topic_ctx
        + hist_txt
        + f"\n\n{task_instruction}"
    )
    reply = _clean_tutor_reply(client.chat(prompt, timeout=90.0))
    return {
        "ok": True,
        "answer_md": reply or "（模型未返回内容，请重试）",
        "model": profile.model,
    }


def _simplify_trivial_mul(expr: str) -> str:
    """化简小模型偶发输出的未计算简单乘法（如 '2 * 1000 Hz' -> '2000 Hz'）。"""
    def _repl(m: re.Match) -> str:
        try:
            a = float(m.group(1))
            b = float(m.group(2))
            unit = m.group(3) or ""
            prod = a * b
            val_s = str(int(prod)) if prod.is_integer() else f"{prod:g}"
            return f"{val_s}{unit}"
        except Exception:
            return m.group(0)

    return re.sub(r"\b(\d+(?:\.\d+)?)\s*[*×]\s*(\d+(?:\.\d+)?)(\s*(?:Hz|kHz|MHz|kbps|Mbps|bit/s|s|ms|dB))?\b", _repl, expr)


def _is_sane_variant(stem: str, corr: str, dists: list[str], ana: str) -> bool:
    """确定性校验 AI 命制的变式题：拦截问法与选项类型错位、算式不等号自相矛盾、或答案未出现在解析结论中的废题。"""
    if not stem or not corr or len(dists) < 2:
        return False
    # 1. 题干问“会发生什么/说明什么”但选项却是纯数值+单位 -> 题干选项错位
    corr_is_num_unit = bool(re.match(r"^[\d./+\-\s]+(?:Hz|kHz|MHz|GHz|bit/s|bps|kbps|Mbps|s|ms|μs|dB|%)?$", corr, re.I))
    if corr_is_num_unit and re.search(r"会发生什么|说明什么|意味着什么|属于哪种现象", stem):
        return False
    # 2. 校验解析中显式写出的数值大小比较是否成立（如拦截 "300 Hz < 2 × 100 = 200 Hz"）
    for m in re.finditer(
        r"(\d+(?:\.\d+)?)\s*(?:Hz|kHz|MHz|kbps|bps|s|ms|dB)?\s*([<>≤≥])\s*(?:\d+(?:\.\d+)?\s*[×*]\s*\d+(?:\.\d+)?\s*=\s*)?(\d+(?:\.\d+)?)",
        ana,
    ):
        # 若两侧单位不同（如 kHz 与 Hz 混写）跳过简单数值比对
        seg = m.group(0)
        units_found = {u.lower() for u in re.findall(r"kHz|MHz|Hz|kbps|Mbps|bps|ms|s|dB", seg, re.I)}
        if len(units_found) > 1:
            continue
        lhs, op, rhs = float(m.group(1)), m.group(2), float(m.group(3))
        if (op == "<" and not (lhs < rhs)) or (op == ">" and not (lhs > rhs)) or (op == "≤" and not (lhs <= rhs)) or (op == "≥" and not (lhs >= rhs)):
            return False
    # 2b. 校验解析中显式写出的简单乘法与 10^(dB/10) 幂换算是否正确
    for m_pow in re.finditer(r"10\^\(?(\d+)\s*/\s*10\)?\s*=\s*(\d+)", ana):
        exp_num, val_num = int(m_pow.group(1)), int(m_pow.group(2))
        if exp_num % 10 == 0 and 0 <= exp_num <= 120 and (10 ** (exp_num // 10)) != val_num:
            return False
    for m_mul in re.finditer(r"(?<![.\d])(\d+(?:\.\d+)?)\s*[×*]\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)(?![.\d])", ana):
        a_v, b_v, c_v = float(m_mul.group(1)), float(m_mul.group(2)), float(m_mul.group(3))
        if a_v * b_v > 0 and abs(a_v * b_v - c_v) / max(1.0, a_v * b_v) > 0.06:
            return False
    # 3. 若正确选项含具体数字且解析中也含计算数字，正确选项的核心数字必须在解析中出现过
    corr_nums = re.findall(r"\d+(?:\.\d+)?", corr)
    ana_nums = re.findall(r"\d+(?:\.\d+)?", ana)
    if corr_nums and len(ana_nums) >= 2:
        if not any(cn in ana_nums for cn in corr_nums):
            return False
    return True


def generate_practice_variants_with_ai(
    topic: KnowledgeTopic,
    sample_questions: list[Question],
    profile: ModelProfile,
    *,
    count: int = 2,
) -> list[Question]:
    """根据当前考点的知识点与原题规律，举一反三生成互斥准确、答案均衡分布且经确定性验算的新变式练习题。"""
    n_want = max(1, min(4, int(count or 2)))
    client = MultimodalModelClient(profile)
    sample_stems_norm = [
        re.sub(r"[\s\W_]+", "", html_to_plain_text(q.subject_html).lower())
        for q in sample_questions
    ]
    samples = "\n".join(
        f"- ({q.question_type}) {html_to_plain_text(q.subject_html)[:140]}"
        for q in sample_questions[:4]
    )
    formulas = "；".join(topic.formulas[:5])
    req_count = n_want + 1  # 多生成 1 道备选题，供确定性质量校验优中选优
    prompt = (
        f"你是一位严谨的高校命题老师。请围绕考点《{topic.name}》全新命制 {req_count} 道彼此不同的「举一反三变式练习题」（单选题）。\n"
        "命题铁律：\n"
        "1. 题干必须明确提问具体物理量数值、正确数学表达式或唯一正确专业结论（例如“最小采样频率 fs 为多少？”、“最大信道容量 C 为多少？”、“输出频谱等于？”；严禁出“是否能…”或“会发生什么”这类模糊问法，题干末尾严禁附带答案或出现“原题”字样）！\n"
        "2. 必须先在 analysis 字段中一步步代入公式算出准确结果，再把与 analysis 最终结果完全一致的答案填入 correct_option！\n"
        "3. 所有选项算式须化简为最终数值并带一致单位，三个 distractors 必须与 correct_option 互斥且各不相同。\n"
        f"考点精要：{(topic.summary_md or '')[:320]}\n"
        + (f"核心公式：{formulas}\n" if formulas else "")
        + (f"已有题目参考（请换新数值如 6kHz/12kHz/5kHz/S/N=31 等计算，严禁照抄原题数值）：\n{samples}\n\n" if samples else "\n")
        + f"请严格只输出一个 JSON 对象，variants 列表内包含 {req_count} 个完整的题目对象：\n"
        '{"variants": [\n'
        '  {"question_type": "单选题", "stem": "第1道换新数值正向代入公式求解题干", "analysis": "分步代入公式推导计算", "correct_option": "正确计算结果", "distractors": ["错解1", "错解2", "错解3"]},\n'
        '  {"question_type": "单选题", "stem": "第2道换另一组新数值或考查核心性质表达式题干", "analysis": "分步代入公式推导计算", "correct_option": "正确计算结果", "distractors": ["错解1", "错解2", "错解3"]}\n'
        "]}"
    )

    out: list[Question] = []
    seen_stems: set[str] = set(sample_stems_norm)

    for attempt in range(2):
        if len(out) >= n_want:
            break
        try:
            raw = client.chat(prompt, timeout=90.0, json_mode=True)
            obj = _extract_json_from_llm(raw)
        except Exception:
            if attempt == 1 and not out:
                raise RuntimeError("AI 未生成有效的变式练习题 JSON，请重试")
            continue
        if isinstance(obj, dict):
            raw_list = obj.get("variants") or obj.get("questions") or obj.get("items") or ([obj] if (obj.get("stem") or obj.get("question")) else [])
        elif isinstance(obj, list):
            raw_list = obj
        else:
            raw_list = []
        if not isinstance(raw_list, list) or not raw_list:
            if attempt == 1 and not out:
                raise RuntimeError("AI 未生成有效的变式练习题 JSON，请重试")
            continue

        for v_idx, item in enumerate(raw_list[: req_count + 2]):
            if len(out) >= n_want or not isinstance(item, dict):
                continue
            stem = prettify_math_text(str(item.get("stem") or item.get("question") or item.get("content") or item.get("title") or "").strip())
            stem = re.sub(r"\s*\|\s*答[:：].*$", "", stem).strip()
            stem = re.sub(r"^原题[^，,。；;]*[，,。；;]\s*", "", stem).strip()
            if not stem:
                continue
            stem_fp = re.sub(r"[\s\W_]+", "", stem.lower())
            if stem_fp in seen_stems:
                continue

            qtype = str(item.get("question_type") or "单选题").strip()
            ana_clean = prettify_math_text(str(item.get("analysis") or "").strip())

            if item.get("correct_option") is not None and isinstance(item.get("distractors"), list):
                corr = _simplify_trivial_mul(prettify_math_text(re.sub(r"^\s*[A-H][.、．)\）:：]\s*", "", str(item["correct_option"])).strip()))
                dists: list[str] = []
                seen_opt = {corr.lower()}
                corr_cjk_only = bool(re.search(r"[\u4e00-\u9fff]{2,}", corr) and not re.search(r"\d", corr))
                for d in item.get("distractors") or []:
                    dc = _simplify_trivial_mul(prettify_math_text(re.sub(r"^\s*[A-H][.、．)\）:：]\s*", "", str(d)).strip()))
                    if not dc or dc.lower() in seen_opt:
                        continue
                    if corr_cjk_only and len(dc) >= 2 and (dc in corr or corr in dc):
                        continue
                    seen_opt.add(dc.lower())
                    dists.append(dc)
                if not _is_sane_variant(stem, corr, dists, ana_clean):
                    continue
                total_slots = min(4, 1 + len(dists))
                pos = (sum(ord(c) for c in stem[:12]) + len(out) + 1) % total_slots
                chosen_dists = dists[: total_slots - 1]
                ordered = chosen_dists[:pos] + [corr] + chosen_dists[pos:]
                ans_raw = chr(ord("A") + pos)
                opts = [Option(is_true=(i == pos), html=html_lib.escape(txt)) for i, txt in enumerate(ordered)]
            else:
                # 兼容旧式 options + answer 返回结构
                raw_opts = item.get("options") or []
                ans_raw = str(item.get("answer") or "A").strip()
                ans_letters = set(re.findall(r"[A-H]", ans_raw.upper()))
                opts = []
                for idx_o, otxt in enumerate(raw_opts[:6]):
                    clean_o = _simplify_trivial_mul(prettify_math_text(re.sub(r"^\s*[A-H][.、．)\）:：]\s*", "", str(otxt)).strip()))
                    if clean_o:
                        opts.append(Option(is_true=(chr(ord("A") + idx_o) in ans_letters), html=html_lib.escape(clean_o)))
                if opts and not any(o.is_true for o in opts):
                    opts[0].is_true = True
                    ans_raw = "A"

            seen_stems.add(stem_fp)
            out.append(
                Question(
                    id=f"ai_var_{uuid.uuid4().hex[:8]}",
                    question_type=qtype or ("单选题" if opts else "简答题"),
                    subject_html=f"<p>{html_lib.escape(stem)}</p>",
                    answer=ans_raw or "见解析",
                    has_options=bool(opts),
                    options=opts,
                    subject_name="AI 变式加练",
                    chapter_name=topic.name,
                    analysis_html=f"<p>{html_lib.escape(ana_clean)}</p>" if ana_clean else "",
                    is_choice=bool(opts),
                )
            )
    if not out:
        raise RuntimeError("生成的变式题未通过严谨性校验，请重试")
    return validate_questions(out)


def build_workbench_handoff_pack(
    workspace: KnowledgeWorkspace,
    custom_prompt: str = "",
    scenario: str = "standard",
) -> dict:
    """对笔记与题库完成预处理（清洗/去重/公式要点抽取/图像增强）并生成按场景定制的一键填入/复制提示词数据包。"""
    items = validate_questions(workspace.questions)
    if not items:
        raise ValueError("请先载入题库后再生成 AI 整理指令")

    report = preprocess_workspace_materials(workspace)
    items = workspace.questions
    handoff_dir = get_handoff_dir()
    image_paths: list[str] = []
    attachments: list[dict[str, str]] = []
    note_lines: list[str] = []

    for idx, n in enumerate(workspace.notes, 1):
        img_note = ""
        if n.image_data_uri and "," in n.image_data_uri:
            fname = f"note_{idx:02d}_{safe_archive_segment(n.title)}.jpg"
            fp = handoff_dir / fname
            b64_data = n.image_data_uri.split(",", 1)[1]
            fp.write_bytes(base64.b64decode(b64_data))
            image_paths.append(str(fp))
            img_note = f"（增强清晰版板书图片已自动附带/导出：{fname}）"
            if len(attachments) < 6:
                attachments.append({"name": fname, "mime": "image/jpeg", "b64": b64_data})

        meta_parts: list[str] = []
        if n.formulas:
            meta_parts.append("提炼公式：" + "；".join(n.formulas[:6]))
        if n.key_points:
            meta_parts.append("核心要点：" + "；".join(n.key_points[:6]))
        body = (n.ocr_summary or n.raw_text or "").strip()[:1400]
        meta_block = ("\n".join(f"- {mp}" for mp in meta_parts) + "\n") if meta_parts else ""
        note_lines.append(f"### 笔记 {idx}：《{n.title}》{img_note}\n{meta_block}{body or '（见对应板书照片）'}")

    # 根据题库规模自适应分配每题字数预算，保证整份提示词可直接填入主流网页对话输入栏
    n_qs = len(items)
    if n_qs <= 80:
        stem_lim, opt_lim, ans_lim, include_opts = 180, 32, 70, True
    elif n_qs <= 200:
        stem_lim, opt_lim, ans_lim, include_opts = 110, 0, 45, False
    else:
        stem_lim, opt_lim, ans_lim, include_opts = 68, 0, 30, False

    q_lines: list[str] = []
    for idx, q in enumerate(items, 1):
        stem = html_to_plain_text(q.subject_html)[:stem_lim].replace("\n", " ")
        ans = html_to_plain_text(q.answer)[:ans_lim].replace("\n", " ")
        chap = (q.chapter_name or "未分类").strip()
        opts_txt = ""
        if include_opts and q.options:
            opts_txt = " | 选:" + "/".join(html_to_plain_text(o.html)[:opt_lim].replace("\n", " ") for o in q.options[:4])
        q_lines.append(f"[Q{idx}] ({q.question_type}|{chap}) {stem}{opts_txt} [答:{ans}]")

    chap_brief = "、".join(f"{c['name']}({c['count']})" for c in report.get("chapter_summary", [])[:6]) or "未按章节划分"
    qtype_brief = "、".join(f"{t['name']}({t['count']})" for t in report.get("qtype_summary", [])[:6])
    kw_brief = "、".join(report.get("top_keywords", [])[:10]) or "待归纳"
    fm_brief = "；".join(report.get("formulas_preview", [])[:6])

    preprocess_block = (
        "## 材料预处理画像\n"
        f"- 题库规模：共 {n_qs} 题（唯一题干 {report['unique_question_count']} 题"
        + (f"，含 {report['duplicate_count']} 道相似重复题，归类时可合并讲解并保留全部题号" if report["duplicate_count"] else "")
        + "）\n"
        f"- 章节分布：{chap_brief}\n"
        f"- 题型构成：{qtype_brief}\n"
        f"- 高频考点词：{kw_brief}\n"
        + (f"- 笔记预提取公式/结论：{fm_brief}\n" if fm_brief else "")
    )

    sc_key = scenario if scenario in PROMPT_SCENARIO_PRESETS else "standard"
    sc_cfg = PROMPT_SCENARIO_PRESETS[sc_key]
    extra = f"\n用户附加整理偏好：{custom_prompt.strip()}" if (custom_prompt or "").strip() else ""
    header_prompt = (
        f"{sc_cfg['role']}（整理模式：{sc_cfg['label']}）。我已完成全部资料预处理，请把下面【课堂笔记】与【共 {n_qs} 道考题（编号 Q1~Q{n_qs}）】"
        f"融合整理为按【核心考点】归纳的「先知识点精讲、后紧接对应真题」复习结构。\n"
        f"重点整理要求：{sc_cfg['instruction']}{extra}\n"
        "请严格输出一个 ```json ... ``` 代码块，格式如下（questions 数组里填题号如 \"Q1\"、\"Q2-Q8\"，请覆盖全部题目）：\n"
        "```json\n"
        '{"topics": [\n'
        '  {"name": "考点名称", "importance": "核心高频|重要掌握|基础了解",\n'
        '   "summary_md": "融合课堂笔记的考点精要讲解（Markdown）",\n'
        '   "formulas": ["关键公式或口诀"],\n'
        '   "questions": ["Q1", "Q2-Q5"]}\n'
        "]}\n"
        "```\n\n"
        f"{preprocess_block}\n"
        "## 一、课堂笔记与板书资料\n"
        + ("\n\n".join(note_lines) if note_lines else "（本次未导入额外笔记，请直接提炼各考点核心原理、易错辨析与记忆口诀）")
    )

    full_q_section = "\n\n## 二、题库全量摘要\n" + "\n".join(q_lines)
    prompt_text = header_prompt + full_q_section

    bundle_md = handoff_dir / "待整理题库与课堂笔记.md"
    bundle_md.write_text(prompt_text, encoding="utf-8")

    # 若超大规模题库使直填文本超过 26,000 字符，同时附上完整 .md 附件并在输入框填入紧凑直读版本
    chat_prompt_text = prompt_text
    if len(prompt_text) > 26000 or n_qs > 200:
        md_b64 = base64.b64encode(prompt_text.encode("utf-8")).decode("ascii")
        attachments.append({"name": "待整理题库与课堂笔记.md", "mime": "text/markdown", "b64": md_b64})
        compact_lines: list[str] = []
        used = 0
        for line in q_lines:
            short_line = line[:78]
            if used + len(short_line) + 1 > 16000:
                compact_lines.append(f"...（其余题目见同步附带的「待整理题库与课堂笔记.md」，请覆盖 Q1~Q{n_qs} 全部题号）")
                break
            compact_lines.append(short_line)
            used += len(short_line) + 1
        chat_prompt_text = (
            header_prompt
            + "\n\n> 注：题库较大，完整题干文件「待整理题库与课堂笔记.md」已自动随本消息附带（如下未截断列表供速览）。\n\n## 二、题库速览索引\n"
            + "\n".join(compact_lines)
        )

    inst_txt = handoff_dir / "WorkBuddy一键指令.txt"
    inst_txt.write_text(
        "请打开 WorkBuddy / 通义千问，软件已自动将预处理后的「待整理题库与课堂笔记.md」与增强板书图填入对话，"
        "您只需按 Enter 回车发送，完成后点击『② 提取 AI 回复并生成考点树』即可。",
        encoding="utf-8",
    )
    return {
        "handoff_dir": str(handoff_dir),
        "bundle_md": str(bundle_md),
        "image_paths": image_paths,
        "attachments": attachments,
        "prompt_text": prompt_text,
        "chat_prompt_text": chat_prompt_text,
        "preprocess_report": report,
        "scenario": sc_key,
        "scenario_label": sc_cfg["label"],
        "question_count": n_qs,
        "note_count": len(workspace.notes),
    }


def _expand_question_refs(refs: object, items: list[Question]) -> list[str]:
    """解析 'Q1' / 'Q1-Q5' / '1~4' / '#3' / '第3题' / 原题 ID，返回规范 Question.id 列表。"""
    id_set = {q.id for q in items}
    idx_to_id = {i: q.id for i, q in enumerate(items, 1)}
    tokens = refs if isinstance(refs, list) else re.split(r"[,，;；\s]+", str(refs or ""))
    out: list[str] = []

    def _add_idx(n: int):
        qid = idx_to_id.get(n)
        if qid and qid not in out:
            out.append(qid)

    for raw in tokens:
        s = str(raw or "").strip()
        if not s:
            continue
        if s in id_set and s not in out:
            out.append(s)
            continue
        if s.isdigit():
            _add_idx(int(s))
            continue
        matched = False
        for m in _Q_REF_TOKEN_RE.finditer(s):
            matched = True
            if m.group(1) and m.group(2):
                a, b = int(m.group(1)), int(m.group(2))
                lo, hi = min(a, b), max(a, b)
                for n in range(lo, hi + 1):
                    _add_idx(n)
            else:
                num = m.group(1) or m.group(3) or m.group(4)
                if num:
                    _add_idx(int(num))
        if not matched and "-" in s:
            parts = [p.strip() for p in s.split("-", 1)]
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                lo, hi = min(int(parts[0]), int(parts[1])), max(int(parts[0]), int(parts[1]))
                for n in range(lo, hi + 1):
                    _add_idx(n)
    return out


def parse_external_assistant_reply(
    raw_text: str,
    questions: list[Question],
    notes: list[NoteItem],
    *,
    title: str = "AI 考点智能融合",
    source_label: str = "千问/WorkBuddy 智能体融合",
) -> KnowledgeWorkspace:
    """容错解析通义千问 / 腾讯元宝 / WorkBuddy / DeepSeek 的 JSON 或 Markdown 回复，严格保证不丢一题。"""
    items = validate_questions(questions)
    if not items:
        raise ValueError("当前尚未载入题库，无法映射 AI 分类结果")
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("未获取到 AI 回复内容，请先复制或生成 AI 的分类回复")

    topics: list[KnowledgeTopic] = []
    parsed_json = None
    try:
        parsed_json = _extract_json_from_llm(text)
    except Exception:
        parsed_json = None

    raw_topics = None
    if isinstance(parsed_json, dict) and isinstance(parsed_json.get("topics"), list):
        raw_topics = parsed_json["topics"]
    elif isinstance(parsed_json, list):
        raw_topics = parsed_json

    if isinstance(raw_topics, list) and raw_topics:
        for idx, rt in enumerate(raw_topics, 1):
            if not isinstance(rt, dict):
                continue
            qids = _expand_question_refs(rt.get("questions") or rt.get("question_ids") or [], items)
            t = KnowledgeTopic.from_dict(
                {
                    "id": f"tp_{idx}",
                    "name": rt.get("name") or f"考点 {idx}",
                    "importance": rt.get("importance") or "重要掌握",
                    "summary_md": rt.get("summary_md") or rt.get("summary") or "",
                    "formulas": rt.get("formulas") or [],
                    "note_ids": [],
                    "question_ids": qids,
                }
            )
            topics.append(t)
    else:
        sections = re.split(r"(?m)^#{2,3}\s+", text)
        for sec in sections:
            sec = sec.strip()
            if not sec or "\n" not in sec:
                continue
            head, body = sec.split("\n", 1)
            tname = re.sub(r"^(?:\d+[.、)）]\s*|考点[一二三四五六七八九十\d]+[：:.]?\s*)", "", head).strip()
            tname = re.sub(r"\[(?:核心高频|重要掌握|基础了解)\]", "", tname).strip()
            if not tname or len(tname) > 48:
                continue
            qids = _expand_question_refs(re.findall(r"Q\d+(?:\s*[-~]\s*Q?\d+)?|第\s*\d+\s*题|#\d+", body), items)
            imp = "核心高频" if "高频" in head else ("基础了解" if "基础" in head else "重要掌握")
            topics.append(
                KnowledgeTopic(
                    id=f"tp_{len(topics) + 1}",
                    name=tname,
                    importance=imp,
                    summary_md=body.strip()[:1200],
                    formulas=[],
                    note_ids=[],
                    question_ids=qids,
                )
            )

    if not topics:
        raise ValueError("未能从回复中识别出考点结构（建议点击助手弹窗的『① 填入指令』生成规范格式后重试）")

    seen_qids: set[str] = set()
    for t in topics:
        dedup = []
        for qid in t.question_ids:
            if qid not in seen_qids:
                seen_qids.add(qid)
                dedup.append(qid)
        t.question_ids = dedup

    topic_names = [t.name for t in topics]
    topic_by_name = {t.name: t for t in topics}
    topic_index = _TfidfIndex([(t.name, f"{t.name} {' '.join(t.formulas)}", t.summary_md) for t in topics])
    for q in items:
        if q.id in seen_qids:
            continue
        q_txt = f"{q.chapter_name} {html_to_plain_text(q.subject_html)} {html_to_plain_text(q.answer)[:60]}"
        best_name, _sim = topic_index.best_match(q_txt)
        topic_by_name[best_name or topic_names[0]].question_ids.append(q.id)

    note_index = _TfidfIndex(
        [(n.id, f"{n.title} {n.suggested_topic}", f"{n.ocr_summary} {' '.join(n.key_points)} {n.raw_text[:1000]}") for n in notes]
    )
    for t in topics:
        t_query = f"{t.name} {t.summary_md} {' '.join(t.formulas)}"
        note_scores = note_index.score_all(t_query) if notes else {}
        matched: list[str] = []
        for n in notes:
            if t.name in n.title or n.title in t.name or t.name == n.suggested_topic or note_scores.get(n.id, 0.0) >= 0.10:
                matched.append(n.id)
        t.note_ids = matched

    non_empty = [t for t in topics if t.question_ids or t.note_ids]
    return KnowledgeWorkspace(
        title=title,
        source_label=source_label,
        questions=items,
        notes=notes,
        topics=non_empty or topics,
    )


def _render_single_question_html(q: Question, global_q_idx: int, variant: str) -> str:
    stem_rendered, stem_rich = _render_text_or_html(q.subject_html)
    stem_cls = "content rich" if stem_rich else "content"

    opt_parts: list[str] = []
    if q.has_options and q.options:
        for o_idx, opt in enumerate(q.options):
            opt_rendered, opt_rich = _render_text_or_html(opt.html)
            is_correct = bool(opt.is_true and variant == "withAnswersRed")
            label = f'<span class="option-label">{chr(65 + o_idx)}.</span>' if q.is_choice else ""
            cls = "option correct" if is_correct else "option"
            body_cls = "option-body" + (" labeled" if label else "") + (" rich" if opt_rich else "")
            opt_parts.append(f'<div class="{cls}">{label}<div class="{body_cls}">{opt_rendered}</div></div>')

    answer_block = ""
    if variant != "withoutAnswers":
        ans_rendered, ans_rich = _render_text_or_html(q.answer)
        ans_cls = "content rich" if ans_rich else "content"
        answer_block = f'<div class="label">答案</div><div class="{ans_cls}">{ans_rendered}</div>'

    analysis_block = ""
    if variant != "withoutAnswers" and has_visible_rich_content(q.analysis_html or ""):
        ana_rendered, ana_rich = _render_text_or_html(q.analysis_html)
        ana_cls = "content rich" if ana_rich else "content"
        analysis_block = f'<div class="label">解析</div><div class="{ana_cls}">{ana_rendered}</div>'

    return (
        f'<article><h3>第 {global_q_idx} 题 <span>（{html_lib.escape(q.question_type)} · {html_lib.escape(q.id)}）</span></h3>'
        f'<div class="{stem_cls}">{stem_rendered}</div>'
        f'{"".join(opt_parts)}'
        f'{answer_block}'
        f'{analysis_block}'
        f'</article>'
    )


def _render_topic_note_card_html(
    tp: KnowledgeTopic,
    n_by_id: dict[str, NoteItem],
    *,
    include_notes: bool,
    include_note_images: bool,
) -> str:
    if not include_notes:
        return ""
    note_parts: list[str] = []
    if tp.summary_md.strip():
        note_parts.append(f"<div class='note-summary'>{render_markdown_to_html(tp.summary_md.strip())}</div>")
    if tp.formulas:
        f_items = "".join(f"<li><code>{html_lib.escape(prettify_math_text(f))}</code></li>" for f in tp.formulas)
        note_parts.append(f"<div class='formula-box'><strong>核心公式与结论：</strong><ul>{f_items}</ul></div>")
    if include_note_images:
        img_tags = []
        for nid in tp.note_ids:
            n = n_by_id.get(nid)
            if n and n.image_data_uri:
                img_tags.append(
                    f"<figure class='board-fig'><img src='{html_lib.escape(n.image_data_uri, quote=True)}' alt='{html_lib.escape(n.title)}' />"
                    f"<figcaption>{html_lib.escape(n.title)}</figcaption></figure>"
                )
        if img_tags:
            note_parts.append(f"<div class='board-grid'>{''.join(img_tags)}</div>")
    if not note_parts:
        return ""
    return f"<div class='note-card'><div class='note-head'>课堂笔记与考点精要</div>{''.join(note_parts)}</div>"


def build_fused_topic_html(
    workspace: KnowledgeWorkspace,
    *,
    variant: str = "withAnswersRed",
    layout_mode: str = "inline",
    smart_pagination: bool = True,
    include_notes: bool = True,
    include_questions: bool = True,
    include_note_images: bool = True,
) -> str:
    """构建按【考点目录 -> 课堂笔记精要与公式 -> 对应原题与解析】重排的高清 A4 讲义 HTML（支持讲练一体/先练后对/讲练分册）。"""
    q_by_id = {q.id: q for q in workspace.questions}
    n_by_id = {n.id: n for n in workspace.notes}
    if variant not in ("withAnswersRed", "withAnswersPlain", "withoutAnswers"):
        raise ValueError(f"不支持的答案模式：{variant}")
    layout = layout_mode if layout_mode in ("inline", "compact_answers_end", "split") else "inline"

    blocks: list[str] = []
    toc_rows = []
    for idx, tp in enumerate(workspace.topics, 1):
        toc_rows.append(
            f"<li><strong>{idx}. {html_lib.escape(tp.name)}</strong> "
            f"<span class='tp-badge {html_lib.escape(tp.importance)}'>{html_lib.escape(tp.importance)}</span> "
            f"<span class='tp-count'>· {len(tp.question_ids)} 题 / {len(tp.note_ids)} 笔记</span></li>"
        )
    blocks.append(f"<section class='toc-box'><div class='toc-title'>考点复习总览</div><ul>{''.join(toc_rows)}</ul></section>")

    global_q_idx = 0
    if layout == "split":
        if include_notes:
            blocks.append("<div class='part-banner'>第一部分 · 全考点课堂笔记精讲串讲</div>")
            for idx, tp in enumerate(workspace.topics, 1):
                blocks.append(
                    f"<section class='topic-head'><h2>{idx}. {html_lib.escape(tp.name)} "
                    f"<span class='tp-badge {html_lib.escape(tp.importance)}'>{html_lib.escape(tp.importance)}</span></h2>"
                    + _render_topic_note_card_html(tp, n_by_id, include_notes=True, include_note_images=include_note_images)
                    + "</section>"
                )
        if include_questions:
            blocks.append("<div class='part-banner page-break'>第二部分 · 分考点真题专项训练与解析</div>")
            for idx, tp in enumerate(workspace.topics, 1):
                blocks.append(
                    f"<section class='topic-head'><h2>{idx}. {html_lib.escape(tp.name)} · 配套真题 "
                    f"<span class='tp-count'>({len(tp.question_ids)} 题)</span></h2></section>"
                )
                for qid in tp.question_ids:
                    q = q_by_id.get(qid)
                    if not q:
                        continue
                    global_q_idx += 1
                    blocks.append(_render_single_question_html(q, global_q_idx, variant))
    else:
        for idx, tp in enumerate(workspace.topics, 1):
            blocks.append(
                f"<section class='topic-head'><h2>{idx}. {html_lib.escape(tp.name)} "
                f"<span class='tp-badge {html_lib.escape(tp.importance)}'>{html_lib.escape(tp.importance)}</span></h2>"
                + _render_topic_note_card_html(tp, n_by_id, include_notes=include_notes, include_note_images=include_note_images)
                + "</section>"
            )
            if not include_questions:
                continue
            q_var = "withoutAnswers" if layout == "compact_answers_end" else variant
            ans_rows: list[str] = []
            for qid in tp.question_ids:
                q = q_by_id.get(qid)
                if not q:
                    continue
                global_q_idx += 1
                blocks.append(_render_single_question_html(q, global_q_idx, q_var))
                if layout == "compact_answers_end" and variant != "withoutAnswers":
                    ans_txt = html_lib.escape(html_to_plain_text(q.answer))
                    ana_txt = html_lib.escape(html_to_plain_text(q.analysis_html))
                    ans_rows.append(
                        f"<li><strong>第 {global_q_idx} 题：</strong><span class='ans-pill'>{ans_txt}</span>"
                        + (f" <span class='ans-ana'>— {ana_txt}</span>" if ana_txt else "")
                        + "</li>"
                    )
            if layout == "compact_answers_end" and ans_rows:
                blocks.append(
                    f"<div class='ans-check-box'><div class='ans-check-head'>本考点参考答案与解析核对</div><ul>{''.join(ans_rows)}</ul></div>"
                )

    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>'
        '@page { size: A4; margin: 18mm 18mm; }'
        '@media screen { html, body { width: 174mm; max-width: 174mm; margin: 0 auto; padding: 0; } }'
        '* { box-sizing: border-box; }'
        'body { margin: 0; font-family: "Microsoft YaHei UI", "Noto Sans SC", sans-serif; font-size: 10.5pt; line-height: 1.72; color: #141413; overflow-wrap: anywhere; background: #fff; }'
        'h1 { font-size: 15pt; font-weight: 700; margin: 0 0 12pt; padding-bottom: 8pt; border-bottom: 1.5px solid #e5e7eb; }'
        'h2 { font-size: 12pt; font-weight: 700; margin: 14pt 0 8pt; color: #1e293b; background: #f8fafc; border-left: 3.5px solid #1e6b4e; padding: 5pt 10pt; border-radius: 4px; break-after: avoid; }'
        'h3 { font-size: 10.5pt; font-weight: 700; margin: 10pt 0 4pt; break-after: avoid; }'
        'h3 span { color: #64748b; font-weight: normal; font-size: 8.5pt; }'
        '.part-banner { margin: 16pt 0 10pt; padding: 7pt 12pt; background: #141413; color: #fff; font-weight: 700; font-size: 11.5pt; border-radius: 4px; break-after: avoid; }'
        '.page-break { page-break-before: always; break-before: page; }'
        '.toc-box { background: #faf9f6; border: 1px solid #e2dfd7; border-radius: 6px; padding: 10pt 12pt; margin-bottom: 14pt; }'
        '.toc-title { font-weight: 700; font-size: 10.5pt; margin-bottom: 6pt; }'
        '.toc-box ul { margin: 0; padding-left: 16pt; } .toc-box li { margin: 2pt 0; font-size: 9.5pt; }'
        '.tp-badge { display: inline-block; padding: 0 5pt; border-radius: 3px; font-size: 8pt; font-weight: 600; background: #eae7e0; color: #141413; margin-left: 4pt; }'
        '.tp-badge.核心高频 { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }'
        '.tp-badge.重要掌握 { background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; }'
        '.tp-count { font-size: 8.5pt; color: #64748b; }'
        '.note-card { background: #faf9f6; border: 1px solid #e2dfd7; border-radius: 6px; padding: 9pt 11pt; margin: 6pt 0 12pt; break-inside: avoid; }'
        '.note-head { font-size: 9pt; font-weight: 700; color: #1e6b4e; margin-bottom: 4pt; letter-spacing: 0.03em; }'
        '.note-summary { font-size: 9.8pt; color: #272624; line-height: 1.65; }'
        '.note-summary .md-h { font-weight: 700; color: #141413; margin: 5pt 0 2pt; font-size: 10pt; }'
        '.note-summary .md-p { margin: 0 0 4pt; }'
        '.note-summary .md-list { margin: 2pt 0 4pt; padding-left: 15pt; } .note-summary .md-list li { margin: 2pt 0; }'
        '.md-code, .formula-box code { font-family: "Cambria Math", "Consolas", "Microsoft YaHei UI", monospace; background: #f1f5f9; padding: 0.5pt 4pt; border-radius: 3px; font-size: 9.3pt; color: #0f172a; }'
        '.formula-box { margin-top: 6pt; padding: 6pt 8pt; background: #fff; border: 1px dashed #cbd5e1; border-radius: 4px; font-size: 9.5pt; }'
        '.formula-box ul { margin: 4pt 0 0; padding-left: 15pt; }'
        '.ans-check-box { margin: 10pt 0 14pt; padding: 8pt 11pt; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; }'
        '.ans-check-head { font-size: 9.5pt; font-weight: 700; color: #047857; margin-bottom: 4pt; }'
        '.ans-check-box ul { margin: 0; padding-left: 15pt; font-size: 9.2pt; } .ans-pill { color: #b91c1c; font-weight: 700; } .ans-ana { color: #475569; }'
        '.board-grid { display: flex; flex-wrap: wrap; gap: 8pt; margin-top: 8pt; }'
        '.board-fig { margin: 0; width: 48%; max-width: 48%; text-align: center; } .board-fig img { max-width: 100%; max-height: 180pt; border: 1px solid #e2dfd7; border-radius: 4px; }'
        '.board-fig figcaption { font-size: 8pt; color: #64748b; margin-top: 2pt; }'
        '.content, .option { white-space: pre-wrap; font-size: 10.5pt; line-height: 1.72; }'
        '.rich, .rich *:not(sub):not(sup), .content *:not(sub):not(sup), .option-body, .option-body *:not(sub):not(sup) { font-family: inherit !important; font-size: 10.5pt !important; line-height: 1.72 !important; }'
        'sub, sup { font-size: 7.5pt !important; line-height: 0 !important; }'
        '.rich { white-space: normal; } .rich p { margin: 0 0 4pt; }'
        '.option { margin: 3.5pt 0 3.5pt 0.8em; padding: 2pt 6pt; border-radius: 4px; }'
        '.option.correct { color: #b91c1c; font-weight: 600; background: #fef2f2; border-left: 2.5px solid #ef4444; }'
        '.option-label { display: inline-block; min-width: 1.8em; font-weight: 600; } .option-body { display: inline; } .option-body.rich p:first-child { display: inline; }'
        'img, svg { max-width: 100%; height: auto; vertical-align: middle; }'
        'table { border-collapse: collapse; max-width: 100%; margin: 6pt 0; font-size: 9.5pt; } td, th { border: 1px solid #cbd5e1; padding: 4px 7px; font-size: 9.5pt !important; }'
        '.label { display: block; width: fit-content; margin: 7pt 0 3pt; padding: 1pt 6pt; border-radius: 4px; background: #ecfdf5; border: 1px solid #a7f3d0; font-weight: 700; font-size: 9pt; color: #047857; break-after: avoid; }'
        'article { margin-bottom: 12pt; padding-bottom: 8pt; border-bottom: 1px dashed #e2e8f0; } article:last-child { border-bottom: none; }'
        '</style></head>'
        f'<body data-smart-pagination="{"1" if smart_pagination else "0"}"><h1>{html_lib.escape(workspace.title)}（考点融合版）</h1>{"".join(blocks)}</body></html>'
    )


def _docx_para(
    text: str,
    *,
    bold: bool = False,
    color: str = "141413",
    size_half_pt: int = 21,
    spacing_after: int = 80,
    shade_fill: str = "",
    left_border: str = "",
    indent_left: int = 0,
    page_break_before: bool = False,
) -> str:
    clean = _clean_xml_text(text)
    ppr_parts = [f'<w:spacing w:after="{spacing_after}" w:line="320" w:lineRule="auto"/>']
    if page_break_before:
        ppr_parts.append("<w:pageBreakBefore/>")
    if shade_fill:
        ppr_parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{shade_fill}"/>')
    if left_border:
        ppr_parts.append(f'<w:pBdr><w:left w:val="single" w:sz="18" w:space="8" w:color="{left_border}"/></w:pBdr>')
    if indent_left:
        ppr_parts.append(f'<w:ind w:left="{indent_left}"/>')
    rpr = f'<w:rPr><w:rFonts w:ascii="Microsoft YaHei" w:eastAsia="Microsoft YaHei" w:hAnsi="Microsoft YaHei"/><w:color w:val="{color}"/><w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/>' + ("<w:b/>" if bold else "") + "</w:rPr>"
    lines = clean.split("\n")
    runs = []
    for i, ln in enumerate(lines):
        runs.append(f'<w:r>{rpr}<w:t xml:space="preserve">{xml_escape(ln)}</w:t></w:r>')
        if i < len(lines) - 1:
            runs.append("<w:r><w:br/></w:r>")
    return f'<w:p><w:pPr>{"".join(ppr_parts)}</w:pPr>{"".join(runs)}</w:p>'


def _docx_md_para(
    md_text: str,
    *,
    color: str = "141413",
    size_half_pt: int = 20,
    spacing_after: int = 90,
    shade_fill: str = "",
    left_border: str = "",
) -> str:
    """将带 **加粗** / 标题 / 列表符号的 Markdown 段落渲染为无裸星号的原生 Word XML 富文本段。"""
    raw = prettify_math_text(_clean_xml_text(md_text)).replace("`", "")
    lines = []
    for ln in raw.split("\n"):
        s = ln.strip()
        if not s:
            continue
        s = re.sub(r"^#{1,4}\s+", "", s)
        s = re.sub(r"^[-*]\s+", "• ", s)
        lines.append(s)
    ppr_parts = [f'<w:spacing w:after="{spacing_after}" w:line="320" w:lineRule="auto"/>']
    if shade_fill:
        ppr_parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{shade_fill}"/>')
    if left_border:
        ppr_parts.append(f'<w:pBdr><w:left w:val="single" w:sz="18" w:space="8" w:color="{left_border}"/></w:pBdr>')
    base_font = f'<w:rFonts w:ascii="Microsoft YaHei" w:eastAsia="Microsoft YaHei" w:hAnsi="Microsoft YaHei"/><w:color w:val="{color}"/><w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/>'
    runs: list[str] = []
    for li, ln in enumerate(lines):
        parts = re.split(r"(\*\*[^*]+\*\*)", ln)
        for pt in parts:
            if not pt:
                continue
            if pt.startswith("**") and pt.endswith("**") and len(pt) > 4:
                rpr = f"<w:rPr>{base_font}<w:b/></w:rPr>"
                runs.append(f'<w:r>{rpr}<w:t xml:space="preserve">{xml_escape(pt[2:-2])}</w:t></w:r>')
            else:
                rpr = f"<w:rPr>{base_font}</w:rPr>"
                runs.append(f'<w:r>{rpr}<w:t xml:space="preserve">{xml_escape(pt)}</w:t></w:r>')
        if li < len(lines) - 1:
            runs.append("<w:r><w:br/></w:r>")
    return f'<w:p><w:pPr>{"".join(ppr_parts)}</w:pPr>{"".join(runs)}</w:p>'


def export_knowledge_to_docx(
    workspace: KnowledgeWorkspace,
    docx_path: str | Path,
    *,
    variant: str = "withAnswersRed",
    layout_mode: str = "inline",
    include_notes: bool = True,
    include_questions: bool = True,
) -> Path:
    """生成纯正 Word (.docx) 考点融合讲义：支持【知识点精讲后紧接真题】与朱批红标。"""
    q_by_id = {q.id: q for q in workspace.questions}
    layout = layout_mode if layout_mode in ("inline", "compact_answers_end", "split") else "inline"
    body: list[str] = [
        _docx_para(f"{workspace.title} · 考点笔记融合讲义", bold=True, size_half_pt=32, spacing_after=100),
        _docx_para(
            f"共 {len(workspace.topics)} 个核心考点 · {len(workspace.questions)} 道题目 · {len(workspace.notes)} 份课堂笔记（来源：{workspace.source_label or '本地工作台'}）",
            color="57544E",
            size_half_pt=19,
            spacing_after=160,
        ),
    ]

    def _emit_notes(tp: KnowledgeTopic):
        if not include_notes:
            return
        if tp.summary_md.strip():
            body.append(_docx_md_para(f"**【课堂笔记与考点精要】**\n{tp.summary_md.strip()}", size_half_pt=20, shade_fill="F7F5F0", left_border="1E6B4E", spacing_after=100))
        if tp.formulas:
            body.append(_docx_para("核心公式与结论：\n" + "\n".join(f"• {prettify_math_text(f)}" for f in tp.formulas), bold=True, color="1E6B4E", size_half_pt=20, shade_fill="FAF9F6", spacing_after=120))

    def _emit_q(q: Question, idx_num: int, q_var: str):
        body.append(_docx_para(f"第 {idx_num} 题（{q.question_type} · {q.id}）", bold=True, size_half_pt=21, spacing_after=40))
        body.append(_docx_para(html_to_plain_text(q.subject_html), size_half_pt=21, spacing_after=60))
        if q.has_options and q.options:
            for o_idx, opt in enumerate(q.options):
                lbl = f"{chr(65 + o_idx)}. " if q.is_choice else "• "
                is_red = bool(opt.is_true and q_var == "withAnswersRed")
                body.append(
                    _docx_para(
                        f"{lbl}{html_to_plain_text(opt.html)}",
                        bold=is_red,
                        color="B91C1C" if is_red else "141413",
                        size_half_pt=20,
                        indent_left=320,
                        spacing_after=40,
                    )
                )
        if q_var != "withoutAnswers":
            body.append(_docx_para(f"【答案】{html_to_plain_text(q.answer)}", bold=True, color="047857", size_half_pt=20, spacing_after=40))
            ana = html_to_plain_text(q.analysis_html)
            if ana:
                body.append(_docx_para(f"【解析】{ana}", color="475569", size_half_pt=19, spacing_after=120))

    q_num = 0
    if layout == "split":
        if include_notes:
            body.append(_docx_para("第一部分 · 全考点课堂笔记精讲", bold=True, color="FFFFFF", size_half_pt=26, shade_fill="141413", spacing_after=140))
            for idx, tp in enumerate(workspace.topics, 1):
                body.append(_docx_para(f"{idx}. {tp.name} [{tp.importance}]", bold=True, size_half_pt=25, shade_fill="EFF5F2", left_border="1E6B4E", spacing_after=100))
                _emit_notes(tp)
        if include_questions:
            body.append(_docx_para("第二部分 · 分考点真题训练与解析", bold=True, color="FFFFFF", size_half_pt=26, shade_fill="141413", spacing_after=140, page_break_before=True))
            for idx, tp in enumerate(workspace.topics, 1):
                body.append(_docx_para(f"{idx}. {tp.name} · 配套真题（{len(tp.question_ids)} 题）", bold=True, size_half_pt=24, shade_fill="F4F3EF", left_border="141413", spacing_after=90))
                for qid in tp.question_ids:
                    q = q_by_id.get(qid)
                    if not q:
                        continue
                    q_num += 1
                    _emit_q(q, q_num, variant)
    else:
        for idx, tp in enumerate(workspace.topics, 1):
            body.append(_docx_para(f"{idx}. {tp.name} [{tp.importance}]", bold=True, size_half_pt=25, shade_fill="EFF5F2", left_border="1E6B4E", spacing_after=100))
            _emit_notes(tp)
            if not include_questions:
                continue
            q_var = "withoutAnswers" if layout == "compact_answers_end" else variant
            compact_rows: list[str] = []
            for qid in tp.question_ids:
                q = q_by_id.get(qid)
                if not q:
                    continue
                q_num += 1
                _emit_q(q, q_num, q_var)
                if layout == "compact_answers_end" and variant != "withoutAnswers":
                    ana = html_to_plain_text(q.analysis_html)
                    compact_rows.append(f"第 {q_num} 题：{html_to_plain_text(q.answer)}" + (f"（{ana}）" if ana else ""))
            if compact_rows:
                body.append(_docx_para("【本考点答案核对】\n" + "\n".join(compact_rows), color="047857", size_half_pt=19, shade_fill="F8FAFC", spacing_after=140))

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1020" w:right="1020" w:bottom="1020" w:left="1020"/></w:sectPr></w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )
    out = Path(docx_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(out), "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", rels.encode("utf-8"))
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return out


def _xlsx_sheet_xml(rows: list[list[str]], col_widths: list[int]) -> str:
    row_xml_parts: list[str] = []
    for r_idx, row in enumerate(rows, 1):
        cells_xml: list[str] = []
        for c_idx, val in enumerate(row):
            clean = _clean_xml_text(val)
            if not clean:
                continue
            ref = f"{_col_index_to_letters(c_idx)}{r_idx}"
            cells_xml.append(
                f'<c r="{ref}" t="inlineStr"' + (' s="1"' if r_idx == 1 else "") + f'><is><t xml:space="preserve">{xml_escape(clean)}</t></is></c>'
            )
        row_xml_parts.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')
    cols_xml = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(col_widths, 1))
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<cols>{cols_xml}</cols><sheetData>{"".join(row_xml_parts)}</sheetData></worksheet>'
    )


def export_knowledge_to_xlsx(workspace: KnowledgeWorkspace, xlsx_path: str | Path, *, variant: str = "withAnswersRed") -> Path:
    """导出双工作表 Excel（Sheet1: 考点精要总览 · Sheet2: 分考点配套刷题表）."""
    q_by_id = {q.id: q for q in workspace.questions}
    summary_rows: list[list[str]] = [["考点序号", "考点名称", "考频分级", "配套题数", "课堂笔记与考点精要", "核心公式与结论"]]
    q_rows: list[list[str]] = [["归属考点", "考频分级", "题号", "题型", "题干", "选项A", "选项B", "选项C", "选项D", "选项E", "选项F", "答案", "解析"]]

    global_idx = 0
    for t_idx, tp in enumerate(workspace.topics, 1):
        clean_sum = re.sub(r"\*\*([^*]+)\*\*", r"\1", prettify_math_text(tp.summary_md)).replace("`", "")
        clean_fs = " | ".join(prettify_math_text(f) for f in tp.formulas)
        summary_rows.append([str(t_idx), tp.name, tp.importance, str(len(tp.question_ids)), clean_sum, clean_fs])
        for qid in tp.question_ids:
            q = q_by_id.get(qid)
            if not q:
                continue
            global_idx += 1
            opts = q.options or []
            opt_cells = [html_to_plain_text(opts[i].html) if i < len(opts) else "" for i in range(6)]
            if variant == "withoutAnswers":
                ans_cell, ana_cell = "", ""
            else:
                ans_cell = normalize_choice_answer_letters(q.answer) if (q.is_choice or is_choice_question(q.question_type)) else html_to_plain_text(q.answer)
                if not ans_cell and opts:
                    ans_cell = "".join(chr(65 + i) for i, o in enumerate(opts) if o.is_true)
                ana_cell = html_to_plain_text(q.analysis_html)
            final_ans = "" if variant == "withoutAnswers" else (ans_cell or html_to_plain_text(q.answer))
            q_rows.append([tp.name, tp.importance, str(global_idx), q.question_type, html_to_plain_text(q.subject_html), *opt_cells, final_ans, ana_cell])

    s1_xml = _xlsx_sheet_xml(summary_rows, [10, 24, 12, 10, 52, 36])
    s2_xml = _xlsx_sheet_xml(q_rows, [22, 12, 8, 12, 46, 20, 20, 20, 20, 16, 16, 14, 34])
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="考点精要总览" sheetId="1" r:id="rId1"/><sheet name="分考点配套题库" sheetId="2" r:id="rId2"/></sheets></workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><sz val="11"/><name val="Microsoft YaHei"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFF4F3EF"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="1" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
        '</styleSheet>'
    )
    out = Path(xlsx_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(out), "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("xl/workbook.xml", wb_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels.encode("utf-8"))
        zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", s1_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet2.xml", s2_xml.encode("utf-8"))
    return out


def export_knowledge_to_interactive_html(
    workspace: KnowledgeWorkspace,
    html_path: str | Path,
    *,
    include_notes: bool = True,
    include_note_images: bool = True,
) -> Path:
    """导出离线可交互单文件 HTML：每个知识点精讲后紧接配套交互刷题卡，支持【背题精讲】与【自测判分】实时切换。"""
    q_by_id = {q.id: q for q in workspace.questions}
    n_by_id = {n.id: n for n in workspace.notes}
    payload_topics = []
    for tp in workspace.topics:
        note_imgs = []
        if include_note_images:
            for nid in tp.note_ids:
                n = n_by_id.get(nid)
                if n and n.image_data_uri:
                    note_imgs.append({"title": n.title, "uri": n.image_data_uri})
        q_items = []
        for qid in tp.question_ids:
            q = q_by_id.get(qid)
            if not q:
                continue
            true_cnt = sum(1 for o in (q.options or []) if o.is_true)
            q_items.append(
                {
                    "id": q.id,
                    "type": q.question_type,
                    "is_choice": q.is_choice,
                    "is_multi": bool(true_cnt > 1 or "多选" in (q.question_type or "")),
                    "stem": prettify_math_text(html_to_plain_text(q.subject_html)),
                    "options": [
                        {"label": chr(65 + i) if q.is_choice else str(i + 1), "text": prettify_math_text(html_to_plain_text(o.html)), "is_true": bool(o.is_true)}
                        for i, o in enumerate(q.options or [])
                    ],
                    "answer": prettify_math_text(html_to_plain_text(q.answer)),
                    "analysis": prettify_math_text(html_to_plain_text(q.analysis_html)),
                }
            )
        payload_topics.append(
            {
                "id": tp.id,
                "name": tp.name,
                "importance": tp.importance,
                "summary_html": render_markdown_to_html(tp.summary_md) if include_notes else "",
                "formulas": [prettify_math_text(f) for f in tp.formulas] if include_notes else [],
                "images": note_imgs,
                "questions": q_items,
            }
        )
    safe_json = json.dumps({"title": workspace.title, "topics": payload_topics}, ensure_ascii=False).replace("</", "<\\/")
    page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html_lib.escape(workspace.title)} · 考点交互刷题讲义</title>
<style>
:root{{--bg:#f5f5f7;--paper:#fff;--ink:#1d1d1f;--muted:#6e6e73;--line:#e5e5ea;--jade:#16a34a;--blue:#0071e3;--red:#dc2626;}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:"Microsoft YaHei UI",-apple-system,system-ui,sans-serif;}}
.bar{{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.92);backdrop-filter:blur(12px);border-bottom:1px solid var(--line);padding:12px 22px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;}}
.bar h1{{margin:0;font-size:16px;}}.tabs{{display:flex;gap:8px;align-items:center;}}.btn{{border:1px solid var(--line);background:#fff;padding:6px 14px;border-radius:8px;cursor:pointer;font-size:13px;font-weight:600;}}
.btn.active{{background:var(--blue);color:#fff;border-color:var(--blue);}}.wrap{{max-width:1160px;margin:18px auto;padding:0 16px;display:grid;grid-template-columns:250px 1fr;gap:18px;}}
.toc{{position:sticky;top:72px;align-self:start;background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:12px;}}
.toc a{{display:block;padding:6px 8px;border-radius:6px;color:var(--ink);text-decoration:none;font-size:13px;margin-bottom:4px;}}.toc a:hover{{background:#f5f5f7;}}
.card{{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:18px;margin-bottom:18px;}}.note{{background:#f8fafc;border-left:3.5px solid var(--jade);padding:12px 14px;border-radius:8px;margin:10px 0 16px;line-height:1.68;font-size:13.5px;}}
.note .md-h{{font-weight:700;margin:6px 0 3px;}}.note .md-p{{margin:0 0 5px;}}.note .md-list{{margin:3px 0 6px;padding-left:18px;}}.note .md-code{{background:#e2e8f0;padding:1px 5px;border-radius:4px;font-family:Consolas,monospace;font-size:12.5px;}}
.q{{border-top:1px dashed var(--line);padding:13px 0;}}.opt{{display:block;width:100%;text-align:left;padding:8px 11px;margin:5px 0;border:1px solid var(--line);background:#fff;border-radius:8px;cursor:pointer;font-size:13.5px;transition:all .12s;}}
.opt.sel{{border-color:var(--blue);background:#eff6ff;font-weight:600;}}.opt.ok{{border-color:var(--jade);background:#f0fdf4;color:#15803d;font-weight:600;}}.opt.bad{{border-color:var(--red);background:#fef2f2;color:var(--red);}}
.mini-btn{{border:1px solid var(--line);background:#f8fafc;padding:5px 11px;border-radius:6px;cursor:pointer;font-size:12.5px;font-weight:600;margin:6px 6px 0 0;}}
.ans{{margin-top:8px;padding:9px 12px;background:#f8fafc;border-radius:8px;font-size:13px;display:none;line-height:1.6;}}.ans.show{{display:block;}}
@media(max-width:820px){{.wrap{{grid-template-columns:1fr;}}.toc{{position:static;}}}}
</style></head><body>
<div class="bar"><h1>{html_lib.escape(workspace.title)} · 知识点+配套真题</h1><div class="tabs"><span id="stat" style="font-size:12.5px;color:var(--muted);"></span>
<button class="btn active" id="mStudy" onclick="setMode('study')">📖 背题精讲模式</button><button class="btn" id="mQuiz" onclick="setMode('quiz')">✍️ 自测刷题模式</button></div></div>
<div class="wrap"><nav class="toc" id="toc"></nav><main id="main"></main></div>
<script>const DATA={safe_json};let MODE='study';const USER_PICK={{}};const MULTI_DRAFT={{}};const REVEALED={{}};const SELF_MARK={{}};
function esc(s){{return String(s||'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c])).replace(/'/g,'&#39;');}}
function safeUri(u){{return /^data:image\\/(?:png|jpe?g|webp|gif|bmp);base64,/i.test(String(u||''))?String(u):'';}}
function setMode(m){{MODE=m;document.getElementById('mStudy').classList.toggle('active',m==='study');document.getElementById('mQuiz').classList.toggle('active',m==='quiz');render();}}
function pickOpt(qid,idx,isMulti){{
  if(MODE!=='quiz')return;
  if(!isMulti){{USER_PICK[qid]=[idx];render();return;}}
  if(USER_PICK[qid])return;
  const cur=new Set(MULTI_DRAFT[qid]||[]);if(cur.has(idx))cur.delete(idx);else cur.add(idx);MULTI_DRAFT[qid]=Array.from(cur);render();
}}
function submitMulti(qid){{if((MULTI_DRAFT[qid]||[]).length){{USER_PICK[qid]=MULTI_DRAFT[qid].slice().sort();render();}}}}
function revealOpen(qid){{REVEALED[qid]=true;render();}}
function markOpen(qid,ok){{REVEALED[qid]=true;SELF_MARK[qid]=!!ok;render();}}
function render(){{
  const toc=document.getElementById('toc'),main=document.getElementById('main');
  let tot=0,right=0,done=0;
  toc.innerHTML='<div style="font-weight:700;font-size:13px;margin-bottom:8px;">考点目录</div>'+DATA.topics.map((t,i)=>`<a href="#t_${{i}}">${{i+1}}. ${{esc(t.name)}} (${{t.questions.length}}题)</a>`).join('');
  main.innerHTML=DATA.topics.map((t,ti)=>`<section class="card" id="t_${{ti}}"><h2 style="margin:0 0 8px;font-size:16px;">${{ti+1}}. ${{esc(t.name)}} <small style="color:var(--jade);">[${{esc(t.importance)}}]</small></h2>`
    +(t.summary_html||t.formulas.length?`<div class="note">${{t.summary_html||''}}${{t.formulas.length?'<div style="margin-top:6px;padding-top:6px;border-top:1px dashed var(--line);"><b>核心公式：</b>'+t.formulas.map(f=>`<code class="md-code">${{esc(f)}}</code>`).join(' · ')+'</div>':''}}</div>`:'')
    +(t.images||[]).filter(im=>safeUri(im.uri)).map(im=>`<figure style="display:inline-block;margin:4px 8px 8px 0;"><img src="${{esc(safeUri(im.uri))}}" style="max-width:280px;border-radius:6px;border:1px solid var(--line);"><figcaption style="font-size:11px;color:var(--muted);">${{esc(im.title)}}</figcaption></figure>`).join('')
    +t.questions.map((q,qi)=>{{
      tot++;const hasOpts=q.options&&q.options.length>0;
      const picked=USER_PICK[q.id];const draft=MULTI_DRAFT[q.id]||[];
      let showAns=MODE==='study';
      if(hasOpts&&picked!==undefined){{
        done++;showAns=true;
        const trueIdx=q.options.map((o,i)=>o.is_true?i:-1).filter(i=>i>=0);
        if(picked.length===trueIdx.length&&picked.every((v,k)=>v===trueIdx[k]))right++;
      }}else if(!hasOpts&&SELF_MARK[q.id]!==undefined){{
        done++;showAns=true;if(SELF_MARK[q.id])right++;
      }}else if(!hasOpts&&REVEALED[q.id]){{showAns=true;}}
      let ctrl='';
      if(MODE==='quiz'&&hasOpts&&q.is_multi&&picked===undefined){{
        ctrl=`<button class="mini-btn" data-act="submit-multi" data-qid="${{esc(q.id)}}">确认多选答案</button>`;
      }}else if(MODE==='quiz'&&!hasOpts){{
        ctrl=REVEALED[q.id]?`<button class="mini-btn" data-act="mark-ok" data-qid="${{esc(q.id)}}">✅ 我答对了</button><button class="mini-btn" data-act="mark-bad" data-qid="${{esc(q.id)}}">❌ 记入错题本</button>`:`<button class="mini-btn" data-act="reveal" data-qid="${{esc(q.id)}}">👁 对照标准答案与解析</button>`;
      }}
      return `<div class="q"><div><b>#${{qi+1}} [${{esc(q.type)}}]</b> ${{esc(q.stem)}}</div>`
        +q.options.map((o,oi)=>{{
          let cls='opt';
          if(showAns&&o.is_true)cls+=' ok';
          else if(MODE==='quiz'&&picked&&picked.includes(oi)&&!o.is_true)cls+=' bad';
          else if(MODE==='quiz'&&!picked&&draft.includes(oi))cls+=' sel';
          return `<button class="${{cls}}" data-act="pick-opt" data-qid="${{esc(q.id)}}" data-oi="${{oi}}" data-multi="${{q.is_multi?'1':'0'}}">${{esc(o.label)}}. ${{esc(o.text)}}</button>`;
        }}).join('')
        +ctrl
        +`<div class="ans ${{showAns?'show':''}}"><b>答案：</b>${{esc(q.answer)}}${{q.analysis?'<br><b>解析：</b>'+esc(q.analysis):''}}</div></div>`;
    }}).join('')+'</section>').join('');
  document.getElementById('stat').textContent=MODE==='quiz'?`已判分 ${{done}}/${{tot}} · 正确 ${{right}} 题`:`共 ${{DATA.topics.length}} 考点 / ${{tot}} 题`;
}}
document.getElementById('main').addEventListener('click',function(e){{
  const btn=e.target&&e.target.closest?e.target.closest('button[data-act]'):null;
  if(!btn)return;
  const act=btn.getAttribute('data-act'),qid=btn.getAttribute('data-qid')||'';
  if(act==='pick-opt')pickOpt(qid,Number(btn.getAttribute('data-oi')),btn.getAttribute('data-multi')==='1');
  else if(act==='submit-multi')submitMulti(qid);
  else if(act==='reveal')revealOpen(qid);
  else if(act==='mark-ok')markOpen(qid,true);
  else if(act==='mark-bad')markOpen(qid,false);
}});
render();</script></body></html>"""
    out = Path(html_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


def export_knowledge_to_markdown(workspace: KnowledgeWorkspace, md_path: str | Path, *, variant: str = "withAnswersRed") -> Path:
    q_by_id = {q.id: q for q in workspace.questions}
    lines = [f"# {workspace.title} · 考点笔记融合讲义\n", f"> 共 {len(workspace.topics)} 个考点 · {len(workspace.questions)} 道题目 · {len(workspace.notes)} 份课堂笔记\n"]
    for idx, tp in enumerate(workspace.topics, 1):
        lines.append(f"\n## {idx}. {tp.name} [{tp.importance}]\n")
        if tp.summary_md.strip():
            lines.append(f"### 课堂笔记与考点精要\n{tp.summary_md.strip()}\n")
        if tp.formulas:
            lines.append("### 核心公式与结论\n" + "\n".join(f"- `{f}`" for f in tp.formulas) + "\n")
        for q_idx, qid in enumerate(tp.question_ids, 1):
            q = q_by_id.get(qid)
            if not q:
                continue
            lines.append(f"### 例题 {q_idx}（{q.question_type} · {q.id}）")
            lines.append(html_to_plain_text(q.subject_html) + "\n")
            if q.has_options and q.options:
                for o_idx, opt in enumerate(q.options):
                    lbl = f"{chr(65 + o_idx)}. " if q.is_choice else "- "
                    mark = " ✅" if (variant == "withAnswersRed" and opt.is_true) else ""
                    lines.append(f"{lbl}{html_to_plain_text(opt.html)}{mark}")
                lines.append("")
            if variant != "withoutAnswers":
                lines.append(f"**答案**：{html_to_plain_text(q.answer)}")
                ana = html_to_plain_text(q.analysis_html)
                if ana:
                    lines.append(f"**解析**：{ana}")
                lines.append("")
    out = Path(md_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def export_knowledge_to_anki_tsv(workspace: KnowledgeWorkspace, tsv_path: str | Path) -> Path:
    def _cell(s: str) -> str:
        return s.replace("\t", " ").replace("\r\n", "<br>").replace("\n", "<br>")

    q_by_id = {q.id: q for q in workspace.questions}
    rows = [
        "#separator:tab",
        "#html:true",
        "#tags column:4",
    ]
    for tp in workspace.topics:
        tag = f"考点::{safe_archive_segment(tp.name).replace(' ', '_')} {tp.importance}"
        if tp.summary_md.strip() or tp.formulas:
            front = f"<b>[考点精要] {html_lib.escape(tp.name)}</b>"
            back_parts = []
            if tp.summary_md.strip():
                back_parts.append(render_markdown_to_html(tp.summary_md.strip()))
            if tp.formulas:
                back_parts.append("<br><b>核心公式：</b><br>" + "<br>".join(f"<code>{html_lib.escape(prettify_math_text(f))}</code>" for f in tp.formulas))
            rows.append(f"{_cell(front)}\t{_cell(''.join(back_parts))}\t笔记精要卡片\t{_cell(tag)}")

        for qid in tp.question_ids:
            q = q_by_id.get(qid)
            if not q:
                continue
            stem = html_to_plain_text(q.subject_html)
            opts = "<br>".join(f"{chr(65 + i)}. {html_lib.escape(html_to_plain_text(o.html))}" for i, o in enumerate(q.options)) if q.options else ""
            front = f"<b>[{html_lib.escape(tp.name)} · {html_lib.escape(q.question_type)}]</b><br>{html_lib.escape(stem)}" + (f"<br><br>{opts}" if opts else "")
            ans = html_to_plain_text(q.answer)
            ana = html_to_plain_text(q.analysis_html)
            back = f"<b>答案：</b>{html_lib.escape(ans)}" + (f"<br><br><b>解析：</b>{html_lib.escape(ana)}" if ana else "")
            rows.append(f"{_cell(front)}\t{_cell(back)}\t{html_lib.escape(q.question_type)}\t{_cell(tag)}")

    out = Path(tsv_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(rows), encoding="utf-8")
    return out


def export_knowledge_bundle(
    workspace: KnowledgeWorkspace,
    *,
    outputs: list[str],
    variant: str = "withAnswersRed",
    layout_mode: str = "inline",
    smart_pagination: bool = True,
    include_notes: bool = True,
    include_questions: bool = True,
    include_note_images: bool = True,
    output_dir: str | Path | None = None,
) -> list[str]:
    """按用户勾选组合导出（fused_pdf / docx / html / xlsx / md / anki / zip / json），返回实际生成的成品路径列表。"""
    if not workspace.topics:
        raise ValueError("当前知识库还没有考点分组，请先执行智能分类或离线按章节整理")
    inlined_qs = prefetch_and_inline_images(validate_questions(workspace.questions))
    clean_ws = KnowledgeWorkspace(
        title=workspace.title,
        source_label=workspace.source_label,
        questions=inlined_qs,
        notes=workspace.notes,
        topics=workspace.topics,
    )
    out_dir = Path(output_dir) if output_dir else get_export_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = safe_archive_segment(clean_ws.title or "AI考点融合")
    created: list[Path] = []
    want = {str(x).lower() for x in (outputs or ["fused_pdf"])}
    layout = layout_mode if layout_mode in ("inline", "compact_answers_end", "split") else "inline"

    if "fused_pdf" in want or "pdf" in want:
        html = build_fused_topic_html(
            clean_ws,
            variant=variant,
            layout_mode=layout,
            smart_pagination=smart_pagination,
            include_notes=include_notes,
            include_questions=include_questions,
            include_note_images=include_note_images,
        )
        pdf_bytes = render_html_to_pdf_bytes(html)
        p = out_dir / f"{stem}_AI考点融合讲义.pdf"
        p.write_bytes(pdf_bytes)
        created.append(p)

    if "docx" in want or "word" in want:
        created.append(
            export_knowledge_to_docx(
                clean_ws,
                out_dir / f"{stem}_AI考点融合讲义.docx",
                variant=variant,
                layout_mode=layout,
                include_notes=include_notes,
                include_questions=include_questions,
            )
        )

    if "html" in want or "quiz_html" in want:
        created.append(
            export_knowledge_to_interactive_html(
                clean_ws,
                out_dir / f"{stem}_交互刷题讲义.html",
                include_notes=include_notes,
                include_note_images=include_note_images,
            )
        )

    if "xlsx" in want or "excel" in want:
        created.append(export_knowledge_to_xlsx(clean_ws, out_dir / f"{stem}_分考点刷题表.xlsx", variant=variant))

    if "anki" in want:
        created.append(export_knowledge_to_anki_tsv(clean_ws, out_dir / f"{stem}_分考点Anki.tsv"))

    if "md" in want:
        created.append(export_knowledge_to_markdown(clean_ws, out_dir / f"{stem}_分考点讲义.md", variant=variant))

    if "json" in want:
        jp = out_dir / f"{stem}_知识图谱.json"
        jp.write_text(json.dumps(clean_ws.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        created.append(jp)

    if "zip" in want:
        zp = out_dir / f"{stem}_分考点专题归档.zip"
        q_by_id = {q.id: q for q in clean_ws.questions}
        manifest = {"version": 5, "title": clean_ws.title, "layoutMode": layout, "topicCount": len(clean_ws.topics), "topics": []}
        tmp_tag = uuid.uuid4().hex[:6]
        with zipfile.ZipFile(str(zp), "w", zipfile.ZIP_DEFLATED) as zf:
            for idx, tp in enumerate(clean_ws.topics, 1):
                sub_ws = KnowledgeWorkspace(
                    title=tp.name,
                    source_label=clean_ws.source_label,
                    questions=[q_by_id[qid] for qid in tp.question_ids if qid in q_by_id],
                    notes=clean_ws.notes,
                    topics=[tp],
                )
                sub_html = build_fused_topic_html(
                    sub_ws,
                    variant=variant,
                    layout_mode=layout,
                    smart_pagination=smart_pagination,
                    include_notes=include_notes,
                    include_questions=include_questions,
                    include_note_images=include_note_images,
                )
                pdf_b = render_html_to_pdf_bytes(sub_html)
                arc = f"{idx:02d}_{safe_archive_segment(tp.name)}.pdf"
                zf.writestr(arc, pdf_b)
                manifest["topics"].append({"name": tp.name, "path": arc, "questionCount": len(sub_ws.questions), "sha256": sha256_bytes(pdf_b)})
            with tempfile.TemporaryDirectory(prefix="cctr_zip_") as tmp_sub:
                tmp_dir_p = Path(tmp_sub)
                tmp_docx = export_knowledge_to_docx(
                    clean_ws,
                    tmp_dir_p / f"{stem}.docx",
                    variant=variant,
                    layout_mode=layout,
                    include_notes=include_notes,
                    include_questions=include_questions,
                )
                zf.write(str(tmp_docx), "考点融合讲义.docx")
                tmp_html = export_knowledge_to_interactive_html(
                    clean_ws,
                    tmp_dir_p / f"{stem}.html",
                    include_notes=include_notes,
                    include_note_images=include_note_images,
                )
                zf.write(str(tmp_html), "离线交互刷题讲义.html")
                md_txt = export_knowledge_to_markdown(clean_ws, tmp_dir_p / f"{stem}.md", variant=variant)
                zf.write(str(md_txt), "考点融合复习讲义.md")
                tsv_tmp = export_knowledge_to_anki_tsv(clean_ws, tmp_dir_p / f"{stem}.tsv")
                zf.write(str(tsv_tmp), "分考点Anki记忆卡.tsv")
            zf.writestr("知识图谱.json", json.dumps(clean_ws.to_dict(), ensure_ascii=False, indent=2).encode("utf-8"))
            zf.writestr("导出清单.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        created.append(zp)

    return [str(p) for p in created]
