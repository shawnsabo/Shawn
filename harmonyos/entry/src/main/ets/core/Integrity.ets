/**
 * 知卷 · AI 备考工坊 — HarmonyOS NEXT 富文本清洗、A4 10.5pt 排版与完整性核验引擎
 * 严格遵循 ArkTS 静态类型规范（零 any、零 var、纯标准 TypedArray 实现）。
 */
import { QuestionItem } from './Models';

const B64_CHARS: string = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';

const ALLOWED_IMG_RE: RegExp = /^(?:https?:)?\/\/(?:[a-z0-9-]+\.)*(?:cctrcloud\.net|cctrcloud\.com|aliyuncs\.com|alicdn\.com|tbcdn\.cn|chaoxing\.com|xuexitong\.com|ddfv2\.com|yuketang\.cn|xuetangx\.com|rainclassroom\.com|myqcloud\.com|qcloud\.com|icourse163\.org|126\.net|zhihuishu\.com|icve\.com\.cn|ulearning\.cn|ketangpai\.com|pintia\.cn|educoder\.net|bcebos\.com|myhuaweicloud\.com|huaweicloud\.com|ksyun\.com|volces\.com|qiniucdn\.com|clouddn\.com|ufileos\.com|edu\.cn)(?::(?:80|443))?(?:\/|[?#]|$)/i;

const DATA_IMG_RE: RegExp = /^data:image\/(?:png|jpe?g|gif|webp|bmp|svg\+xml)(?:;[^,]*)?,/i;

export class Integrity {
  static utf8ToBytes(str: string): Uint8Array {
    const out: number[] = [];
    for (let i = 0; i < str.length; i++) {
      let c = str.charCodeAt(i);
      if (c < 0x80) {
        out.push(c);
      } else if (c < 0x800) {
        out.push(0xc0 | (c >> 6), 0x80 | (c & 0x3f));
      } else if (c >= 0xd800 && c <= 0xdbff && i + 1 < str.length) {
        const c2 = str.charCodeAt(++i);
        const cp = 0x10000 + (((c & 0x3ff) << 10) | (c2 & 0x3ff));
        out.push(
          0xf0 | (cp >> 18),
          0x80 | ((cp >> 12) & 0x3f),
          0x80 | ((cp >> 6) & 0x3f),
          0x80 | (cp & 0x3f)
        );
      } else {
        out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f));
      }
    }
    return new Uint8Array(out);
  }

  static bytesToUtf8(bytes: Uint8Array): string {
    let out = '';
    let i = 0;
    while (i < bytes.length) {
      const b0 = bytes[i++];
      if (b0 < 0x80) {
        out += String.fromCharCode(b0);
      } else if ((b0 & 0xe0) === 0xc0 && i < bytes.length) {
        const b1 = bytes[i++] & 0x3f;
        out += String.fromCharCode(((b0 & 0x1f) << 6) | b1);
      } else if ((b0 & 0xf0) === 0xe0 && i + 1 < bytes.length) {
        const b1 = bytes[i++] & 0x3f;
        const b2 = bytes[i++] & 0x3f;
        out += String.fromCharCode(((b0 & 0x0f) << 12) | (b1 << 6) | b2);
      } else if ((b0 & 0xf8) === 0xf0 && i + 2 < bytes.length) {
        const b1 = bytes[i++] & 0x3f;
        const b2 = bytes[i++] & 0x3f;
        const b3 = bytes[i++] & 0x3f;
        const cp = (((b0 & 0x07) << 18) | (b1 << 12) | (b2 << 6) | b3) - 0x10000;
        out += String.fromCharCode(0xd800 + (cp >> 10), 0xdc00 + (cp & 0x3ff));
      }
    }
    return out;
  }

  static base64Encode(bytes: Uint8Array): string {
    let res = '';
    for (let i = 0; i < bytes.length; i += 3) {
      const b0 = bytes[i];
      const b1 = i + 1 < bytes.length ? bytes[i + 1] : 0;
      const b2 = i + 2 < bytes.length ? bytes[i + 2] : 0;
      res += B64_CHARS[b0 >> 2];
      res += B64_CHARS[((b0 & 3) << 4) | (b1 >> 4)];
      res += i + 1 < bytes.length ? B64_CHARS[((b1 & 15) << 2) | (b2 >> 6)] : '=';
      res += i + 2 < bytes.length ? B64_CHARS[b2 & 63] : '=';
    }
    return res;
  }

  static base64Decode(b64: string): Uint8Array {
    const clean = b64.replace(/[^A-Za-z0-9+/=]/g, '');
    const out: number[] = [];
    for (let i = 0; i < clean.length; i += 4) {
      const c0 = B64_CHARS.indexOf(clean.charAt(i));
      const c1 = B64_CHARS.indexOf(clean.charAt(i + 1));
      const c2 = clean.charAt(i + 2) === '=' ? -1 : B64_CHARS.indexOf(clean.charAt(i + 2));
      const c3 = clean.charAt(i + 3) === '=' ? -1 : B64_CHARS.indexOf(clean.charAt(i + 3));
      if (c0 < 0 || c1 < 0) {
        break;
      }
      out.push((c0 << 2) | (c1 >> 4));
      if (c2 >= 0) {
        out.push(((c1 & 15) << 4) | (c2 >> 2));
        if (c3 >= 0) {
          out.push(((c2 & 3) << 6) | c3);
        }
      }
    }
    return new Uint8Array(out);
  }

  static escapeHtml(s: string): string {
    return s
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  static htmlToPlainText(raw: string): string {
    if (!raw) {
      return '';
    }
    if (!raw.includes('<') && !raw.includes('&')) {
      const normalized = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
      if (!normalized.includes('\n')) {
        return normalized.trim();
      }
      return normalized.split('\n').map((ln: string): string => ln.trim()).join('\n').replace(/\n{3,}/g, '\n\n').trim();
    }
    const hasImg = /<img\b[^>]*>/i.test(raw);
    const stripped = raw
      .replace(/\r\n/g, '\n')
      .replace(/<(?:\/?(?:p|div|li|tr|h[1-6]|blockquote)|br\s*\/?)>/gi, '\n')
      .replace(/<img\b[^>]*>/gi, ' [图片] ')
      .replace(/<[^>]+>/g, '')
      .replace(/&nbsp;/gi, ' ')
      .replace(/&lt;/gi, '<')
      .replace(/&gt;/gi, '>')
      .replace(/&quot;/gi, '"')
      .replace(/&#39;/gi, "'")
      .replace(/&amp;/gi, '&');
    const lines = stripped.split('\n').map((ln: string): string => ln.trim());
    const joined = lines.join('\n').replace(/\n{3,}/g, '\n\n').trim();
    return joined.length === 0 && hasImg ? '[图片]' : joined;
  }

  static isChoiceQuestion(qtype: string): boolean {
    return /选择|单选|多选|不定项/.test(qtype);
  }

  static sniffImageMime(bytes: Uint8Array): string | null {
    if (bytes.length < 8) {
      return null;
    }
    if (bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47) {
      return 'image/png';
    }
    if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
      return 'image/jpeg';
    }
    if (bytes[0] === 0x47 && bytes[1] === 0x49 && bytes[2] === 0x46 && bytes[3] === 0x38) {
      return 'image/gif';
    }
    if (
      bytes.length >= 12 &&
      bytes[0] === 0x52 && bytes[1] === 0x49 && bytes[2] === 0x46 && bytes[3] === 0x46 &&
      bytes[8] === 0x57 && bytes[9] === 0x45 && bytes[10] === 0x42 && bytes[11] === 0x50
    ) {
      return 'image/webp';
    }
    return null;
  }

  static hasVisibleRichContent(rawHtml: string): boolean {
    const t = rawHtml.trim();
    if (t.length === 0) {
      return false;
    }
    if (Integrity.htmlToPlainText(t).length > 0) {
      return true;
    }
    return /<(?:img|svg|math|path|rect|circle|ellipse|line|polygon|polyline)\b/i.test(t);
  }

  static sanitizeRichHtml(raw: string): string {
    const trimmed = raw.trim();
    if (trimmed.length === 0) {
      return '';
    }
    if (/<(?:script|iframe|frame|frameset|object|embed|applet|base|foreignobject)\b/i.test(trimmed)) {
      throw new Error('检测到不安全的脚本或内嵌标签');
    }
    const allowedTags = new Set<string>([
      'p', 'div', 'span', 'a', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
      'strong', 'b', 'em', 'i', 'u', 's', 'sup', 'sub', 'code', 'kbd', 'samp',
      'v' + 'ar', 'mark', 'del', 'ins', 'small', 'q', 'cite', 'dfn', 'abbr',
      'ol', 'ul', 'li', 'dl', 'dt', 'dd', 'table', 'thead', 'tbody', 'tfoot',
      'tr', 'td', 'th', 'caption', 'colgroup', 'col', 'img', 'blockquote', 'pre', 'section',
      'math', 'mrow', 'mi', 'mo', 'mn', 'msup', 'msub', 'msubsup', 'mfrac',
      'msqrt', 'mroot', 'mtable', 'mtr', 'mtd', 'mtext', 'mspace', 'mstyle',
      'mover', 'munder', 'munderover', 'semantics', 'annotation', 'mfenced',
      'svg', 'g', 'path', 'rect', 'circle', 'ellipse', 'line', 'polyline',
      'polygon', 'text', 'tspan', 'defs', 'lineargradient', 'radialgradient', 'stop', 'desc'
    ]);
    let cleaned = trimmed
      .replace(/<!--[\s\S]*?-->/g, '')
      .replace(/<\?xml\b[^>]*\?>/gi, '')
      .replace(/<xml\b[^>]*>[\s\S]*?<\/xml>/gi, '')
      .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, '')
      .replace(/<link\b[^>]*>/gi, '')
      .replace(/<meta\b[^>]*>/gi, '')
      .replace(/<tabody\b/gi, '<tbody')
      .replace(/<\/tabody>/gi, '</tbody>');

    cleaned = cleaned.replace(/<(\/?)([a-zA-Z][a-zA-Z0-9_.:-]*)([^>]*)>/g,
      (full: string, slash: string, rawTag: string, rawAttrs: string): string => {
        const tag = rawTag.toLowerCase();
        if (!allowedTags.has(tag)) {
          return Integrity.escapeHtml(full);
        }
        if (slash.length > 0) {
          return `</${tag}>`;
        }
        let attrs = rawAttrs
          .replace(/\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, '')
          .replace(/font-(?:size|family)\s*:[^;"']+;?/gi, '')
          .replace(/\b(?:javascript|vbscript|data\s*:\s*text\/html):/gi, '');
        if (tag === 'img') {
          const m = /\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/i.exec(attrs);
          let src = (m ? (m[1] || m[2] || m[3] || '') : '').trim();
          if (src.length === 0) {
            return '';
          }
          if (!DATA_IMG_RE.test(src)) {
            if (!ALLOWED_IMG_RE.test(src)) {
              throw new Error(`图片来源不在允许域：${src.slice(0, 80)}`);
            }
            if (src.startsWith('http://')) {
              src = 'https://' + src.slice(7);
            } else if (src.startsWith('//')) {
              src = 'https:' + src;
            }
          }
          attrs = attrs.replace(/\bsrc\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>]+)/i, `src="${Integrity.escapeHtml(src)}"`);
        } else if (tag === 'a') {
          attrs = attrs.replace(/\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/i,
            (_am: string, h1: string, h2: string, h3: string): string => {
              const hv = (h1 || h2 || h3 || '').trim();
              if (!/^https?:\/\//i.test(hv)) {
                return 'href="#"';
              }
              return `href="${Integrity.escapeHtml(hv)}"`;
            });
        }
        return `<${tag}${attrs}>`;
      });
    return cleaned;
  }

  static validateQuestions(questions: QuestionItem[]): void {
    if (questions.length === 0) {
      throw new Error('题库为空，无法生成导出文档');
    }
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      if (!q.id || q.id.trim().length === 0) {
        throw new Error(`第 ${i + 1} 题缺少题目 ID`);
      }
      if (Integrity.htmlToPlainText(q.subjectHtml).length === 0) {
        throw new Error(`第 ${i + 1} 题题干为空`);
      }
    }
  }

  static safeArchiveSegment(name: string): string {
    const cleaned = name.replace(/[\\/:*?"<>|\r\n]+/g, '_').trim();
    return cleaned.length > 0 ? cleaned.slice(0, 48) : '知卷导出文档';
  }

  static buildPrintDocumentHtml(
    questions: QuestionItem[],
    variantKey: string,
    title: string,
    smartPagination: boolean = true
  ): string {
    Integrity.validateQuestions(questions);
    const showAns = variantKey !== 'withoutAnswers';
    const isRed = variantKey === 'withAnswersRed';
    const ansColor = isRed ? '#c83e2b' : '#181817';
    const parts: string[] = [];
    parts.push(`<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><title>${Integrity.escapeHtml(title)}</title>`);
    parts.push(`<style>
      @page { size: A4; margin: 18mm; }
      body { font-family: "HarmonyOS Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif; font-size: 10.5pt; line-height: 1.6; color: #181817; margin: 0; padding: 12px 16px; }
      h1 { font-size: 15pt; margin: 0 0 12px; padding-bottom: 6px; border-bottom: 1.5px solid #181817; }
      article { margin: 8px 0 12px; padding-bottom: 8px; border-bottom: 1px solid #e8e6df; ${smartPagination ? 'page-break-inside: avoid; break-inside: avoid;' : ''} }
      .opt { margin: 2px 0 2px 12px; }
      .opt-true { color: ${ansColor}; font-weight: 700; }
      .ans { margin-top: 4px; color: ${ansColor}; font-weight: 700; }
      img { max-width: 92%; height: auto; vertical-align: middle; }
    </style></head><body>`);
    parts.push(`<h1>${Integrity.escapeHtml(title)}（共 ${questions.length} 题）</h1>`);
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      parts.push(`<article><div><strong>${i + 1}. [${Integrity.escapeHtml(q.questionType)}]</strong> ${Integrity.sanitizeRichHtml(q.subjectHtml)}</div>`);
      for (let oi = 0; oi < q.options.length; oi++) {
        const opt = q.options[oi];
        const cls = showAns && opt.isTrue ? 'opt opt-true' : 'opt';
        const letter = String.fromCharCode(65 + oi);
        parts.push(`<div class="${cls}">${letter}. ${Integrity.sanitizeRichHtml(opt.html)}</div>`);
      }
      if (showAns) {
        parts.push(`<div class="ans">答案：${Integrity.escapeHtml(Integrity.htmlToPlainText(q.answer))}</div>`);
        if (q.analysisHtml.trim().length > 0) {
          parts.push(`<div style="font-size:9.5pt;color:#57544e;">解析：${Integrity.sanitizeRichHtml(q.analysisHtml)}</div>`);
        }
      }
      parts.push(`</article>`);
    }
    parts.push(`</body></html>`);
    return parts.join('\n');
  }
}
