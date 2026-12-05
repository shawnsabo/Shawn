/**
 * 知卷 · AI 备考工坊 — HarmonyOS NEXT 纯 ArkTS 双向题库格式中心（零原生二进制依赖）
 * 支持：Excel (.xlsx)、Word (.docx)、Anki (.tsv)、Markdown (.md)、JSON（标准/学习通/雨课堂）、TXT
 */
import { Integrity } from './Integrity';
import { QuestionItem, QuestionOption } from './Models';

export class ZipFileEntry {
  name: string = '';
  data: Uint8Array = new Uint8Array(0);

  constructor(name: string, data: Uint8Array) {
    this.name = name;
    this.data = data;
  }
}

export class ParseBankResult {
  title: string = '';
  questions: QuestionItem[] = [];

  constructor(title: string, questions: QuestionItem[]) {
    this.title = title;
    this.questions = questions;
  }
}

const CRC_TABLE: Uint32Array = ((): Uint32Array => {
  const tbl = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) {
      c = (c & 1) !== 0 ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    }
    tbl[n] = c >>> 0;
  }
  return tbl;
})();

export class FormatConverter {
  static crc32(bytes: Uint8Array): number {
    let c = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) {
      c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
    }
    return (c ^ 0xffffffff) >>> 0;
  }

  /**
   * 生成标准 PKZIP (STORED 无损归档，零外部依赖，兼容 Microsoft Office / WPS / 解压工具)。
   */
  static buildStoredZip(entries: ZipFileEntry[]): Uint8Array {
    const localParts: Uint8Array[] = [];
    const centralParts: Uint8Array[] = [];
    let offset = 0;

    const writeU16 = (arr: Uint8Array, pos: number, val: number): void => {
      arr[pos] = val & 0xff;
      arr[pos + 1] = (val >>> 8) & 0xff;
    };
    const writeU32 = (arr: Uint8Array, pos: number, val: number): void => {
      arr[pos] = val & 0xff;
      arr[pos + 1] = (val >>> 8) & 0xff;
      arr[pos + 2] = (val >>> 16) & 0xff;
      arr[pos + 3] = (val >>> 24) & 0xff;
    };

    for (let i = 0; i < entries.length; i++) {
      const e = entries[i];
      const nameBytes = Integrity.utf8ToBytes(e.name);
      const crc = FormatConverter.crc32(e.data);
      const sz = e.data.length;

      const lfh = new Uint8Array(30 + nameBytes.length);
      writeU32(lfh, 0, 0x04034b50);
      writeU16(lfh, 4, 20);
      writeU16(lfh, 6, 0x0800); // UTF-8 filename flag
      writeU16(lfh, 8, 0);      // STORED
      writeU16(lfh, 10, 0);
      writeU16(lfh, 12, 0x21);
      writeU32(lfh, 14, crc);
      writeU32(lfh, 18, sz);
      writeU32(lfh, 22, sz);
      writeU16(lfh, 26, nameBytes.length);
      writeU16(lfh, 28, 0);
      lfh.set(nameBytes, 30);

      localParts.push(lfh);
      localParts.push(e.data);

      const cdfh = new Uint8Array(46 + nameBytes.length);
      writeU32(cdfh, 0, 0x02014b50);
      writeU16(cdfh, 4, 20);
      writeU16(cdfh, 6, 20);
      writeU16(cdfh, 8, 0x0800);
      writeU16(cdfh, 10, 0);
      writeU16(cdfh, 12, 0);
      writeU16(cdfh, 14, 0x21);
      writeU32(cdfh, 16, crc);
      writeU32(cdfh, 20, sz);
      writeU32(cdfh, 24, sz);
      writeU16(cdfh, 28, nameBytes.length);
      writeU16(cdfh, 30, 0);
      writeU16(cdfh, 32, 0);
      writeU16(cdfh, 34, 0);
      writeU16(cdfh, 36, 0);
      writeU32(cdfh, 38, 0);
      writeU32(cdfh, 42, offset);
      cdfh.set(nameBytes, 46);
      centralParts.push(cdfh);

      offset += lfh.length + sz;
    }

    let cdSize = 0;
    for (let i = 0; i < centralParts.length; i++) {
      cdSize += centralParts[i].length;
    }
    const eocd = new Uint8Array(22);
    writeU32(eocd, 0, 0x06054b50);
    writeU16(eocd, 4, 0);
    writeU16(eocd, 6, 0);
    writeU16(eocd, 8, entries.length);
    writeU16(eocd, 10, entries.length);
    writeU32(eocd, 12, cdSize);
    writeU32(eocd, 16, offset);
    writeU16(eocd, 20, 0);

    const totalLen = offset + cdSize + 22;
    const out = new Uint8Array(totalLen);
    let pos = 0;
    for (let i = 0; i < localParts.length; i++) {
      out.set(localParts[i], pos);
      pos += localParts[i].length;
    }
    for (let i = 0; i < centralParts.length; i++) {
      out.set(centralParts[i], pos);
      pos += centralParts[i].length;
    }
    out.set(eocd, pos);
    return out;
  }

  static escapeXml(s: string): string {
    return s
      .replace(/[\x00-\x08\x0B\x0C\x0E-\x1F]/g, '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&apos;');
  }

  private static colLetters(idx: number): string {
    let n = idx + 1;
    let res = '';
    while (n > 0) {
      const rem = (n - 1) % 26;
      res = String.fromCharCode(65 + rem) + res;
      n = Math.floor((n - 1) / 26);
    }
    return res;
  }

  static exportToXlsx(questions: QuestionItem[], variantKey: string, title: string): Uint8Array {
    Integrity.validateQuestions(questions);
    const headers: string[] = [
      '题型', '题干', '选项A', '选项B', '选项C', '选项D',
      '选项E', '选项F', '答案', '解析', '章节', '学科'
    ];
    const rows: string[][] = [headers];
    const hideAns = variantKey === 'withoutAnswers';

    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      const row: string[] = [q.questionType || '单选题', Integrity.htmlToPlainText(q.subjectHtml)];
      for (let oi = 0; oi < 6; oi++) {
        row.push(oi < q.options.length ? Integrity.htmlToPlainText(q.options[oi].html) : '');
      }
      let ansCell = '';
      if (!hideAns) {
        if (q.isChoice || Integrity.isChoiceQuestion(q.questionType)) {
          const m = Integrity.htmlToPlainText(q.answer).toUpperCase().match(/[A-H]/g);
          ansCell = m ? m.join('') : Integrity.htmlToPlainText(q.answer);
        } else {
          ansCell = Integrity.htmlToPlainText(q.answer);
        }
      }
      row.push(ansCell);
      row.push(hideAns ? '' : Integrity.htmlToPlainText(q.analysisHtml));
      row.push(q.chapterName || '未分类章节');
      row.push(q.subjectName || title || '未分类学科');
      rows.push(row);
    }

    const rowXmls: string[] = [];
    for (let r = 0; r < rows.length; r++) {
      const rNum = r + 1;
      const cells: string[] = [];
      for (let c = 0; c < rows[r].length; c++) {
        const val = rows[r][c];
        if (val.length > 0) {
          const ref = `${FormatConverter.colLetters(c)}${rNum}`;
          cells.push(`<c r="${ref}" t="inlineStr"><is><t>${FormatConverter.escapeXml(val)}</t></is></c>`);
        }
      }
      rowXmls.push(`<row r="${rNum}">${cells.join('')}</row>`);
    }

    const contentTypes = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>`;
    const rootRels = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>`;
    const workbook = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets><sheet name="题库导出" sheetId="1" r:id="rId1"/></sheets>
