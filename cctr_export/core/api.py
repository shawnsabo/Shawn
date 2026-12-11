"""CCTRCloud API 客户端（含完整分页校验与严格富文本解码）"""
from __future__ import annotations

import random
from typing import Callable, Optional
from urllib.parse import quote

from .http_utils import ResilientHttpSession, sniff_image_mime
from .integrity import decode_rich_content, has_visible_rich_content, is_choice_question
from .models import ChapterType, Option, Practice, Question, QuestionType
from .security import rsa_encrypt

BASE = "https://api.cctrcloud.net/mobile/index.php"


def _encode_params(pairs: list[tuple[str, object]]) -> str:
    return "&".join(f"{k}={quote(str(v), safe='')}" for k, v in pairs)


class CCTRClient:
    def __init__(self, school_id: str, username: str, password: str):
        self.school_id = school_id
        self.username = username
        self.password = password
        self.key: str = ""
        self.last_missing_answer_ids: list[str] = []
        self._client = ResilientHttpSession(timeout=60.0, prefer_direct=True)

    # ── 图像验证码 ────────────────────────────────
    def fetch_captcha(self) -> bytes:
        """获取图像验证码二进制数据并校验图片魔数。"""
        r = self._client.get(
            f"{BASE}?act=seccode&op=makecode&t={random.random()}",
            timeout=15.0,
            retries=2,
        )
        r.raise_for_status()
        if not sniff_image_mime(r.content):
            snippet = r.text[:120].replace("\n", " ")
            raise RuntimeError(f"验证码接口未返回有效图片（HTTP {r.status_code}）: {snippet}")
        return r.content

    def _post_json(self, url: str, *, data: str, default_err: str) -> dict:
        r = self._client.post(
            url,
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        r.raise_for_status()
        d = r.json()
        if not isinstance(d, dict):
            raise RuntimeError(f"{default_err}：平台返回非 JSON 对象")
        if d.get("code") != 200:
            datas = d.get("datas")
            err = datas.get("error") if isinstance(datas, dict) else None
            raise RuntimeError(str(err or default_err))
        return d

    # ── 登录 ──────────────────────────────────────
    def login(self, captcha: str = "") -> None:
        d = self._post_json(
            f"{BASE}?act=login&op=getschoolData",
            data=_encode_params([("number", self.school_id)]),
            default_err="getschoolData 失败",
        )
        datas = d.get("datas")
        if not isinstance(datas, dict) or not datas.get("ID"):
            raise RuntimeError("未查询到学校 ID")
        real_school_id = datas["ID"]

        d = self._post_json(
            f"{BASE}?act=login",
            data=_encode_params([
                ("username", self.username),
                ("password", rsa_encrypt(self.password)),
                ("schoolid", real_school_id),
                ("client", "web"),
                ("captcha", captcha),
            ]),
            default_err="登录失败",
        )
        datas2 = d.get("datas")
        if not isinstance(datas2, dict) or not datas2.get("key"):
            raise RuntimeError("登录未返回有效会话令牌")
        self.key = str(datas2["key"])

    # ── 练习列表 ──────────────────────────────────
    def get_practice_list(self) -> list[Practice]:
        d = self._post_json(
            f"{BASE}?act=studentpracticeapi&op=getPractiseCourseList",
            data=_encode_params([("key", self.key)]),
            default_err="获取练习列表失败",
        )
        datas = d.get("datas")
        if not isinstance(datas, list):
            raise RuntimeError("平台返回的练习列表格式不正确")
        return [Practice.from_dict(x) for x in datas if isinstance(x, dict)]

    # ── 章节与题型 ────────────────────────────────
    def get_chapter_and_question_type(self, practice: Practice) -> tuple[list[ChapterType], list[QuestionType]]:
        d = self._post_json(
            f"{BASE}?act=studentpracticeapi&op=getChapterListAndQuestionTypeList",
            data=_encode_params([
                ("key", self.key),
                ("courseid", practice.courseid),
                ("practiseid", practice.practise_id),
            ]),
            default_err="获取章节题型失败",
        )
        datas = d.get("datas") or {}
        if not isinstance(datas, dict):
            return [], []
        chapters = [ChapterType.from_dict(x) for x in datas.get("chapterList", []) if isinstance(x, dict)]
        qtypes = [QuestionType.from_dict(x) for x in datas.get("questionTypeList", []) if isinstance(x, dict)]
        return chapters, qtypes

    # ── 题目列表（全量分页 + 完整性核对） ──────────
    def query_questions(
        self,
        practice: Practice,
        chapters: list[ChapterType] | None = None,
        question_types: list[QuestionType] | None = None,
        practiced: bool | None = None,
        page_count: int = 100,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> list[Question]:
        """读取题目；默认同时拉取未练习(0)与已练习(1)，按平台章节/题型排序并严格去重核对总数。"""
        self.last_missing_answer_ids = []
        chapter_map: dict[str, str] = {}
        chapter_order: dict[str, int] = {}
        type_map: dict[str, str] = {}
        type_order: dict[str, int] = {}
        try:
            cat_chapters, cat_types = self.get_chapter_and_question_type(practice)
            for idx, ch in enumerate(cat_chapters):
                chapter_map[str(ch.id)] = ch.name or "未分类章节"
                chapter_order[str(ch.id)] = idx
            for idx, qt in enumerate(cat_types):
                tid = str(qt.question_type_id or qt.id)
                type_map[tid] = qt.name
                type_order[tid] = idx
        except Exception:
            pass

        practice_types = [1] if practiced is True else ([0] if practiced is False else [0, 1])
        raw_items: list[dict] = []
        seen_raw_ids: set[str] = set()
        observed_reported_count: Optional[int] = None

        for pt in practice_types:
            first_raw, split, reported_count = self._fetch_question_page_raw(
                practice, 1, page_count, chapters, question_types, pt, id_param=""
            )
            if reported_count is not None:
                observed_reported_count = (
                    reported_count
                    if observed_reported_count is None
                    else max(observed_reported_count, reported_count)
                )

            # 平台对“未练习/已练习”任一状态均返回总题数 reported_count；若当前状态 list 与 split 均为空，说明该状态下本就无题
            if not first_raw and not split:
                continue

            bucket: list[dict] = list(first_raw)
            expected_bucket_count: Optional[int] = None
            if split:
                split_counts = [len([x for x in str(s).split(",") if x.strip()]) for s in split if str(s).strip()]
                if split_counts:
                    expected_bucket_count = sum(split_counts)
                if len(split) == 1 and expected_bucket_count and len(first_raw) < expected_bucket_count:
                    raise RuntimeError(f"平台未提供完整分页游标（{len(first_raw)}/{expected_bucket_count}），无法确认题目完整")
            # 注意：单状态(pt=0/1)下平台 reported_count 为总题数（未练+已练），不能拿单桶数量直接与总题数比较；由 expected_bucket_count 校验分片完整性

            for idx, sid in enumerate(split[1:], start=2):
                if not sid:
                    raise RuntimeError(f"第 {idx} 页分页游标无效，无法确认题目完整")
                page_raw, _, _ = self._fetch_question_page_raw(
                    practice, idx, page_count, chapters, question_types, pt, id_param=str(sid)
                )
                if not page_raw:
                    raise RuntimeError(f"第 {idx} 页返回为空，无法确认题目完整")
                bucket.extend(page_raw)

            bucket_ids: set[str] = set()
            for item in bucket:
                qid = str(item.get("questionid") or "").strip()
                if not qid or qid in bucket_ids:
                    raise RuntimeError(f"题目 ID 缺失或同状态页内重复：{qid or '(空)'}")
                bucket_ids.add(qid)

            if expected_bucket_count is not None and len(bucket) != expected_bucket_count:
                raise RuntimeError(f"分页题数不匹配：分片游标预期 {expected_bucket_count} 题，实际读取 {len(bucket)} 题")

            for item in bucket:
                qid = str(item.get("questionid") or "").strip()
                if qid in seen_raw_ids:
                    raise RuntimeError(f"题目 {qid} 在不同练习状态中重复，无法确认内容完整")
                seen_raw_ids.add(qid)
                raw_items.append(item)

            if progress_callback:
                progress_callback(len(raw_items), practice.question_count or len(raw_items))

        if practiced is None:
            if observed_reported_count is not None and len(raw_items) < observed_reported_count:
                raise RuntimeError(
                    f"练习「{practice.practice_name}」题数不匹配：接口报告 {observed_reported_count}，实际获得 {len(raw_items)}"
                )
            if (
                not chapters
                and not question_types
                and practice.question_count is not None
                and len(raw_items) < practice.question_count
            ):
                raise RuntimeError(
                    f"练习「{practice.practice_name}」总题数不匹配：平台报告 {practice.question_count}，实际获得 {len(raw_items)}"
                )

        raw_items.sort(
            key=lambda q: (
                chapter_order.get(str(q.get("chapterid") or ""), len(chapter_order)),
                type_order.get(str(q.get("questiontypeid") or ""), len(type_order)),
            )
        )
        return [self._parse_question(q, practice, chapter_map, type_map) for q in raw_items]

    def _fetch_question_page_raw(
        self,
        practice: Practice,
        page_index: int,
        page_count: int,
        chapters: list[ChapterType] | None,
        question_types: list[QuestionType] | None,
        practice_type: int,
        id_param: str,
    ) -> tuple[list[dict], list[str], Optional[int]]:
        params = [
            ("key", self.key),
            ("courseid", practice.courseid),
            ("practiseid", practice.practise_id),
            ("studentpractiseid", practice.id),
            ("teacherid", practice.teacher_id),
            ("pagecount", page_count),
            ("pageindex", page_index),
            ("practisetype", practice_type),
            ("statenum", 0),
            ("id", id_param),
            ("list", "true"),
            ("studentpractisequestioncount", practice.question_count if practice.question_count is not None else 0),
        ]
        body = _encode_params(params)
        if chapters:
            body += "&" + _encode_params([("chapterid", ",".join(c.id for c in chapters))])
        if question_types:
            body += "&" + _encode_params([("questiontypeid", ",".join(q.question_type_id or q.id for q in question_types))])

        d = self._post_json(
            f"{BASE}?act=studentpracticeapi&op=getStudentPractiseQuestionList",
            data=body,
            default_err="获取题目失败",
        )
        datas = d.get("datas") or {}
        raw_list = datas.get("questionlist")
        if not isinstance(raw_list, list):
            raise RuntimeError("平台返回的 questionlist 格式不正确")
        split = datas.get("split") or []
        if not isinstance(split, list):
            raise RuntimeError("平台返回的 split 分页字段格式不正确")
        qcount_raw = datas.get("questioncount")
        reported_count = int(str(qcount_raw)) if str(qcount_raw).isdigit() else None
        return raw_list, [str(x) for x in split], reported_count

    def _parse_question(
        self,
        raw: dict,
        practice: Practice,
        chapter_map: dict[str, str],
        type_map: dict[str, str],
    ) -> Question:
        qid = str(raw.get("questionid", "")).strip()
        if not qid:
            raise RuntimeError("平台返回题目缺少 questionid")

        subqs = raw.get("subquestions")
        if isinstance(subqs, str):
            s_sub = subqs.strip()
            has_subqs = bool(s_sub and s_sub not in ("[]", "null", "None"))
        else:
            has_subqs = bool(subqs)
        if has_subqs:
            raise RuntimeError(f"题目 {qid} 包含子题结构，暂无法保证完整导出")

        subject_html = decode_rich_content(raw.get("subjecthtml_svg"))
        if not subject_html:
            raise RuntimeError(f"题目 {qid} 缺少题干内容")

        raw_answer_html = decode_rich_content(raw.get("answerhtml_svg"))
        answer_html = raw_answer_html if has_visible_rich_content(raw_answer_html) else ""
        raw_analysis_html = decode_rich_content(raw.get("analysishtml_svg"))
        analysis_html = raw_analysis_html if has_visible_rich_content(raw_analysis_html) else ""

        qtype_id = str(raw.get("questiontypeid") or "").strip()
        qtype_name = type_map.get(qtype_id) or str(raw.get("questiontypename") or "").strip() or "未分类题型"
        choice = is_choice_question(qtype_name)

        options_raw = raw.get("options")
        if options_raw is not None and options_raw != "" and not isinstance(options_raw, list):
            raise RuntimeError(f"题目 {qid} 的选项格式不支持")
        has_options = isinstance(options_raw, list)
        options: list[Option] = []
        if has_options:
            if choice and len(options_raw) > 26:
                raise RuntimeError(f"题目 {qid} 的选项超过 26 个，无法确认字母标识")
            for opt in options_raw:
                opt_html = decode_rich_content(opt.get("questionoptionhtml_svg"))
                if not opt_html:
                    opt_html = str(opt.get("questionoptionhtml") or opt.get("content") or "").strip()
                if not opt_html:
                    raise RuntimeError(f"题目 {qid} 存在空选项，无法确认题目完整")
                is_true = str(opt.get("istrue", "")).strip().lower() in ("1", "true", "yes")
                options.append(Option(is_true=is_true, html=opt_html))

        raw_ans_str = ""
        for ans_key in ("answer", "rightanswer", "correctanswer", "standardanswer", "referenceanswer", "right_answer", "answertext"):
            if ans_key not in raw or raw.get(ans_key) is None:
                continue
            val = raw.get(ans_key)
            if isinstance(val, list):
                cand = "、".join(str(x).strip() for x in val if x is not None and str(x).strip())
            elif isinstance(val, bool):
                cand = "对" if val else "错"
            elif isinstance(val, (str, int, float)):
                cand = str(val).strip()
            else:
                if ans_key == "answer":
                    raise RuntimeError(f"题目 {qid} 的答案字段格式不支持")
                cand = ""
            if cand and (("<" not in cand or ">" not in cand) or has_visible_rich_content(cand)):
                raw_ans_str = cand
                break

        derived_answer = ""
        if choice and options:
            derived_answer = "、".join(chr(65 + idx) for idx, opt in enumerate(options) if opt.is_true)
        elif not choice and options:
            true_opts = [opt for opt in options if opt.is_true]
            if true_opts:
                derived_answer = (
                    true_opts[0].html
                    if len(true_opts) == 1
                    else "<div>" + "".join(f"<div>{opt.html}</div>" for opt in true_opts) + "</div>"
                )
            elif not (answer_html or raw_ans_str):
                # 填空题等非选择题若将标准答案存放在 options 中且未标 istrue，转为答案区展示并清空 options，防止无答案版泄露
                if len(options) == 1:
                    derived_answer = options[0].html
                else:
                    derived_answer = "<div>" + "".join(
                        f"<div><strong>（空 {idx + 1}）</strong>{opt.html}</div>" for idx, opt in enumerate(options)
                    ) + "</div>"
                options = []
                has_options = False

        answer = answer_html or raw_ans_str or derived_answer
        if not answer:
            self.last_missing_answer_ids.append(qid)
            answer = "（平台未提供参考答案）"

        chap_id = str(raw.get("chapterid") or "").strip()
        chap_name = chapter_map.get(chap_id) if chap_id and chap_id != "0" else "未分类章节"
        if not chap_name:
            chap_name = "未分类章节"

        return Question(
            id=f"{practice.id}:{qid}",
            question_type=qtype_name,
            subject_html=subject_html,
            answer=answer,
            has_options=has_options,
            options=options,
            subject_name=practice.lesson_name or practice.practice_name or "未分类学科",
            chapter_name=chap_name,
            analysis_html=analysis_html,
            is_choice=choice,
            chapter_id=chap_id,
            question_type_id=qtype_id,
        )

    def close(self):
        self._client.close()
