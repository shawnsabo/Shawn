/**
 * 知卷 · AI 备考工坊 — HarmonyOS NEXT AI 考点精编、板书识图、私教讲题、变式题验算与融合讲义导出引擎
 * 与桌面端 / Android 端 v5.5 黄金基线保持 100% 算法一致，严格遵循 ArkTS 静态类型规范。
 */
import { FormatConverter, ZipFileEntry } from './FormatConverter';
import { Integrity } from './Integrity';
import {
  AiConfig,
  AiProviderSpec,
  AiScenarioSpec,
  KnowledgeTopic,
  NoteItem,
  PreprocessSummary,
  QuestionItem,
  QuestionOption,
  WebAssistantSpec
} from './Models';

const SUBSCRIPT_CHARS: string = '₀₁₂₃₄₅₆₇₈₉';
const GENERIC_CHAPS: Set<string> = new Set<string>(['', '未分类章节', '未分类', '全部题目', '默认章节', '无章节', '其他']);
const STOP_WORDS: Set<string> = new Set<string>([
  '的', '了', '是', '在', '和', '与', '或', '及', '对', '中', '有', '为', '下', '上',
  '下列', '关于', '说法', '正确', '错误', '属于', '不是', '哪些', '哪项', '什么', '如果',
  '已知', '其中', '可以', '不能', '需要', '通过', '进行', '一个', '一种', '单选题', '多选题',
  '判断题', '填空题', '简答题', '计算题', '选择题', '问答题', '本题', '答案', '解析'
]);

const LATEX_PAIRS: string[][] = [
  ['\\geq', '≥'], ['\\ge', '≥'], ['\\leq', '≤'], ['\\le', '≤'],
  ['\\neq', '≠'], ['\\ne', '≠'], ['\\approx', '≈'], ['\\equiv', '≡'],
  ['\\times', '×'], ['\\cdot', '·'], ['\\div', '÷'], ['\\pm', '±'],
  ['\\infty', '∞'], ['\\leftrightarrow', '↔'], ['\\Leftrightarrow', '⇔'],
  ['\\rightarrow', '→'], ['\\to', '→'], ['\\Rightarrow', '⇒'],
  ['\\alpha', 'α'], ['\\beta', 'β'], ['\\gamma', 'γ'], ['\\delta', 'δ'],
  ['\\theta', 'θ'], ['\\lambda', 'λ'], ['\\mu', 'μ'], ['\\pi', 'π'],
  ['\\sigma', 'σ'], ['\\tau', 'τ'], ['\\phi', 'φ'], ['\\omega', 'ω'],
  ['\\Omega', 'Ω'], ['\\Delta', 'Δ'], ['\\sum', '∑'], ['\\int', '∫']
];

class NoteSection {
  noteId: string = '';
  noteTitle: string = '';
  heading: string = '';
  body: string = '';
  formulas: string[] = [];
  keyPoints: string[] = [];

  constructor(noteId: string, noteTitle: string, heading: string, body: string, formulas: string[], keyPoints: string[]) {
    this.noteId = noteId;
    this.noteTitle = noteTitle;
    this.heading = heading;
    this.body = body;
    this.formulas = formulas;
    this.keyPoints = keyPoints;
  }
}

export class CandidateDoc {
  id: string = '';
  titleBoost: string = '';
  body: string = '';

  constructor(id: string, titleBoost: string, body: string) {
    this.id = id;
    this.titleBoost = titleBoost;
    this.body = body;
  }
}

export class MatchScore {
  bestId: string = '';
  score: number = 0;

  constructor(bestId: string, score: number) {
    this.bestId = bestId;
    this.score = score;
  }
}

export class NoteStruct {
  topic: string = '';
  formulas: string[] = [];
  keyPoints: string[] = [];

  constructor(topic: string, formulas: string[], keyPoints: string[]) {
    this.topic = topic;
    this.formulas = formulas;
    this.keyPoints = keyPoints;
  }
}

export class RestoredGraph {
  title: string = '';
  questions: QuestionItem[] = [];
  notes: NoteItem[] = [];
  topics: KnowledgeTopic[] = [];

  constructor(title: string, questions: QuestionItem[], notes: NoteItem[], topics: KnowledgeTopic[]) {
    this.title = title;
    this.questions = questions;
    this.notes = notes;
    this.topics = topics;
  }
}

class PlainTriple {
  stem: string = '';
  answer: string = '';
  analysis: string = '';

  constructor(stem: string, answer: string, analysis: string) {
    this.stem = stem;
    this.answer = answer;
    this.analysis = analysis;
  }
}

class PostingItem {
  docIdx: number = 0;
  weight: number = 0;

  constructor(docIdx: number, weight: number) {
    this.docIdx = docIdx;
    this.weight = weight;
  }
}

export class TfidfIndex {
  private cids: string[] = [];
  private postings: Map<string, PostingItem[]> = new Map<string, PostingItem[]>();
  private idf: Map<string, number> = new Map<string, number>();
  private defaultIdf: number = 1.0;

  constructor(candidates: CandidateDoc[]) {
    const rawVecs: Map<string, number>[] = [];
    const df = new Map<string, number>();
    for (let i = 0; i < candidates.length; i++) {
      const c = candidates[i];
      const vec = new Map<string, number>();
      const bToks = AiKnowledgeEngine.tokenizeZh(c.body);
      for (let k = 0; k < bToks.length; k++) {
        const tk = bToks[k];
        vec.set(tk, (vec.get(tk) ?? 0) + 1.0);
      }
      if (c.titleBoost.length > 0) {
        const tToks = AiKnowledgeEngine.tokenizeZh(c.titleBoost);
        for (let k = 0; k < tToks.length; k++) {
          const tk = tToks[k];
          vec.set(tk, (vec.get(tk) ?? 0) + 2.2);
        }
      }
      this.cids.push(c.id);
      rawVecs.push(vec);
      vec.forEach((_v: number, tk: string): void => {
        df.set(tk, (df.get(tk) ?? 0) + 1);
      });
    }
    const nDocs = Math.max(1, rawVecs.length);
    this.defaultIdf = Math.log((nDocs + 1.0) / 1.0) + 1.0;
    df.forEach((cnt: number, tok: string): void => {
      this.idf.set(tok, Math.log((nDocs + 1.0) / (cnt + 0.5)) + 1.0);
    });
    for (let dIdx = 0; dIdx < rawVecs.length; dIdx++) {
      const vec = rawVecs[dIdx];
      if (vec.size === 0) {
        continue;
      }
      let sq = 0;
      const weighted = new Map<string, number>();
      vec.forEach((tfVal: number, tok: string): void => {
        const w = (1.0 + Math.log(tfVal)) * (this.idf.get(tok) ?? this.defaultIdf);
        weighted.set(tok, w);
        sq += w * w;
      });
      const norm = Math.max(1e-9, Math.sqrt(sq));
      weighted.forEach((w: number, tok: string): void => {
        const plist = this.postings.get(tok) || [];
        plist.push(new PostingItem(dIdx, w / norm));
        this.postings.set(tok, plist);
      });
    }
  }

  scoreAll(query: string): Map<string, number> {
    const res = new Map<string, number>();
    if (this.cids.length === 0) {
      return res;
    }
    const qTokens = AiKnowledgeEngine.tokenizeZh(query);
    if (qTokens.length === 0) {
      return res;
    }
    const qTf = new Map<string, number>();
    for (let i = 0; i < qTokens.length; i++) {
      qTf.set(qTokens[i], (qTf.get(qTokens[i]) ?? 0) + 1.0);
    }
    let qSq = 0;
    const qW = new Map<string, number>();
    qTf.forEach((cnt: number, tok: string): void => {
      const w = (1.0 + Math.log(cnt)) * (this.idf.get(tok) ?? this.defaultIdf);
      qW.set(tok, w);
      qSq += w * w;
    });
    const qNorm = Math.max(1e-9, Math.sqrt(qSq));
    const dots = new Map<number, number>();
    qW.forEach((qw: number, tok: string): void => {
      const plist = this.postings.get(tok);
      if (!plist) {
        return;
      }
      const qn = qw / qNorm;
      for (let i = 0; i < plist.length; i++) {
        const p = plist[i];
        dots.set(p.docIdx, (dots.get(p.docIdx) ?? 0) + qn * p.weight);
      }
    });
    dots.forEach((sim: number, idx: number): void => {
      res.set(this.cids[idx], sim);
    });
    return res;
  }

  bestMatch(query: string): MatchScore {
    if (this.cids.length === 0) {
      return new MatchScore('', 0);
    }
    const scores = this.scoreAll(query);
    if (scores.size === 0) {
      return new MatchScore(this.cids[0], 0);
    }
    let bestId = this.cids[0];
    let bestSim = -1;
    scores.forEach((sim: number, cid: string): void => {
      if (sim > bestSim) {
        bestSim = sim;
        bestId = cid;
      }
    });
    return new MatchScore(bestId, Math.max(0, bestSim));
  }
}

export class AiKnowledgeEngine {
  static readonly SCENARIOS: AiScenarioSpec[] = [
    new AiScenarioSpec(
      'standard',
      '🎯 考点精讲 + 真题',
      '你是一位严谨的高校金牌讲师与考前辅导专家',
      '提炼核心原理、解题抓手与高频避坑指南，将每道真题精准归入对应考点。'
    ),
    new AiScenarioSpec(
      'sprint',
      '🔥 考前急救冲刺',
      '你是一位擅长考前两小时突击提分的押题教练',
      '剔除冗长推导，直接给出必背结论、秒杀判据和考场最易丢分的陷阱。'
    ),
    new AiScenarioSpec(
      'formula',
      '🧮 公式计算通解',
      '你是一位理工科公式推导与计算题满分导师',
      '重点梳理物理量符号含义、单位换算、公式适用条件与标准解题步骤。'
    ),
    new AiScenarioSpec(
      'feynman',
      '🧠 大白话讲透',
      '你是一位擅长费曼学习法的通俗科普名师',
      '用直白生活类比讲清抽象概念，再落回标准考试表述与得分关键词。'
    )
  ];