</workbook>`;
    const wbRels = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>`;
    const sheet1 = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>${rowXmls.join('')}</sheetData>
</worksheet>`;

    return FormatConverter.buildStoredZip([
      new ZipFileEntry('[Content_Types].xml', Integrity.utf8ToBytes(contentTypes)),
      new ZipFileEntry('_rels/.rels', Integrity.utf8ToBytes(rootRels)),
      new ZipFileEntry('xl/workbook.xml', Integrity.utf8ToBytes(workbook)),
      new ZipFileEntry('xl/_rels/workbook.xml.rels', Integrity.utf8ToBytes(wbRels)),
      new ZipFileEntry('xl/worksheets/sheet1.xml', Integrity.utf8ToBytes(sheet1))
    ]);
  }

  static exportToAnkiTsv(questions: QuestionItem[], title: string): Uint8Array {
    Integrity.validateQuestions(questions);
    const lines: string[] = ['#separator:tab', '#html:true', `#deck:${title || '知卷题库'}`];
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      const opts = q.options
        .map((o: QuestionOption, idx: number): string => `${String.fromCharCode(65 + idx)}. ${Integrity.htmlToPlainText(o.html)}`)
        .join('<br>');
      const front = `[${q.questionType}] ${Integrity.htmlToPlainText(q.subjectHtml)}${opts ? '<br><br>' + opts : ''}`
        .replace(/\t|\r|\n/g, ' ');
      const back = `<b>答案：</b>${Integrity.htmlToPlainText(q.answer)}${q.analysisHtml ? '<br><b>解析：</b>' + Integrity.htmlToPlainText(q.analysisHtml) : ''}`
        .replace(/\t|\r|\n/g, ' ');
      const tag = (q.chapterName || '默认章节').replace(/\s+/g, '_');
      lines.push(`${front}\t${back}\t${tag}`);
    }
    return Integrity.utf8ToBytes(lines.join('\n'));
  }

  static exportToMarkdown(questions: QuestionItem[], variantKey: string, title: string): Uint8Array {
    Integrity.validateQuestions(questions);
    const showAns = variantKey !== 'withoutAnswers';
    const lines: string[] = [`# ${title}`, ''];
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      lines.push(`### 第 ${i + 1} 题（${q.questionType}）`);
      lines.push(Integrity.htmlToPlainText(q.subjectHtml));
      for (let oi = 0; oi < q.options.length; oi++) {
        lines.push(`${String.fromCharCode(65 + oi)}. ${Integrity.htmlToPlainText(q.options[oi].html)}`);
      }
      if (showAns) {
        lines.push(`**答案**：${Integrity.htmlToPlainText(q.answer)}`);
        if (q.analysisHtml.trim().length > 0) {
          lines.push(`**解析**：${Integrity.htmlToPlainText(q.analysisHtml)}`);
        }
      }
      lines.push('');
    }
    return Integrity.utf8ToBytes(lines.join('\n'));
  }

  static exportToJson(questions: QuestionItem[], variantKey: string, title: string): Uint8Array {
    Integrity.validateQuestions(questions);
    const hideAns = variantKey === 'withoutAnswers';
    const itemsStr: string[] = [];
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      const optsJson = q.options.map((o: QuestionOption): string =>
        `{"is_true":${hideAns ? 'false' : String(o.isTrue)},"html":${JSON.stringify(o.html)}}`
      ).join(',');
      itemsStr.push(
        `{"id":${JSON.stringify(q.id)},"question_type":${JSON.stringify(q.questionType)},"subject_html":${JSON.stringify(q.subjectHtml)},"answer":${JSON.stringify(hideAns ? '' : q.answer)},"subject_name":${JSON.stringify(q.subjectName)},"chapter_name":${JSON.stringify(q.chapterName)},"analysis_html":${JSON.stringify(hideAns ? '' : q.analysisHtml)},"options":[${optsJson}]}`
      );
    }
    const root = `{"title":${JSON.stringify(title)},"count":${questions.length},"questions":[${itemsStr.join(',\n')}]}`;
    return Integrity.utf8ToBytes(root);
  }

  static importFromText(fileName: string, text: string): ParseBankResult {
    const baseTitle = fileName.replace(/\.[^.]+$/, '') || '导入题库';
    const trimmed = text.trim();
    if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
      return FormatConverter.parseJsonBank(baseTitle, trimmed);
    }
    if (fileName.toLowerCase().endsWith('.tsv') || trimmed.startsWith('#separator:tab')) {
      return FormatConverter.parseTsvBank(baseTitle, trimmed);
    }
    return FormatConverter.parseMarkdownOrTextBank(baseTitle, trimmed);
  }

  private static parseJsonBank(baseTitle: string, jsonText: string): ParseBankResult {
    const parsed = JSON.parse(jsonText) as Record<string, Object>;
    let title = baseTitle;
    let rawArr: Record<string, Object>[] = [];
    if (Array.isArray(parsed)) {
      rawArr = parsed as Record<string, Object>[];
    } else {
      if (typeof parsed['title'] === 'string' && (parsed['title'] as string).trim().length > 0) {
        title = (parsed['title'] as string).trim();
      }
      const dataObj = parsed['data'] as Record<string, Object> | undefined;
      if (dataObj && typeof dataObj['name'] === 'string') {
        title = dataObj['name'] as string;
      }
      if (Array.isArray(parsed['questions'])) {
        rawArr = parsed['questions'] as Record<string, Object>[];
      } else if (dataObj && Array.isArray(dataObj['problems'])) {
        rawArr = dataObj['problems'] as Record<string, Object>[];
      } else if (Array.isArray(parsed['items'])) {
        rawArr = parsed['items'] as Record<string, Object>[];
      }
    }

    const out: QuestionItem[] = [];
    for (let i = 0; i < rawArr.length; i++) {
      const r = rawArr[i];
      const id = String(r['id'] ?? r['ProblemID'] ?? `json:${i + 1}`);
      const qtype = String(r['question_type'] ?? r['questionType'] ?? r['TypeText'] ?? '单选题');
      const stem = String(r['subject_html'] ?? r['stem'] ?? r['Body'] ?? r['question'] ?? '').trim();
      if (stem.length === 0) {
        continue;
      }
      let ans = '';
      const rawAns = r['answer'] ?? r['right_answers'] ?? r['Answer'] ?? '';
      if (Array.isArray(rawAns)) {
        ans = (rawAns as Object[]).map((x: Object): string => String(x)).join('');
      } else {
        ans = String(rawAns);
      }
      const ana = String(r['analysis_html'] ?? r['analysis'] ?? r['Remark'] ?? '');
      const chap = String(r['chapter_name'] ?? r['chapter'] ?? '未分类章节');
      const subj = String(r['subject_name'] ?? r['subject'] ?? title);

      const opts: QuestionOption[] = [];
      const rawOpts = r['options'] ?? r['Options'];
      if (Array.isArray(rawOpts)) {
        const optList = rawOpts as Object[];
        const ansLetters = ans.toUpperCase();
        for (let k = 0; k < optList.length; k++) {
          const item = optList[k];
          const letter = String.fromCharCode(65 + k);
          if (typeof item === 'string') {
            const cleanOpt = item.replace(/^[A-H][.、．)）:：]\s*/i, '');
            opts.push(new QuestionOption(ansLetters.includes(letter), cleanOpt));
          } else {
            const oRec = item as Record<string, Object>;
            const htmlVal = String(oRec['html'] ?? oRec['value'] ?? oRec['text'] ?? '').replace(/^[A-H][.、．)）:：]\s*/i, '');
            const isTr = Boolean(oRec['is_true'] ?? oRec['isTrue'] ?? ansLetters.includes(letter));
            if (htmlVal.length > 0) {
              opts.push(new QuestionOption(isTr, htmlVal));
            }
          }
        }
      }
      out.push(
        new QuestionItem(
          id,
          qtype,
          stem.includes('<') ? stem : `<p>${Integrity.escapeHtml(stem)}</p>`,
          ans || '略',
          opts.length > 0,
          opts,
          subj,
          chap,
          ana,
          opts.length > 0 || Integrity.isChoiceQuestion(qtype)
        )
      );
    }
    Integrity.validateQuestions(out);
    return new ParseBankResult(title, out);
  }

  private static parseTsvBank(baseTitle: string, text: string): ParseBankResult {
    const out: QuestionItem[] = [];
    const lines = text.split(/\r?\n/);
    for (let i = 0; i < lines.length; i++) {
      const ln = lines[i].trim();
      if (ln.length === 0 || ln.startsWith('#')) {
        continue;
      }
      const cols = ln.split('\t');
      if (cols.length < 2) {
        continue;
      }
      const front = cols[0];
      const back = cols[1];
      const chap = cols.length >= 3 && cols[2].trim().length > 0 ? cols[2].trim() : '未分类章节';
      out.push(
        new QuestionItem(
          `tsv:${out.length + 1}`,
          '记忆卡',
          `<p>${Integrity.escapeHtml(Integrity.htmlToPlainText(front))}</p>`,
          Integrity.htmlToPlainText(back),
          false,
          [],
          baseTitle,
          chap,
          '',
          false
        )
      );
    }
    Integrity.validateQuestions(out);
    return new ParseBankResult(baseTitle, out);
  }

  private static parseMarkdownOrTextBank(baseTitle: string, text: string): ParseBankResult {
    const lines = text.split(/\r?\n/);
    const out: QuestionItem[] = [];
    let curStem = '';
    let curType = '单选题';
    let curOpts: QuestionOption[] = [];
    let curAns = '';
    let curAna = '';

    const flush = (): void => {
      if (curStem.trim().length === 0) {
        return;
      }
      const upAns = curAns.toUpperCase();
      const finalOpts = curOpts.map((o: QuestionOption, idx: number): QuestionOption => {
        const ltr = String.fromCharCode(65 + idx);
        return new QuestionOption(o.isTrue || upAns.includes(ltr), o.html);
      });
      out.push(
        new QuestionItem(
          `md:${out.length + 1}`,
          curType,
          `<p>${Integrity.escapeHtml(curStem.trim())}</p>`,
          curAns.trim() || '略',
          finalOpts.length > 0,
          finalOpts,
          baseTitle,
          '未分类章节',
          curAna.trim(),
          finalOpts.length > 0
        )
      );
      curStem = '';
      curOpts = [];
      curAns = '';
      curAna = '';
    };

    for (let i = 0; i < lines.length; i++) {
      const s = lines[i].trim();
      if (s.length === 0) {
        continue;
      }
      const qMatch = s.match(/^(?:###\s*第\s*\d+\s*题[（(]([^）)]+)[）)]|(?:\d+)[.、．)）]\s*)(.*)$/);
      if (qMatch) {
        flush();
        if (qMatch[1]) {
          curType = qMatch[1].trim();
        }
        curStem = (qMatch[2] || '').trim();
        continue;
      }
      const optMatch = s.match(/^(?:[-*]\s*)?([A-H])[.、．)）:：]\s*(.+)$/);
      if (optMatch) {
        curOpts.push(new QuestionOption(false, optMatch[2].trim()));
        continue;
      }
      const ansMatch = s.match(/^(?:\*\*)?(?:正确|标准|参考)?答案(?:\*\*)?\s*[:：]\s*(.*)$/);
      if (ansMatch) {
        curAns = ansMatch[1].trim();
        continue;
      }
      const anaMatch = s.match(/^(?:\*\*)?(?:答案|题目)?解析(?:\*\*)?\s*[:：]\s*(.*)$/);
      if (anaMatch) {
        curAna = anaMatch[1].trim();
        continue;
      }
      if (curStem.length > 0 && curOpts.length === 0 && curAns.length === 0) {
        curStem += ' ' + s;
      } else if (curStem.length === 0 && !s.startsWith('#')) {
        curStem = s;
      }
    }
    flush();
    Integrity.validateQuestions(out);
    return new ParseBankResult(baseTitle, out);
  }
}