  static readonly WEB_ASSISTANTS: WebAssistantSpec[] = [
    new WebAssistantSpec('doubao', '豆包 AI', 'https://www.doubao.com/chat/'),
    new WebAssistantSpec('qianwen', '通义千问', 'https://tongyi.aliyun.com/qianwen/'),
    new WebAssistantSpec('kimi', 'Kimi 助手', 'https://kimi.moonshot.cn/'),
    new WebAssistantSpec('yuanbao', '腾讯元宝', 'https://yuanbao.tencent.com/chat')
  ];

  static readonly PROVIDERS: AiProviderSpec[] = [
    new AiProviderSpec('lan_zhijuan', '局域网直连电脑「知卷内置 AI / Ollama」', 'http://192.168.1.100:11434/v1', 'qwen3_1.7b'),
    new AiProviderSpec('siliconflow', '硅基流动 SiliconFlow', 'https://api.siliconflow.cn/v1', 'Qwen/Qwen3-8B'),
    new AiProviderSpec('dashscope', '阿里云百炼通义千问', 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen-plus'),
    new AiProviderSpec('deepseek', 'DeepSeek 官方', 'https://api.deepseek.com/v1', 'deepseek-chat'),
    new AiProviderSpec('volcengine', '字节火山方舟豆包', 'https://ark.cn-beijing.volces.com/api/v3', 'doubao-1-5-pro-32k-250115')
  ];

  // ── 1. 公式美化与子句级规范化去重 ──────────────────────────────────────

  static prettifyMathText(raw: string): string {
    if (!raw || raw.length === 0) {
      return '';
    }
    let s = raw
      .replace(/\\\(\s*/g, '')
      .replace(/\s*\\\)/g, '')
      .replace(/\\\[\s*/g, '')
      .replace(/\s*\\\]/g, '')
      .replace(/\$\$([^$]+)\$\$/g, '$1')
      .replace(/\$([^$\n]{1,120})\$/g, '$1')
      .replace(/\\(?:text|mathrm|mathbf)\{([^{}]*)\}/g, '$1');

    for (let pass = 0; pass < 2; pass++) {
      s = s.replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, (_all: string, nRaw: string, dRaw: string): string => {
        const num = nRaw.trim();
        const den = dRaw.trim();
        const ns = /[+\-\s]/.test(num) ? `(${num})` : num;
        const singleDen = /^(?:[0-9]+|[A-Za-zα-ωΑ-Ω])$/.test(den);
        const ds = singleDen ? den : `(${den})`;
        return `${ns}/${ds}`;
      });
    }
    s = s.replace(/\\sqrt\{([^{}]+)\}/g, '√($1)');
    s = s.replace(/\\lim_\{([^{}]+)\}/g, 'lim($1)');
    for (let i = 0; i < LATEX_PAIRS.length; i++) {
      s = s.split(LATEX_PAIRS[i][0]).join(LATEX_PAIRS[i][1]);
    }
    s = s
      .replace(/\\log/g, 'log')
      .replace(/\\lg/g, 'lg')
      .replace(/\\ln/g, 'ln')
      .replace(/\\sin/g, 'sin')
      .replace(/\\cos/g, 'cos')
      .replace(/\\tan/g, 'tan');
    s = s.replace(/_(?:\{([0-9]+)\}|([0-9]))(?![0-9])/g, (_all: string, g1: string, g2: string): string => {
      const dStr = g1 || g2 || '';
      let sub = '';
      for (let k = 0; k < dStr.length; k++) {
        const code = dStr.charCodeAt(k) - 48;
        sub += code >= 0 && code <= 9 ? SUBSCRIPT_CHARS.charAt(code) : dStr.charAt(k);
      }
      return sub;
    });
    s = s.replace(/_\{([^{}]+)\}/g, '_$1').replace(/\^\{([^{}]+)\}/g, '^($1)');
    s = s.split('<->').join('↔').split('>=').join('≥').split('<=').join('≤');
    s = s.replace(/(?<![<=\-])->(?![>])/g, '→');
    return s;
  }

  private static formulaClauseKeys(formula: string): string[] {
    const clean = AiKnowledgeEngine.prettifyMathText(formula).replace(/\[[^\]]*\]/g, '');
    const parts = clean.split(/[;；,，]+/);
    const keys: string[] = [];
    for (let i = 0; i < parts.length; i++) {
      const p = parts[i].trim();
      if (p.length === 0 || !/[=≈≥≤↔⇔∝→<>]/.test(p)) {
        continue;
      }
      const k = p
        .toLowerCase()
        .replace(/₀/g, '0')
        .replace(/₁/g, '1')
        .replace(/₂/g, '2')
        .replace(/_(?:max|min)\b/g, '')
        .replace(/(?:max|min)\b/g, '')
        .replace(/[\s()_·*]+/g, '');
      if (k.length >= 3) {
        keys.push(k);
      }
    }
    if (keys.length === 0) {
      const fb = clean.toLowerCase().replace(/[\s()_·*]+/g, '');
      if (fb.length >= 3) {
        keys.push(fb);
      }
    }
    return keys;
  }

  static dedupeMathFormulas(rawFormulas: string[], limit: number = 8): string[] {
    const out: string[] = [];
    const covered: string[] = [];
    const prefixRe = /^(?:\d{1,2}[.、)]\s*)?[\u4e00-\u9fffA-Za-z\s]{1,12}[:：]\s*/;

    for (let i = 0; i < rawFormulas.length; i++) {
      let cf = AiKnowledgeEngine.prettifyMathText((rawFormulas[i] || '').trim());
      cf = cf.replace(prefixRe, '').trim();
      if (cf.length < 3 || cf.length > 90 || !/[=≈≥≤↔⇔∝→<>]/.test(cf)) {
        continue;
      }
      let cjkCount = 0;
      for (let k = 0; k < cf.length; k++) {
        const ch = cf.charCodeAt(k);
        if (ch >= 0x4e00 && ch <= 0x9fff) {
          cjkCount++;
        }
      }
      if (cjkCount > 12) {
        continue;
      }
      const ckeys = AiKnowledgeEngine.formulaClauseKeys(cf);
      if (ckeys.length === 0) {
        continue;
      }
      let allCovered = true;
      for (let ci = 0; ci < ckeys.length; ci++) {
        const ck = ckeys[ci];
        let matched = false;
        for (let ei = 0; ei < covered.length; ei++) {
          const ex = covered[ei];
          if (ck === ex || ((ck.includes(ex) || ex.includes(ck)) && Math.min(ck.length, ex.length) >= 5)) {
            matched = true;
            break;
          }
        }
        if (!matched) {
          allCovered = false;
          break;
        }
      }
      if (allCovered) {
        continue;
      }
      out.push(cf);
      for (let ci = 0; ci < ckeys.length; ci++) {
        if (!covered.includes(ckeys[ci])) {
          covered.push(ckeys[ci]);
        }
      }
      if (out.length >= limit) {
        break;
      }
    }
    return out;
  }

  // ── 2. 课堂资料清洗与结构化提炼 ────────────────────────────────────────

  static cleanNoteText(rawText: string): string {
    if (!rawText || rawText.trim().length === 0) {
      return '';
    }
    const rawLines = rawText.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
    const freq = new Map<string, number>();
    for (let i = 0; i < rawLines.length; i++) {
      const t = rawLines[i].trim();
      if (t.length >= 4 && t.length <= 45) {
        freq.set(t, (freq.get(t) ?? 0) + 1);
      }
    }
    const pageNoRe = /^(?:第\s*\d+\s*页(?:\s*[/共]\s*\d+\s*页?)?|Page\s*\d+(?:\s*of\s*\d+)?|\d+\s*\/\s*\d+)$/i;
    const filtered: string[] = [];
    for (let i = 0; i < rawLines.length; i++) {
      const t = rawLines[i].trim();
      if (pageNoRe.test(t)) {
        continue;
      }
      if ((freq.get(t) ?? 0) >= 3 && !t.startsWith('#') && !/[=≈≥≤↔⇔∝→<>]/.test(t)) {
        continue;
      }
      filtered.push(rawLines[i].trimEnd());
    }
    let out = '';
    for (let i = 0; i < filtered.length; i++) {
      const t = filtered[i].trim();
      if (t.length === 0) {
        if (out.length > 0 && !out.endsWith('\n\n')) {
          out += '\n\n';
        }
        continue;
      }
      if (out.length > 0 && !out.endsWith('\n')) {
        const prev = out.charCodeAt(out.length - 1);
        const cur = t.charCodeAt(0);
        const prevCjk = prev >= 0x4e00 && prev <= 0x9fff;
        const curCjk = cur >= 0x4e00 && cur <= 0x9fff;
        const isHeadOrBullet = t.startsWith('#') || t.startsWith('-') || t.startsWith('*') || /^\d+[.、)]/.test(t);
        if (prevCjk && curCjk && !isHeadOrBullet) {
          out += t;
        } else {
          out += '\n' + t;
        }
      } else {
        out += t;
      }
    }
    return out.trim();
  }

  static extractNoteStructure(text: string, fallbackTitle: string = '课堂资料'): NoteStruct {
    const cleaned = AiKnowledgeEngine.cleanNoteText(text);
    let topic = fallbackTitle;
    const formulas: string[] = [];
    const keyPoints: string[] = [];
    const lines = cleaned.split('\n');
    for (let i = 0; i < lines.length; i++) {
      const s = lines[i].trim();
      if (s.length === 0) {
        continue;
      }
      if (s.startsWith('#')) {
        const h = s.replace(/^#+\s*/, '').trim();
        if (h.length > 0 && topic === fallbackTitle) {
          topic = h.slice(0, 36);
        }
        continue;
      }
      if (/[=≈≥≤↔⇔∝→<>]/.test(s) && s.length >= 4 && s.length <= 95) {
        formulas.push(s.replace(/^[-*]\s*/, '').trim());
      }
      if (
        s.startsWith('-') || s.startsWith('*') || s.includes('重点') ||
        s.includes('注意') || s.includes('易错') || s.includes('核心') || /^\d{1,2}[.、)]/.test(s)
      ) {
        const kp = AiKnowledgeEngine.prettifyMathText(s.replace(/^[-*]\s*/, '').trim()).slice(0, 140);
        if (!keyPoints.includes(kp) && keyPoints.length < 8) {
          keyPoints.push(kp);
        }
      }
    }
    return new NoteStruct(topic, AiKnowledgeEngine.dedupeMathFormulas(formulas, 8), keyPoints);
  }

  static importNoteFromBytes(fileName: string, bytes: Uint8Array): NoteItem {
    const ext = fileName.includes('.') ? fileName.slice(fileName.lastIndexOf('.') + 1).toLowerCase() : '';
    const baseTitle = fileName.replace(/\.[^.]+$/, '') || '课堂笔记';
    const nid = `nt_${Date.now()}_${Math.floor(Math.random() * 10000)}`;
    if (ext === 'png' || ext === 'jpg' || ext === 'jpeg' || ext === 'webp' || ext === 'bmp') {
      const mime = ext === 'png' ? 'image/png' : 'image/jpeg';
      return new NoteItem(nid, baseTitle, 'image', '', `data:${mime};base64,${Integrity.base64Encode(bytes)}`, '', [], [], baseTitle);
    }
    let raw = '';
    if (ext === 'pdf') {
      throw new Error('鸿蒙端暂不支持直接提取二进制或扫描 PDF 文字，请转为 Word/Markdown/TXT 或截图拍照后导入');
    } else if (ext === 'docx') {
      const entries = FormatConverter.readZipEntries(bytes);
      const doc = entries.get('word/document.xml');
      if (doc) {
        raw = FormatConverter.extractDocxParagraphs(Integrity.bytesToUtf8(doc));
      }
    } else if (ext === 'pptx') {
      const entries = FormatConverter.readZipEntries(bytes);
      const slideNames: string[] = [];
      entries.forEach((_v: Uint8Array, k: string): void => {
        if (/^ppt\/slides\/slide\d+\.xml$/i.test(k)) {
          slideNames.push(k);
        }
      });
      slideNames.sort((a: string, b: string): number => {
        const na = Number((a.match(/slide(\d+)\.xml/i) || ['', '0'])[1]);
        const nb = Number((b.match(/slide(\d+)\.xml/i) || ['', '0'])[1]);
        return na - nb;
      });
      const slideLines: string[] = [];
      for (let i = 0; i < slideNames.length; i++) {
        const sb = entries.get(slideNames[i]);
        if (!sb) {
          continue;
        }
        const xml = Integrity.bytesToUtf8(sb);
        const runs = xml.match(/<a:t\b[^>]*>([\s\S]*?)<\/a:t>/g) || [];
        let txt = '';
        for (let r = 0; r < runs.length; r++) {
          txt += FormatConverter.unescapeXml(runs[r].replace(/^<a:t\b[^>]*>|<\/a:t>$/g, '')) + ' ';
        }
        if (txt.trim().length > 0) {
          slideLines.push(`[幻灯片 ${i + 1}] ${txt.trim()}`);
        }
      }
      raw = slideLines.join('\n');
    } else {
      raw = Integrity.bytesToUtf8(bytes);
    }
    const cleaned = AiKnowledgeEngine.cleanNoteText(raw);
    const st = AiKnowledgeEngine.extractNoteStructure(cleaned, baseTitle);
    return new NoteItem(nid, st.topic || baseTitle, ext || 'md', cleaned, '', '', st.formulas, st.keyPoints, st.topic);
  }

  // ── 3. 中文分词、3-Shingle 查重、分节隔离与 TF-IDF 语义融合 ─────────────

  static tokenizeZh(text: string): string[] {
    const lower = text.toLowerCase();
    const tokens: string[] = [];
    const enMatches = lower.match(/[a-z0-9_+#]{2,}/g) || [];
    for (let i = 0; i < enMatches.length; i++) {
      if (!STOP_WORDS.has(enMatches[i])) {
        tokens.push(enMatches[i]);
      }
    }
    const zhMatches = lower.match(/[\u4e00-\u9fff]{2,}/g) || [];
    for (let i = 0; i < zhMatches.length; i++) {
      const seg = zhMatches[i];
      if (seg.length <= 4) {
        if (!STOP_WORDS.has(seg)) {
          tokens.push(seg);
        }
      } else {
        for (let k = 0; k <= seg.length - 2; k++) {
          const bi = seg.slice(k, k + 2);
          if (!STOP_WORDS.has(bi)) {
            tokens.push(bi);
          }
        }
        for (let k = 0; k <= seg.length - 3; k++) {
          const tri = seg.slice(k, k + 3);
          if (!STOP_WORDS.has(tri)) {
            tokens.push(tri);
          }
        }
      }
    }
    return tokens;
  }

  static analyzePreprocess(questions: QuestionItem[], notes: NoteItem[]): PreprocessSummary {
    const summary = new PreprocessSummary();
    summary.questionCount = questions.length;
    summary.noteCount = notes.length;

    const qShingles: Set<string>[] = [];
    for (let i = 0; i < questions.length; i++) {
      const norm = Integrity.htmlToPlainText(questions[i].subjectHtml)
        .replace(/^(?:第?\s*\d+\s*[题.、)）]|\[\s*[^\]]+\s*])\s*/, '')
        .replace(/[\s，。？！、；：""''（）(),.?]+/g, '')
        .toLowerCase();
      const set = new Set<string>();
      if (norm.length >= 3) {
        for (let k = 0; k <= norm.length - 3; k++) {
          set.add(norm.slice(k, k + 3));
        }
      } else if (norm.length > 0) {
        set.add(norm);
      }
      qShingles.push(set);
    }

    let dupCount = 0;
    for (let i = 0; i < qShingles.length; i++) {
      const sA = qShingles[i];
      if (sA.size === 0) {
        continue;
      }
      for (let j = 0; j < i; j++) {
        const sB = qShingles[j];
        if (sB.size === 0) {
          continue;
        }
        let inter = 0;
        sA.forEach((v: string): void => {
          if (sB.has(v)) {
            inter++;
          }
        });
        const union = Math.max(1, sA.size + sB.size - inter);
        if (inter / union >= 0.72) {
          dupCount++;
          break;
        }
      }
    }
    summary.nearDuplicateCount = dupCount;

    const freq = new Map<string, number>();
    for (let i = 0; i < questions.length; i++) {
      const uniq = new Set<string>(AiKnowledgeEngine.tokenizeZh(Integrity.htmlToPlainText(questions[i].subjectHtml)));
      uniq.forEach((tk: string): void => {
        if (tk.length >= 2 && tk.length <= 8) {
          freq.set(tk, (freq.get(tk) ?? 0) + 1);
        }
      });
    }
    let imgNotes = 0;
    let formulaTotal = 0;
    for (let i = 0; i < notes.length; i++) {
      if (notes[i].sourceType === 'image') {
        imgNotes++;
      }
      formulaTotal += notes[i].formulas.length;
      const uniq = new Set<string>(AiKnowledgeEngine.tokenizeZh(notes[i].ocrSummary || notes[i].rawText));
      uniq.forEach((tk: string): void => {
        if (tk.length >= 2 && tk.length <= 8) {
          freq.set(tk, (freq.get(tk) ?? 0) + 2);
        }
      });
    }
    summary.imageNoteCount = imgNotes;
    summary.formulaCount = formulaTotal;

    const entries: [string, number][] = [];
    freq.forEach((v: number, k: string): void => {
      entries.push([k, v]);
    });
    entries.sort((a: [string, number], b: [string, number]): number => b[1] - a[1]);
    summary.keyPhrases = entries.slice(0, 6).map((e: [string, number]): string => e[0]);

    let line = `已就绪：${questions.length} 题`;
    if (dupCount > 0) {
      line += `（含 ${dupCount} 近似题）`;
    }
    if (notes.length > 0) {
      line += ` · ${notes.length} 份资料`;
    }
    if (formulaTotal > 0) {
      line += ` · ${formulaTotal} 条公式`;
    }
    summary.summaryLine = line;
    return summary;
  }

  private static splitNoteSections(note: NoteItem): NoteSection[] {
    const txt = (note.rawText || note.ocrSummary || '').trim();
    if (txt.length === 0) {
      return [
        new NoteSection(
          note.id,
          note.title,
          note.suggestedTopic || note.title,
          '',
          AiKnowledgeEngine.dedupeMathFormulas(note.formulas, 8),
          note.keyPoints.slice(0, 8)
        )
      ];
    }

    const headRe = /^(?:#{1,3}\s+(.+)|((?:第[一二三四五六七八九十\d]+[章节讲课部分]|专题[一二三四五六七八九十\d]+)\s*[:：·\s]*.+))$/;
    const numPointRe = /^\d{1,2}[.、)]\s*([^:：]{2,20})[:：]\s*(.+)$/;
    let rawSecs: [string, string[]][] = [];
    let curHead = note.suggestedTopic || note.title;
    let curLines: string[] = [];
    const lines = txt.split('\n');

    for (let i = 0; i < lines.length; i++) {
      const s = lines[i].trim();
      const m = s.length > 0 ? s.match(headRe) : null;
      if (m) {
        if (curLines.some((x: string): boolean => x.trim().length > 0)) {
          rawSecs.push([curHead, curLines]);
        }
        curHead = (m[1] || m[2] || s).trim().slice(0, 42);
        curLines = [];
      } else {
        curLines.push(lines[i]);
      }
    }
    if (curLines.some((x: string): boolean => x.trim().length > 0)) {
      rawSecs.push([curHead, curLines]);
    }

    if (rawSecs.length <= 1) {
      const numbered: [string, string[]][] = [];
      for (let i = 0; i < lines.length; i++) {
        const s = lines[i].trim();
        const mp = s.match(numPointRe);
        if (mp) {
          numbered.push([mp[1].trim(), [s]]);
        }
      }
      if (numbered.length >= 2) {
        rawSecs = numbered;
      }
    }

    if (rawSecs.length <= 1) {
      const ext = AiKnowledgeEngine.extractNoteStructure(txt, curHead);
      return [
        new NoteSection(
          note.id,
          note.title,
          curHead,
          (note.ocrSummary || txt).slice(0, 800),
          AiKnowledgeEngine.dedupeMathFormulas(note.formulas.concat(ext.formulas), 8),
          note.keyPoints.concat(ext.keyPoints).slice(0, 8)
        )
      ];
    }

    const out: NoteSection[] = [];
    for (let i = 0; i < rawSecs.length; i++) {
      const head = rawSecs[i][0];
      const bodyStr = rawSecs[i][1].join('\n').trim();
      if (bodyStr.length === 0) {
        continue;
      }
      const ext = AiKnowledgeEngine.extractNoteStructure(`# ${head}\n${bodyStr}`, head);
      out.push(new NoteSection(note.id, note.title, head, bodyStr.slice(0, 800), ext.formulas, ext.keyPoints));
    }
    return out;
  }

  static tfidfMatchBest(query: string, candidates: CandidateDoc[]): MatchScore {
    if (candidates.length === 0) {
      return new MatchScore('', 0);
    }
    return new TfidfIndex(candidates).bestMatch(query);
  }

  private static extractKeyphrases(texts: string[], topK: number = 18): string[] {
    const funcSplitRe = /(?:关于|下列|说法|正确|错误|满足|违背|决定|消除|引入|导致|混淆|结合|可知|属于|不是|具有|采用|通过|实现|进行|分析)|[的了在是和与及或把被将对为于中上下第个种类题选有而其之这那每各都也仅只就并但若则等以从到由按使让给向]+/;
    const suffixRe = /(?:定理|变换|公式|协议|算法|方程|矩阵|函数|模型|分析|频率|频谱|原理|控制|容量|机制|效应|曲线|电路|响应|信号|滤波|滤波器|极点|调制)$/;
    const pureCjkRe = /^[\u4e00-\u9fff]+$/;
    const tf = new Map<string, number>();
    const df = new Map<string, number>();
    const naturalSet = new Set<string>();

    for (let ti = 0; ti < texts.length; ti++) {
      const raw = texts[ti];
      if (!raw || raw.trim().length === 0) {
        continue;
      }
      const docTerms = new Set<string>();
      const enMatches = raw.match(/[A-Za-z][A-Za-z0-9_+-]{1,18}/g) || [];
      for (let i = 0; i < enMatches.length; i++) {
        const term = enMatches[i];
        if (!STOP_WORDS.has(term.toLowerCase())) {
          tf.set(term, (tf.get(term) ?? 0) + 1);
          docTerms.add(term);
          naturalSet.add(term);
        }
      }
      const cjkChunks = raw.match(/[\u4e00-\u9fff]{2,}/g) || [];
      for (let ci = 0; ci < cjkChunks.length; ci++) {
        const segs = cjkChunks[ci].split(funcSplitRe);
        for (let si = 0; si < segs.length; si++) {
          const seg = segs[si].trim();
          if (seg.length < 2) {
            continue;
          }
          if (seg.length <= 7) {
            if (!STOP_WORDS.has(seg)) {
              tf.set(seg, (tf.get(seg) ?? 0) + 1);
              docTerms.add(seg);
              naturalSet.add(seg);
            }
          } else {
            const subs: string[] = [seg.slice(0, 4), seg.slice(seg.length - 4)];
            for (let k = 0; k < subs.length; k++) {
              const sub = subs[k];
              if (sub.length >= 2 && !STOP_WORDS.has(sub)) {
                tf.set(sub, (tf.get(sub) ?? 0) + 1);
                docTerms.add(sub);
              }
            }
          }
        }
      }
      docTerms.forEach((dt: string): void => {
        df.set(dt, (df.get(dt) ?? 0) + 1);
      });
    }

    const scored: [number, string][] = [];
    tf.forEach((cnt: number, term: string): void => {
      const dCnt = df.get(term) ?? 0;
      const isCjk = pureCjkRe.test(term);
      const natBonus = naturalSet.has(term) ? 1.45 : 1.0;
      const lenBonus = isCjk && term.length >= 3 && term.length <= 6 ? 1.25 : 1.0;
      const sfxBonus = isCjk && suffixRe.test(term) ? 1.35 : 1.0;
      scored.push([cnt * (1.0 + 0.35 * dCnt) * natBonus * lenBonus * sfxBonus, term]);
    });
    scored.sort((a: [number, string], b: [number, string]): number =>
      b[0] !== a[0] ? b[0] - a[0] : b[1].length - a[1].length
    );

    const selected: string[] = [];
    for (let i = 0; i < scored.length; i++) {
      const cand = scored[i][1];
      const cl = cand.toLowerCase();
      let dup = false;
      for (let k = 0; k < selected.length; k++) {
        const sl = selected[k].toLowerCase();
        if (cl === sl || cl.includes(sl) || sl.includes(cl)) {
          dup = true;
          break;
        }
      }
      if (!dup) {
        selected.push(cand);
        if (selected.length >= topK) {
          break;
        }
      }
    }
    return selected;
  }

  private static clusterUncategorizedQuestions(uncat: QuestionItem[], qPlain: Map<string, PlainTriple>): Map<string, QuestionItem[]> {
    const out = new Map<string, QuestionItem[]>();
    if (uncat.length <= 1) {
      out.set('核心综合考点', uncat);
      return out;
    }
    const stemTexts: string[] = [];
    for (let i = 0; i < uncat.length; i++) {
      const p = qPlain.get(uncat[i].id);
      stemTexts.push(p ? `${p.stem} ${p.answer.slice(0, 60)}` : Integrity.htmlToPlainText(uncat[i].subjectHtml));
    }
    const candidates = AiKnowledgeEngine.extractKeyphrases(stemTexts, 24);
    const minHits = uncat.length < 6 ? 1 : 2;
    const maxHits = uncat.length < 6 ? uncat.length : Math.max(3, Math.floor(uncat.length * 0.55));
    const maxAnchors = uncat.length < 6 ? 3 : 7;
    const anchors: string[] = [];
    for (let i = 0; i < candidates.length; i++) {
      const tl = candidates[i].toLowerCase();
      let hits = 0;
      for (let k = 0; k < stemTexts.length; k++) {
        if (stemTexts[k].toLowerCase().includes(tl)) {
          hits++;
        }
      }
      if (hits >= minHits && hits <= maxHits) {
        anchors.push(candidates[i]);
        if (anchors.length >= maxAnchors) {
          break;
        }
      }
    }
    if (anchors.length < 2) {
      out.set(anchors.length === 1 ? `专题：${anchors[0]}` : '核心综合考点', uncat);
      return out;
    }
    const anchorIdx = new TfidfIndex(anchors.map((a: string): CandidateDoc => new CandidateDoc(`专题：${a}`, a, a)));
    for (let i = 0; i < uncat.length; i++) {
      const m = anchorIdx.bestMatch(stemTexts[i]);
      const key = m.bestId.length > 0 && m.score >= 0.08 ? m.bestId : '核心综合考点';
      const list = out.get(key) || [];
      list.push(uncat[i]);
      out.set(key, list);
    }
    return out;
  }

  static offlineClassifyAndFuse(questions: QuestionItem[], notes: NoteItem[]): KnowledgeTopic[] {
    const qPlain = new Map<string, PlainTriple>();
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      qPlain.set(
        q.id,
        new PlainTriple(
          Integrity.htmlToPlainText(q.subjectHtml),
          Integrity.htmlToPlainText(q.answer),
          Integrity.htmlToPlainText(q.analysisHtml)
        )
      );
    }

    const allSections: NoteSection[] = [];
    for (let i = 0; i < notes.length; i++) {
      const secs = AiKnowledgeEngine.splitNoteSections(notes[i]);
      for (let k = 0; k < secs.length; k++) {
        allSections.push(secs[k]);
      }
    }
    const secIndex = new TfidfIndex(
      allSections.map((s: NoteSection, idx: number): CandidateDoc =>
        new CandidateDoc(`sec_${idx}`, `${s.heading} ${s.formulas.join(' ')}`, `${s.body} ${s.keyPoints.join(' ')}`)
      )
    );

    const groups = new Map<string, QuestionItem[]>();
    const pendingUncat: QuestionItem[] = [];
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      const ch = q.chapterName.trim();
      if (!GENERIC_CHAPS.has(ch)) {
        const list = groups.get(ch) || [];
        list.push(q);
        groups.set(ch, list);
      } else {
        pendingUncat.push(q);
      }
    }

    const stillUncat: QuestionItem[] = [];
    if (pendingUncat.length > 0 && groups.size > 0) {
      const chapCands: CandidateDoc[] = [];
      groups.forEach((gqs: QuestionItem[], cname: string): void => {
        const blob = gqs.slice(0, 10)
          .map((x: QuestionItem): string => {
            const p = qPlain.get(x.id);
            return p ? `${p.stem.slice(0, 150)} ${p.answer.slice(0, 60)}` : '';
          })
          .join(' ');
        chapCands.push(new CandidateDoc(cname, cname, blob));
      });
      const chapIdx = new TfidfIndex(chapCands);
      for (let i = 0; i < pendingUncat.length; i++) {
        const q = pendingUncat[i];
        const p = qPlain.get(q.id);
        const m = chapIdx.bestMatch(p ? `${p.stem} ${p.answer} ${p.analysis}` : '');
        if (m.bestId.length > 0 && m.score >= 0.03) {
          const list = groups.get(m.bestId) || [];
          list.push(q);
          groups.set(m.bestId, list);
        } else {
          stillUncat.push(q);
        }
      }
    } else {
      for (let i = 0; i < pendingUncat.length; i++) {
        stillUncat.push(pendingUncat[i]);
      }
    }

    const trulyUncat: QuestionItem[] = [];
    if (stillUncat.length > 0 && allSections.length > 0) {
      for (let i = 0; i < stillUncat.length; i++) {
        const q = stillUncat[i];
        const p = qPlain.get(q.id);
        const m = secIndex.bestMatch(p ? `${p.stem} ${p.answer} ${p.analysis}` : '');
        if (m.bestId.length > 0 && m.score >= 0.08) {
          const secIdx = Number(m.bestId.slice(4));
          const sec = allSections[secIdx];
          const key = sec.heading || sec.noteTitle || '核心综合考点';
          const list = groups.get(key) || [];
          list.push(q);
          groups.set(key, list);
        } else {
          trulyUncat.push(q);
        }
      }
    } else {
      for (let i = 0; i < stillUncat.length; i++) {
        trulyUncat.push(stillUncat[i]);
      }
    }

    if (trulyUncat.length > 0) {
      const clusters = AiKnowledgeEngine.clusterUncategorizedQuestions(trulyUncat, qPlain);
      clusters.forEach((sub: QuestionItem[], cname: string): void => {
        const list = groups.get(cname) || [];
        for (let k = 0; k < sub.length; k++) {
          list.push(sub[k]);
        }
        groups.set(cname, list);
      });
    }

    const highThresh = questions.length <= 20
      ? Math.max(4, Math.floor((questions.length + 2) / 3))
      : Math.max(8, Math.floor(questions.length / 4));

    const topics: KnowledgeTopic[] = [];
    let tCounter = 1;
    groups.forEach((qList: QuestionItem[], tname: string): void => {
      const tQuery = `${tname} ` + qList.slice(0, 12)
        .map((q: QuestionItem): string => {
          const p = qPlain.get(q.id);
          return p ? `${p.stem.slice(0, 120)} ${p.answer.slice(0, 40)}` : '';
        })
        .join(' ');
      const secScores = allSections.length > 0 ? secIndex.scoreAll(tQuery) : new Map<string, number>();
      const summaryLines: string[] = [`本考点共汇集 **${qList.length}** 道配套真题。`];
      const formulas: string[] = [];
      const noteIds: string[] = [];

      for (let si = 0; si < allSections.length; si++) {
        const sec = allSections[si];
        const directHit = sec.heading.length >= 3 && (sec.heading.includes(tname) || tname.includes(sec.heading));
        const simHit = !directHit && (secScores.get(`sec_${si}`) ?? 0) >= 0.11;
        if (directHit || simHit) {
          if (!noteIds.includes(sec.noteId)) {
            noteIds.push(sec.noteId);
          }
          const snippet = (sec.body || sec.keyPoints.slice(0, 6).map((k: string): string => `- ${k}`).join('\n')).trim().slice(0, 520);
          if (snippet.length > 0) {
            summaryLines.push(`**课堂讲义《${sec.heading}》精要：**\n${AiKnowledgeEngine.prettifyMathText(snippet)}`);
          }
          for (let fi = 0; fi < sec.formulas.length; fi++) {
            formulas.push(sec.formulas[fi]);
          }
        }
      }

      const imp = qList.length >= highThresh ? '核心高频' : (qList.length >= 3 ? '重要掌握' : '基础了解');
      topics.push(
        new KnowledgeTopic(
          `tp_${tCounter++}`,
          tname,
          imp,
          summaryLines.join('\n\n'),
          AiKnowledgeEngine.dedupeMathFormulas(formulas, 8),
          noteIds,
          qList.map((q: QuestionItem): string => q.id)
        )
      );
    });

    // 跨章板书公式按专题二次精准路由，杜绝跨章节串公式
    if (topics.length >= 2 && notes.length > 0) {
      const topicIdx = new TfidfIndex(
        topics.map((tp: KnowledgeTopic): CandidateDoc => {
          const qBlob = tp.questionIds.slice(0, 10)
            .map((qid: string): string => {
              const p = qPlain.get(qid);
              return p ? `${p.stem.slice(0, 140)} ${p.answer.slice(0, 60)}` : '';
            })
            .join(' ');
          return new CandidateDoc(tp.id, tp.name, `${qBlob} ${tp.summaryMd.slice(0, 300)}`);
        })
      );
      for (let ni = 0; ni < notes.length; ni++) {
        const nfs = notes[ni].formulas;
        for (let fi = 0; fi < nfs.length; fi++) {
          const m = topicIdx.bestMatch(AiKnowledgeEngine.prettifyMathText(nfs[fi]));
          if (m.bestId.length > 0 && m.score >= 0.05) {
            for (let ti = 0; ti < topics.length; ti++) {
              if (topics[ti].id === m.bestId) {
                topics[ti].formulas = AiKnowledgeEngine.dedupeMathFormulas(topics[ti].formulas.concat([nfs[fi]]), 8);
                break;
              }
            }
          }
        }
      }
    }
    return topics;
  }

  // ── 4. 免打字联动豆包/千问提示词、LaTeX JSON 修复与变式题验算守卫 ─────────

  static buildWorkbenchPrompt(
    title: string,
    questions: QuestionItem[],
    notes: NoteItem[],
    scenario: AiScenarioSpec
  ): string {
    const lines: string[] = [];
    lines.push(`${scenario.role}（模式：${scenario.badge}）。`);
    lines.push(`请将《${title}》的课堂资料与全部题目（Q1 ~ Q${questions.length}）按核心考点归类精讲，${scenario.instruction}`);
    lines.push('严禁漏题（可用 "Q1-Q5" 简写），严禁颠倒「最小/最大」与不等号方向！请输出 ```json 代码块：');
    lines.push('{"topics":[{"name":"考点标题","importance":"核心高频","summary_md":"- **核心原理**：...\\n- **解题抓手**：...\\n- **高频避坑**：...","formulas":["核心公式1"],"questions":["Q1-Q3"]}]}');
    lines.push('');
    if (notes.length > 0) {
      lines.push('【课堂资料摘要】');
      for (let i = 0; i < notes.length; i++) {
        const n = notes[i];
        lines.push(`--- 《${n.title}》 ---`);
        lines.push((n.ocrSummary || n.rawText).slice(0, 800));
      }
      lines.push('');
    }
    lines.push(`【题库（共 ${questions.length} 题）】`);
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      const stem = Integrity.htmlToPlainText(q.subjectHtml).replace(/\n/g, ' ').slice(0, 170);
      const ans = Integrity.htmlToPlainText(q.answer).replace(/\n/g, ' ').slice(0, 50);
      lines.push(`[Q${i + 1}] (${q.questionType}) ${stem} | 答：${ans}`);
    }
    return lines.join('\n');
  }

  static repairLlmJsonString(raw: string): string {
    let s = raw.replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
    const fence = s.match(/```(?:json)?\s*([\s\S]*?)```/i);
    if (fence && fence[1]) {
      s = fence[1].trim();
    }
    const idxObj = s.indexOf('{');
    const idxArr = s.indexOf('[');
    let start = -1;
    if (idxObj >= 0 && idxArr >= 0) {
      start = Math.min(idxObj, idxArr);
    } else {
      start = Math.max(idxObj, idxArr);
    }
    const end = Math.max(s.lastIndexOf('}'), s.lastIndexOf(']'));
    if (start >= 0 && end > start) {
      s = s.slice(start, end + 1);
    }

    let out = '';
    let inStr = false;
    let i = 0;
    while (i < s.length) {
      const c = s.charAt(i);
      if (!inStr) {
        if (c === '"') {
          inStr = true;
        }
        out += c;
        i++;
        continue;
      }
      if (c === '"') {
        inStr = false;
        out += c;
        i++;
      } else if (c === '\n') {
        out += '\\n';
        i++;
      } else if (c === '\r') {
        i++;
      } else if (c === '\t') {
        out += '\\t';
        i++;
      } else if (c === '\\' && i + 1 < s.length) {
        const nxt = s.charAt(i + 1);
        const after = i + 2 < s.length ? s.charAt(i + 2) : ' ';
        const isLatexCmd = 'bfnrt'.includes(nxt) && /[A-Za-z]/.test(after);
        if ((nxt === '"' || nxt === '\\' || nxt === '/') || ('bfnrt'.includes(nxt) && !isLatexCmd) || nxt === 'u') {
          out += c + nxt;
          i += 2;
        } else {
          out += '\\\\';
          i++;
        }
      } else {
        out += c;
        i++;
      }
    }
    return out;
  }

  static parseExternalAiReply(rawReply: string, questions: QuestionItem[], notes: NoteItem[]): KnowledgeTopic[] {
    if (!rawReply || rawReply.trim().length === 0) {
      throw new Error('未检测到有效 AI 回复内容');
    }
    const qByNum = new Map<number, string>();
    for (let i = 0; i < questions.length; i++) {
      qByNum.set(i + 1, questions[i].id);
    }
    const assigned = new Set<string>();
    const topics: KnowledgeTopic[] = [];

    const resolveRefs = (refs: string[]): string[] => {
      const ids: string[] = [];
      for (let i = 0; i < refs.length; i++) {
        const r = refs[i];
        const rm = r.match(/Q?\s*(\d+)\s*[-~至到]\s*Q?\s*(\d+)/i);
        if (rm) {
          const a = Number(rm[1]);
          const b = Number(rm[2]);
          for (let n = Math.min(a, b); n <= Math.max(a, b); n++) {
            const qid = qByNum.get(n);
            if (qid && !ids.includes(qid)) {
              ids.push(qid);
            }
          }
          continue;
        }
        const singles = r.match(/(?:Q|第)\s*\d+/gi) || [];
        for (let k = 0; k < singles.length; k++) {
          const num = Number(singles[k].replace(/\D+/g, ''));
          const qid = qByNum.get(num);
          if (qid && !ids.includes(qid)) {
            ids.push(qid);
          }
        }
      }
      return ids;
    };

    const repaired = AiKnowledgeEngine.repairLlmJsonString(rawReply);
    try {
      const root = JSON.parse(repaired) as Record<string, Object>;
      const arr: Record<string, Object>[] = Array.isArray(root)
        ? (root as Record<string, Object>[])
        : ((root['topics'] as Record<string, Object>[]) || []);
      for (let i = 0; i < arr.length; i++) {
        const o = arr[i];
        const name = String(o['name'] || `核心考点 ${i + 1}`).trim();
        const imp = String(o['importance'] || '核心高频').split('|')[0].trim();
        const sum = AiKnowledgeEngine.prettifyMathText(String(o['summary_md'] || o['summary'] || '').trim());
        const rawFs = (o['formulas'] as Object[]) || [];
        const fs = rawFs.map((x: Object): string => String(x));
        const rawQs = (o['questions'] as Object[]) || [];
        const qids = resolveRefs(rawQs.map((x: Object): string => String(x))).filter((id: string): boolean => {
          if (assigned.has(id)) {
            return false;
          }
          assigned.add(id);
          return true;
        });
        topics.push(
          new KnowledgeTopic(
            `tp_ext_${i + 1}`,
            name,
            imp,
            sum,
            AiKnowledgeEngine.dedupeMathFormulas(fs, 8),
            notes.map((n: NoteItem): string => n.id).slice(0, 2),
            qids
          )
        );
      }
    } catch (_e) {
      // fallback below
    }
    if (topics.length === 0) {
      throw new Error('未能解析出考点结构，请确认复制了完整 JSON 回复');
    }

    // 100% 零漏题语义路由兜底
    const missing = questions.filter((q: QuestionItem): boolean => !assigned.has(q.id));
    if (missing.length > 0) {
      const topicIdx = new TfidfIndex(
        topics.map((t: KnowledgeTopic): CandidateDoc => new CandidateDoc(t.id, t.name, `${t.summaryMd} ${t.formulas.join(' ')}`))
      );
      for (let i = 0; i < missing.length; i++) {
        const mq = missing[i];
        const m = topicIdx.bestMatch(
          `${Integrity.htmlToPlainText(mq.subjectHtml)} ${Integrity.htmlToPlainText(mq.answer)}`
        );
        let idx = 0;
        for (let ti = 0; ti < topics.length; ti++) {
          if (topics[ti].id === m.bestId) {
            idx = ti;
            break;
          }
        }
        topics[idx].questionIds.push(mq.id);
      }
    }
    return topics;
  }

  static isSaneVariant(stem: string, options: string[], correctLetter: string, analysis: string): boolean {
    if (stem.length < 8 || options.length < 2) {
      return false;
    }
    const idx = (correctLetter.trim().toUpperCase().charCodeAt(0) || 65) - 65;
    if (idx < 0 || idx >= options.length) {
      return false;
    }
    const blob = `${stem} ${analysis} ${options[idx]}`;
    const mulRe = /(\d+(?:\.\d+)?)\s*[×*]\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)/g;
    let m: RegExpExecArray | null = mulRe.exec(blob);
    while (m !== null) {
      const a = Number(m[1]);
      const b = Number(m[2]);
      const c = Number(m[3]);
      if (Math.abs(a * b - c) > 0.05 * Math.max(1.0, Math.abs(a * b))) {
        return false;
      }
      m = mulRe.exec(blob);
    }
    const dbM = stem.match(/(\d+(?:\.\d+)?)\s*dB/i);
    const snM = analysis.match(/S\/N\s*=\s*(\d+(?:\.\d+)?)/i);
    if (dbM && snM) {
      const db = Number(dbM[1]);
      const sn = Number(snM[1]);
      if (db >= 10 && db <= 60) {
        const expected = Math.pow(10, db / 10.0);
        if (Math.abs(expected - sn) > expected * 0.15) {
          return false;
        }
      }
    }
    return true;
  }

  static buildOfflineTutorExplanation(q: QuestionItem, topic: KnowledgeTopic | null, followUp: string = ''): string {
    const ans = AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.answer));
    const ana = AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.analysisHtml));
    const lines: string[] = [];
    lines.push(`• 破题定位：本题归属考点「${topic ? topic.name : q.chapterName}」，题型为 ${q.questionType}，标准答案为 ${ans}。`);
    if (ana.length > 0) {
      lines.push(`• 核心解析：${ana}`);
    } else if (topic && topic.formulas.length > 0) {
      lines.push(`• 公式抓手：对照核心公式 ${topic.formulas.slice(0, 2).join(' ； ')} 代入题干条件直接验算。`);
    } else {
      lines.push(`• 解题要点：紧扣题干关键限定词，结合标准答案 ${ans} 排除干扰项。`);
    }
    if (followUp.trim().length > 0) {
      lines.push(`• 追问建议：连接局域网知卷内置 AI 或云端 API 后，可针对「${followUp.trim()}」进行多轮推导对话。`);
    }
    return lines.join('\n');
  }

  static generateOfflinePracticeVariants(topic: KnowledgeTopic, seeds: QuestionItem[]): QuestionItem[] {
    const out: QuestionItem[] = [];
    for (let i = 0; i < seeds.length && out.length < 2; i++) {
      const s = seeds[i];
      if (s.options.length < 2) {
        continue;
      }
      const reversed = s.options.slice().reverse();
      const newAns = reversed
        .map((o: QuestionOption, idx: number): string => (o.isTrue ? String.fromCharCode(65 + idx) : ''))
        .filter((x: string): boolean => x.length > 0)
        .join('');
      out.push(
        new QuestionItem(
          `var_${Date.now()}_${i}`,
          `${s.questionType}（巩固变式）`,
          `<p>【变式巩固】${Integrity.escapeHtml(Integrity.htmlToPlainText(s.subjectHtml))}</p>`,
          newAns || s.answer,
          true,
          reversed,
          s.subjectName,
          topic.name,
          s.analysisHtml || `<p>围绕「${Integrity.escapeHtml(topic.name)}」核心结论辨析选项。</p>`,
          true
        )
      );
    }
    return out;
  }

  // ── 5. 融合讲义与离线交互刷题网页导出 (HTML / DOCX / Markdown / JSON) ────

  static renderMarkdownLiteHtml(md: string): string {
    if (!md || md.trim().length === 0) {
      return '';
    }
    const lines = md.split('\n');
    const out: string[] = [];
    for (let i = 0; i < lines.length; i++) {
      const s = lines[i].trim();
      if (s.length === 0) {
        continue;
      }
      let esc = Integrity.escapeHtml(AiKnowledgeEngine.prettifyMathText(s));
      esc = esc.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
      esc = esc.replace(/`([^`]+)`/g, '<code>$1</code>');
      out.push(`<p style="margin:4px 0;">${esc}</p>`);
    }
    return out.join('');
  }

  static exportInteractiveQuizHtml(title: string, topics: KnowledgeTopic[], questions: QuestionItem[]): Uint8Array {
    const qMap = new Map<string, QuestionItem>();
    for (let i = 0; i < questions.length; i++) {
      qMap.set(questions[i].id, questions[i]);
    }
    const topicObjs: string[] = [];
    for (let ti = 0; ti < topics.length; ti++) {
      const tp = topics[ti];
      const qObjs: string[] = [];
      for (let qi = 0; qi < tp.questionIds.length; qi++) {
        const q = qMap.get(tp.questionIds[qi]);
        if (!q) {
          continue;
        }
        const optObjs = q.options.map((o: QuestionOption, idx: number): string =>
          `{"label":"${String.fromCharCode(65 + idx)}","text":${JSON.stringify(AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(o.html)))},"is_true":${String(o.isTrue)}}`
        );
        const isMulti = q.questionType.includes('多选') || q.options.filter((o: QuestionOption): boolean => o.isTrue).length > 1;
        qObjs.push(
          `{"id":${JSON.stringify(q.id)},"type":${JSON.stringify(q.questionType)},"is_multi":${String(isMulti)},"stem":${JSON.stringify(AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.subjectHtml)))},"options":[${optObjs.join(',')}],"answer":${JSON.stringify(AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.answer)))},"analysis":${JSON.stringify(AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.analysisHtml)))}}`
        );
      }
      topicObjs.push(
        `{"name":${JSON.stringify(tp.name)},"importance":${JSON.stringify(tp.importance)},"summary_html":${JSON.stringify(AiKnowledgeEngine.renderMarkdownLiteHtml(tp.summaryMd))},"formulas":${JSON.stringify(tp.formulas)},"questions":[${qObjs.join(',')}]}`
      );
    }
    const dataJson = `{"title":${JSON.stringify(title)},"topics":[${topicObjs.join(',')}]}`.replace(/<\//g, '<\\/');
    const html = `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${Integrity.escapeHtml(title)} · 知卷交互刷题</title>
<style>body{margin:0;font-family:"HarmonyOS Sans SC","PingFang SC",sans-serif;background:#f5f4f0;color:#161615;}header{position:sticky;top:0;background:#fff;border-bottom:1px solid #e3dfd7;padding:10px 16px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;}main{max-width:860px;margin:14px auto;padding:0 12px 40px;}.card{background:#fff;border:1px solid #e3dfd7;border-radius:10px;padding:16px;margin-bottom:14px;}.opt{display:block;width:100%;text-align:left;margin:6px 0;padding:9px 12px;border:1px solid #e3dfd7;border-radius:7px;background:#fff;cursor:pointer;}.opt.right{background:#ebf7f1;border-color:#1b6b4f;font-weight:600;}.opt.wrong{background:#fdf0ee;border-color:#c83e2b;}.btn{border:1px solid #d4cfc5;background:#faf9f6;padding:6px 12px;border-radius:6px;cursor:pointer;}.btn.active{background:#161615;color:#fff;}</style></head><body>
<header><strong>${Integrity.escapeHtml(title)} · 鸿蒙交互刷题讲义</strong><div><span id="stat" style="font-size:12px;margin-right:8px;"></span><button class="btn active" id="bS">📖 背题精讲</button> <button class="btn" id="bQ">✍️ 自测刷题</button></div></header>
<main id="main"></main><script>const DATA=${dataJson};let M='study';const P={},D={},MK={};function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}function escAttr(s){return esc(s).replace(/'/g,'&#39;');}function setM(m){M=m;document.getElementById('bS').classList.toggle('active',m==='study');document.getElementById('bQ').classList.toggle('active',m==='quiz');render();}document.getElementById('bS').addEventListener('click',()=>setM('study'));document.getElementById('bQ').addEventListener('click',()=>setM('quiz'));document.getElementById('main').addEventListener('click',e=>{const btn=e.target.closest('[data-act]');if(!btn)return;const act=btn.getAttribute('data-act'),id=btn.getAttribute('data-qid')||'';if(act==='pick'){pick(id,Number(btn.getAttribute('data-oi')),btn.getAttribute('data-mu')==='1');}else if(act==='sub'){subM(id);}else if(act==='ok'){MK[id]=true;render();}else if(act==='bad'){MK[id]=false;render();}});function pick(id,i,mu){if(M!=='quiz')return;if(!mu){P[id]=[i];render();return;}if(P[id])return;const s=new Set(D[id]||[]);s.has(i)?s.delete(i):s.add(i);D[id]=Array.from(s);render();}function subM(id){if((D[id]||[]).length){P[id]=D[id].slice().sort();render();}}function render(){let tot=0,ok=0,dn=0;document.getElementById('main').innerHTML=DATA.topics.map((t,ti)=>'<section class="card"><h2>'+(ti+1)+'. '+esc(t.name)+' ['+esc(t.importance)+']</h2><div>'+(t.summary_html||'')+(t.formulas.length?'<p><b>核心公式：</b>'+t.formulas.map(esc).join(' ； ')+'</p>':'')+'</div>'+t.questions.map((q,qi)=>{tot++;const p=P[q.id];let sh=M==='study';if(q.options.length&&p){dn++;sh=true;const tr=q.options.map((o,k)=>o.is_true?k:-1).filter(k=>k>=0);if(p.length===tr.length&&p.every((v,k)=>v===tr[k]))ok++;}else if(!q.options.length&&MK[q.id]!==undefined){dn++;sh=true;if(MK[q.id])ok++;}return '<div style="border-top:1px solid #eee;padding:10px 0;"><div><b>#'+(qi+1)+' ['+esc(q.type)+']</b> '+esc(q.stem)+'</div>'+q.options.map((o,oi)=>{let c='opt',tag='';if(sh&&o.is_true){c+=' right';tag=' ✓';}else if(p&&p.includes(oi)&&!o.is_true){c+=' wrong';tag=' ✗';}return '<button class="'+c+'" data-act="pick" data-qid="'+escAttr(q.id)+'" data-oi="'+oi+'" data-mu="'+(q.is_multi?'1':'0')+'">'+esc(o.label)+'. '+esc(o.text)+tag+'</button>';}).join('')+(M==='quiz'&&q.options.length&&q.is_multi&&!p?'<button class="btn" data-act="sub" data-qid="'+escAttr(q.id)+'">确认多选答案</button>':'')+(M==='quiz'&&!q.options.length&&MK[q.id]===undefined?'<button class="btn" data-act="ok" data-qid="'+escAttr(q.id)+'">✅ 我答对了</button> <button class="btn" data-act="bad" data-qid="'+escAttr(q.id)+'">❌ 记入待复习</button>':'')+(sh?'<div style="margin-top:6px;"><b>答案：</b>'+esc(q.answer)+(q.analysis?'<br><b>解析：</b>'+esc(q.analysis):'')+'</div>':'')+'</div>';}).join('')+'</section>').join('');document.getElementById('stat').textContent=M==='quiz'?'已判分 '+dn+'/'+tot+' · 正确 '+ok:'共 '+DATA.topics.length+' 考点 / '+tot+' 题';}render();</script></body></html>`;
    return Integrity.utf8ToBytes(html);
  }

  static exportFusedDocx(title: string, topics: KnowledgeTopic[], questions: QuestionItem[]): Uint8Array {
    const qMap = new Map<string, QuestionItem>();
    for (let i = 0; i < questions.length; i++) {
      qMap.set(questions[i].id, questions[i]);
    }
    const wPara = (txt: string, bold: boolean = false, sz: number = 21, col: string = '181817'): string => {
      const clean = FormatConverter.escapeXml(AiKnowledgeEngine.prettifyMathText(txt).replace(/\*\*/g, ''));
      return `<w:p><w:r><w:rPr>${bold ? '<w:b/>' : ''}<w:sz w:val="${sz}"/><w:color w:val="${col}"/></w:rPr><w:t xml:space="preserve">${clean}</w:t></w:r></w:p>`;
    };
    const paras: string[] = [wPara(`${title} · 考点笔记融合讲义`, true, 32)];
    for (let ti = 0; ti < topics.length; ti++) {
      const tp = topics[ti];
      paras.push(wPara(`${ti + 1}. ${tp.name} [${tp.importance}]`, true, 26, '1E6B4E'));
      const sLines = tp.summaryMd.split('\n');
      for (let li = 0; li < sLines.length; li++) {
        if (sLines[li].trim().length > 0) {
          paras.push(wPara(sLines[li].trim()));
        }
      }
      if (tp.formulas.length > 0) {
        paras.push(wPara(`核心公式：${tp.formulas.join(' ； ')}`, true, 21, '1E6B4E'));
      }
      for (let qi = 0; qi < tp.questionIds.length; qi++) {
        const q = qMap.get(tp.questionIds[qi]);
        if (!q) {
          continue;
        }
        paras.push(wPara(`例题 ${qi + 1}（${q.questionType}）${Integrity.htmlToPlainText(q.subjectHtml)}`, true));
        for (let oi = 0; oi < q.options.length; oi++) {
          paras.push(wPara(`  ${String.fromCharCode(65 + oi)}. ${Integrity.htmlToPlainText(q.options[oi].html)}`));
        }
        paras.push(wPara(`  答案：${Integrity.htmlToPlainText(q.answer)}`, true, 21, 'C83E2B'));
      }
    }
    const docXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${paras.join('')}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:body></w:document>`;
    const ctXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>`;
    const relXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>`;
    return FormatConverter.buildStoredZip([
      new ZipFileEntry('[Content_Types].xml', Integrity.utf8ToBytes(ctXml)),
      new ZipFileEntry('_rels/.rels', Integrity.utf8ToBytes(relXml)),
      new ZipFileEntry('word/document.xml', Integrity.utf8ToBytes(docXml))
    ]);
  }

  private static buildXlsxSheetXml(rows: string[][]): string {
    const rowXmls: string[] = [];
    for (let r = 0; r < rows.length; r++) {
      const rNum = r + 1;
      const cells: string[] = [];
      for (let c = 0; c < rows[r].length; c++) {
        const val = rows[r][c];
        if (val.length > 0) {
          cells.push(`<c r="${FormatConverter.colLetters(c)}${rNum}" t="inlineStr"><is><t>${FormatConverter.escapeXml(val)}</t></is></c>`);
        }
      }
      rowXmls.push(`<row r="${rNum}">${cells.join('')}</row>`);
    }
    return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>${rowXmls.join('')}</sheetData></worksheet>`;
  }

  static exportFusedXlsx(title: string, topics: KnowledgeTopic[], questions: QuestionItem[], variantKey: string = 'withAnswersRed'): Uint8Array {
    const qMap = new Map<string, QuestionItem>();
    for (let i = 0; i < questions.length; i++) {
      qMap.set(questions[i].id, questions[i]);
    }
    const hideAns = variantKey === 'withoutAnswers';
    let maxOpts = 4;
    for (let i = 0; i < questions.length; i++) {
      if (questions[i].options.length > maxOpts) {
        maxOpts = Math.min(26, questions[i].options.length);
      }
    }
    const optHeaders: string[] = [];
    for (let oi = 0; oi < maxOpts; oi++) {
      optHeaders.push(`选项${String.fromCharCode(65 + oi)}`);
    }
    const sheet1Rows: string[][] = [['序号', '核心考点', '重要度', '考点笔记精要', '核心公式与结论', '关联题数']];
    const sheet2Rows: string[][] = [['所属考点', '题型', '题干'].concat(optHeaders, ['答案', '解析'])];

    for (let ti = 0; ti < topics.length; ti++) {
      const tp = topics[ti];
      sheet1Rows.push([
        String(ti + 1),
        tp.name,
        tp.importance,
        AiKnowledgeEngine.prettifyMathText(tp.summaryMd).replace(/\*\*/g, '').slice(0, 1200),
        tp.formulas.join(' ； '),
        String(tp.questionIds.length)
      ]);
      for (let qi = 0; qi < tp.questionIds.length; qi++) {
        const q = qMap.get(tp.questionIds[qi]);
        if (!q) {
          continue;
        }
        const row: string[] = [
          tp.name,
          q.questionType,
          AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.subjectHtml))
        ];
        for (let oi = 0; oi < maxOpts; oi++) {
          row.push(oi < q.options.length ? AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.options[oi].html)) : '');
        }
        row.push(hideAns ? '' : AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.answer)));
        row.push(hideAns ? '' : AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.analysisHtml)));
        sheet2Rows.push(row);
      }
    }

    const ctXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>`;
    const rootRels = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`;
    const wbXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="考点精要总览" sheetId="1" r:id="rId1"/><sheet name="分考点配套题库" sheetId="2" r:id="rId2"/></sheets></workbook>`;
    const wbRels = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/></Relationships>`;

    return FormatConverter.buildStoredZip([
      new ZipFileEntry('[Content_Types].xml', Integrity.utf8ToBytes(ctXml)),
      new ZipFileEntry('_rels/.rels', Integrity.utf8ToBytes(rootRels)),
      new ZipFileEntry('xl/workbook.xml', Integrity.utf8ToBytes(wbXml)),
      new ZipFileEntry('xl/_rels/workbook.xml.rels', Integrity.utf8ToBytes(wbRels)),
      new ZipFileEntry('xl/worksheets/sheet1.xml', Integrity.utf8ToBytes(AiKnowledgeEngine.buildXlsxSheetXml(sheet1Rows))),
      new ZipFileEntry('xl/worksheets/sheet2.xml', Integrity.utf8ToBytes(AiKnowledgeEngine.buildXlsxSheetXml(sheet2Rows)))
    ]);
  }

  static exportFusedMarkdown(title: string, topics: KnowledgeTopic[], questions: QuestionItem[], variantKey: string = 'withAnswersRed'): Uint8Array {
    const qMap = new Map<string, QuestionItem>();
    for (let i = 0; i < questions.length; i++) {
      qMap.set(questions[i].id, questions[i]);
    }
    const hideAns = variantKey === 'withoutAnswers';
    const lines: string[] = [`# ${title} · 考点笔记融合讲义`, ''];
    for (let ti = 0; ti < topics.length; ti++) {
      const tp = topics[ti];
      lines.push(`## ${ti + 1}. ${tp.name} [${tp.importance}]`);
      lines.push('');
      lines.push('### 课堂笔记与考点精要');
      lines.push(AiKnowledgeEngine.prettifyMathText(tp.summaryMd));
      if (tp.formulas.length > 0) {
        lines.push('');
        lines.push('### 核心公式与结论');
        for (let fi = 0; fi < tp.formulas.length; fi++) {
          lines.push(`- \`${AiKnowledgeEngine.prettifyMathText(tp.formulas[fi])}\``);
        }
      }
      lines.push('');
      for (let qi = 0; qi < tp.questionIds.length; qi++) {
        const q = qMap.get(tp.questionIds[qi]);
        if (!q) {
          continue;
        }
        lines.push(`### 例题 ${qi + 1}（${q.questionType}）`);
        lines.push(AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.subjectHtml)));
        for (let oi = 0; oi < q.options.length; oi++) {
          const mark = !hideAns && q.options[oi].isTrue ? ' ✅' : '';
          lines.push(`- ${String.fromCharCode(65 + oi)}. ${AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.options[oi].html))}${mark}`);
        }
        if (!hideAns) {
          lines.push(`**答案**：${AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.answer))}`);
          if (q.analysisHtml.trim().length > 0) {
            lines.push(`**解析**：${AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.analysisHtml))}`);
          }
        }
        lines.push('');
      }
    }
    return Integrity.utf8ToBytes(lines.join('\n'));
  }

  static exportKnowledgeGraphJson(title: string, topics: KnowledgeTopic[], questions: QuestionItem[], notes: NoteItem[]): Uint8Array {
    const tStrs: string[] = [];
    for (let i = 0; i < topics.length; i++) {
      const tp = topics[i];
      tStrs.push(
        `{"id":${JSON.stringify(tp.id)},"name":${JSON.stringify(tp.name)},"importance":${JSON.stringify(tp.importance)},"summary_md":${JSON.stringify(tp.summaryMd)},"formulas":${JSON.stringify(tp.formulas)},"note_ids":${JSON.stringify(tp.noteIds)},"question_ids":${JSON.stringify(tp.questionIds)}}`
      );
    }
    const nStrs: string[] = [];
    for (let i = 0; i < notes.length; i++) {
      const n = notes[i];
      nStrs.push(
        `{"id":${JSON.stringify(n.id)},"title":${JSON.stringify(n.title)},"source_type":${JSON.stringify(n.sourceType)},"raw_text":${JSON.stringify(n.rawText)},"image_data_uri":${JSON.stringify(n.imageDataUri)},"ocr_summary":${JSON.stringify(n.ocrSummary)},"formulas":${JSON.stringify(n.formulas)},"key_points":${JSON.stringify(n.keyPoints)},"suggested_topic":${JSON.stringify(n.suggestedTopic)}}`
      );
    }
    const qStrs: string[] = [];
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      const oStrs = q.options.map((o: QuestionOption): string => `{"is_true":${String(o.isTrue)},"html":${JSON.stringify(o.html)}}`).join(',');
      qStrs.push(
        `{"id":${JSON.stringify(q.id)},"question_type":${JSON.stringify(q.questionType)},"subject_html":${JSON.stringify(q.subjectHtml)},"answer":${JSON.stringify(q.answer)},"subject_name":${JSON.stringify(q.subjectName)},"chapter_name":${JSON.stringify(q.chapterName)},"analysis_html":${JSON.stringify(q.analysisHtml)},"is_choice":${String(q.isChoice)},"options":[${oStrs}]}`
      );
    }
    const root = `{"schema":"cctr_ai_knowledge_v1","title":${JSON.stringify(title)},"topics":[${tStrs.join(',')}],"notes":[${nStrs.join(',')}],"questions":[${qStrs.join(',')}]}`;
    return Integrity.utf8ToBytes(root);
  }

  static parseKnowledgeGraphJson(jsonText: string): RestoredGraph | null {
    try {
      const root = JSON.parse(jsonText) as Record<string, Object>;
      if (root['schema'] !== 'cctr_ai_knowledge_v1') {
        return null;
      }
      const gTitle = String(root['title'] ?? 'AI 知识图谱').trim() || 'AI 知识图谱';
      const rawQs = (root['questions'] as Object[]) || [];
      const restoredQs = rawQs.length > 0
        ? FormatConverter.importFromText(`${gTitle}.json`, jsonText).questions
        : [];
      const rawNotes = (root['notes'] as Record<string, Object>[]) || [];
      const notes: NoteItem[] = [];
      for (let i = 0; i < rawNotes.length; i++) {
        const o = rawNotes[i];
        const fs = ((o['formulas'] as Object[]) || []).map((x: Object): string => String(x));
        const kps = ((o['key_points'] as Object[]) || []).map((x: Object): string => String(x));
        notes.push(
          new NoteItem(
            String(o['id'] ?? `note_${i}`),
            String(o['title'] ?? '课堂笔记'),
            String(o['source_type'] ?? 'md'),
            String(o['raw_text'] ?? ''),
            String(o['image_data_uri'] ?? ''),
            String(o['ocr_summary'] ?? ''),
            fs,
            kps,
            String(o['suggested_topic'] ?? '')
          )
        );
      }
      const rawTopics = (root['topics'] as Record<string, Object>[]) || [];
      const topics: KnowledgeTopic[] = [];
      for (let i = 0; i < rawTopics.length; i++) {
        const o = rawTopics[i];
        const fs = ((o['formulas'] as Object[]) || []).map((x: Object): string => String(x));
        const nids = ((o['note_ids'] as Object[]) || []).map((x: Object): string => String(x));
        const qids = ((o['question_ids'] as Object[]) || []).map((x: Object): string => String(x));
        topics.push(
          new KnowledgeTopic(
            String(o['id'] ?? `tp_${i}`),
            String(o['name'] ?? `考点 ${i + 1}`),
            String(o['importance'] ?? '核心高频'),
            String(o['summary_md'] ?? ''),
            fs,
            nids,
            qids
          )
        );
      }
      return new RestoredGraph(gTitle, restoredQs, notes, topics);
    } catch (_e) {
      return null;
    }
  }
}
