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

  static colLetters(idx: number): string {
    let n = idx + 1;
    let res = '';
    while (n > 0) {
      const rem = (n - 1) % 26;
      res = String.fromCharCode(65 + rem) + res;
      n = Math.floor((n - 1) / 26);
    }
    return res;
  }

  static colLettersToIndex(ref: string): number {
    const m = ref.toUpperCase().match(/^([A-Z]+)/);
    if (!m) {
      return 0;
    }
    let val = 0;
    for (let i = 0; i < m[1].length; i++) {
      val = val * 26 + (m[1].charCodeAt(i) - 64);
    }
    return Math.max(0, val - 1);
  }

  static unescapeXml(s: string): string {
    return s
      .replace(/&lt;/g, '<')
      .replace(/&gt;/g, '>')
      .replace(/&quot;/g, '"')
      .replace(/&apos;/g, "'")
      .replace(/&#39;/g, "'")
      .replace(/&#(\d+);/g, (_a: string, d: string): string => String.fromCharCode(Number(d)))
      .replace(/&#x([0-9a-fA-F]+);/g, (_a: string, h: string): string => String.fromCharCode(parseInt(h, 16)))
      .replace(/&amp;/g, '&');
  }

  private static readonly MAX_INFLATE_BYTES: number = 16 * 1024 * 1024;

  static gunzipBytes(gzipBytes: Uint8Array): Uint8Array {
    if (gzipBytes.length < 18 || gzipBytes[0] !== 0x1f || gzipBytes[1] !== 0x8b || gzipBytes[2] !== 0x08) {
      throw new Error('GZIP 数据头无效');
    }
    const flg = gzipBytes[3];
    let pos = 10;
    if ((flg & 0x04) !== 0) {
      if (pos + 2 > gzipBytes.length) throw new Error('GZIP FEXTRA 越界');
      const xlen = gzipBytes[pos] | (gzipBytes[pos + 1] << 8);
      pos += 2 + xlen;
    }
    if ((flg & 0x08) !== 0) {
      while (pos < gzipBytes.length && gzipBytes[pos] !== 0) pos++;
      pos++;
    }
    if ((flg & 0x10) !== 0) {
      while (pos < gzipBytes.length && gzipBytes[pos] !== 0) pos++;
      pos++;
    }
    if ((flg & 0x02) !== 0) {
      pos += 2;
    }
    if (pos >= gzipBytes.length - 8) {
      throw new Error('GZIP 载荷不完整');
    }
    return FormatConverter.inflateRaw(gzipBytes.slice(pos, gzipBytes.length - 8));
  }

  /**
   * 纯 ArkTS RFC 1951 DEFLATE 解压引擎（支持 STORED / Fixed Huffman / Dynamic Huffman，带 16MB 与越界防护）。
   */
  static inflateRaw(comp: Uint8Array): Uint8Array {
    let bitPos = 0;
    const totalBits = comp.length * 8;
    const out: number[] = [];
    const pushByte = (b: number): void => {
      if (out.length >= FormatConverter.MAX_INFLATE_BYTES) {
        throw new Error('解压体积超过 16MB 安全上限');
      }
      out.push(b);
    };

    const readBit = (): number => {
      if (bitPos >= totalBits) {
        throw new Error('DEFLATE 数据意外结束');
      }
      const byteIdx = bitPos >>> 3;
      const bitOff = bitPos & 7;
      bitPos++;
      return (comp[byteIdx] >>> bitOff) & 1;
    };

    const readBits = (n: number): number => {
      let val = 0;
      for (let i = 0; i < n; i++) {
        val |= readBit() << i;
      }
      return val;
    };

    const alignByte = (): void => {
      const rem = bitPos & 7;
      if (rem !== 0) {
        bitPos += 8 - rem;
      }
    };

    const buildHuff = (lengths: number[]): Map<number, number> => {
      let maxBits = 0;
      for (let i = 0; i < lengths.length; i++) {
        if (lengths[i] > maxBits) {
          maxBits = lengths[i];
        }
      }
      const blCount = new Int32Array(maxBits + 2);
      for (let i = 0; i < lengths.length; i++) {
        if (lengths[i] > 0) {
          blCount[lengths[i]]++;
        }
      }
      const nextCode = new Int32Array(maxBits + 2);
      let code = 0;
      for (let bits = 1; bits <= maxBits; bits++) {
        code = (code + blCount[bits - 1]) << 1;
        nextCode[bits] = code;
      }
      // key = (codeLen << 16) | code -> symbol
      const table = new Map<number, number>();
      for (let sym = 0; sym < lengths.length; sym++) {
        const len = lengths[sym];
        if (len > 0) {
          table.set((len << 16) | nextCode[len], sym);
          nextCode[len]++;
        }
      }
      return table;
    };

    const decodeSym = (table: Map<number, number>): number => {
      let code = 0;
      for (let len = 1; len <= 16; len++) {
        code = (code << 1) | readBit();
        const hit = table.get((len << 16) | code);
        if (hit !== undefined) {
          return hit;
        }
      }
      throw new Error('DEFLATE Huffman 码表解码失败');
    };

    const lenBase: number[] = [3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258];
    const lenExtra: number[] = [0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0];
    const distBase: number[] = [1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577];
    const distExtra: number[] = [0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13];
    const clOrder: number[] = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15];

    let fixedLitTable: Map<number, number> | null = null;
    let fixedDistTable: Map<number, number> | null = null;

    let bfinal = 0;
    while (bfinal === 0) {
      bfinal = readBit();
      const btype = readBits(2);
      if (btype === 0) {
        alignByte();
        const byteOff = bitPos >>> 3;
        if (byteOff + 4 > comp.length) {
          throw new Error('DEFLATE 非压缩块越界');
        }
        const len = comp[byteOff] | (comp[byteOff + 1] << 8);
        bitPos = (byteOff + 4) * 8;
        for (let i = 0; i < len && byteOff + 4 + i < comp.length; i++) {
          pushByte(comp[byteOff + 4 + i]);
        }
        bitPos = (byteOff + 4 + len) * 8;
      } else if (btype === 1 || btype === 2) {
        let litTable: Map<number, number>;
        let distTable: Map<number, number>;
        if (btype === 1) {
          if (!fixedLitTable || !fixedDistTable) {
            const fl: number[] = [];
            for (let i = 0; i <= 143; i++) fl.push(8);
            for (let i = 144; i <= 255; i++) fl.push(9);
            for (let i = 256; i <= 279; i++) fl.push(7);
            for (let i = 280; i <= 287; i++) fl.push(8);
            fixedLitTable = buildHuff(fl);
            const fd: number[] = [];
            for (let i = 0; i < 32; i++) fd.push(5);
            fixedDistTable = buildHuff(fd);
          }
          litTable = fixedLitTable;
          distTable = fixedDistTable;
        } else {
          const hlit = readBits(5) + 257;
          const hdist = readBits(5) + 1;
          const hclen = readBits(4) + 4;
          if (hlit > 286 || hdist > 30 || hclen > 19) {
            throw new Error('DEFLATE Huffman 表头越界');
          }
          const clLens: number[] = new Array<number>(19).fill(0);
          for (let i = 0; i < hclen; i++) {
            clLens[clOrder[i]] = readBits(3);
          }
          const clTable = buildHuff(clLens);
          const allLens: number[] = [];
          while (allLens.length < hlit + hdist) {
            const sym = decodeSym(clTable);
            if (sym < 16) {
              allLens.push(sym);
            } else if (sym === 16) {
              const prev = allLens.length > 0 ? allLens[allLens.length - 1] : 0;
              const rep = 3 + readBits(2);
              for (let r = 0; r < rep && allLens.length < hlit + hdist; r++) allLens.push(prev);
            } else if (sym === 17) {
              const rep = 3 + readBits(3);
              for (let r = 0; r < rep && allLens.length < hlit + hdist; r++) allLens.push(0);
            } else {
              const rep = 11 + readBits(7);
              for (let r = 0; r < rep && allLens.length < hlit + hdist; r++) allLens.push(0);
            }
          }
          litTable = buildHuff(allLens.slice(0, hlit));
          distTable = buildHuff(allLens.slice(hlit, hlit + hdist));
        }

        while (true) {
          const sym = decodeSym(litTable);
          if (sym < 256) {
            pushByte(sym);
          } else if (sym === 256) {
            break;
          } else {
            const lIdx = sym - 257;
            if (lIdx < 0 || lIdx >= lenBase.length) {
              throw new Error(`DEFLATE 长度码越界：${sym}`);
            }
            const length = lenBase[lIdx] + (lenExtra[lIdx] > 0 ? readBits(lenExtra[lIdx]) : 0);
            const dIdx = decodeSym(distTable);
            if (dIdx < 0 || dIdx >= distBase.length) {
              throw new Error(`DEFLATE 距离码越界：${dIdx}`);
            }
            const dist = distBase[dIdx] + (distExtra[dIdx] > 0 ? readBits(distExtra[dIdx]) : 0);
            if (dist <= 0 || dist > out.length) {
              throw new Error(`DEFLATE 距离越界：${dist}/${out.length}`);
            }
            for (let k = 0; k < length; k++) {
              pushByte(out[out.length - dist]);
            }
          }
        }
      } else {
        throw new Error(`不支持的 DEFLATE 块类型：${btype}`);
      }
    }
    return new Uint8Array(out);
  }

  /**
   * 解析标准 PKZIP / OOXML (.xlsx / .docx / .pptx) 归档：同时兼容 STORED(0) 与 DEFLATE(8)。
   */
  static readZipEntries(zipBytes: Uint8Array): Map<string, Uint8Array> {
    const u16 = (off: number): number => zipBytes[off] | (zipBytes[off + 1] << 8);
    const u32 = (off: number): number =>
      ((zipBytes[off]) | (zipBytes[off + 1] << 8) | (zipBytes[off + 2] << 16) | (zipBytes[off + 3] << 24)) >>> 0;

    const entries = new Map<string, Uint8Array>();
    // 优先定位 End of Central Directory (0x06054b50)，完整支持 data descriptor (compSize 在 LFH 为 0)
    let eocdOff = -1;
    const minSearch = Math.max(0, zipBytes.length - 65558);
    for (let i = zipBytes.length - 22; i >= minSearch; i--) {
      if (zipBytes[i] === 0x50 && zipBytes[i + 1] === 0x4b && zipBytes[i + 2] === 0x05 && zipBytes[i + 3] === 0x06) {
        eocdOff = i;
        break;
      }
    }

    if (eocdOff >= 0) {
      const cdTotal = u16(eocdOff + 10);
      const cdOffset = u32(eocdOff + 16);
      let pos = cdOffset;
      for (let i = 0; i < cdTotal && pos + 46 <= zipBytes.length; i++) {
        if (u32(pos) !== 0x02014b50) {
          break;
        }
        const method = u16(pos + 10);
        const compSz = u32(pos + 20);
        const nameLen = u16(pos + 28);
        const extraLen = u16(pos + 30);
        const cmtLen = u16(pos + 32);
        const lfhOff = u32(pos + 42);
        const name = Integrity.bytesToUtf8(zipBytes.slice(pos + 46, pos + 46 + nameLen));
        pos += 46 + nameLen + extraLen + cmtLen;
        if (lfhOff + 30 <= zipBytes.length && u32(lfhOff) === 0x04034b50) {
          const lNameLen = u16(lfhOff + 26);
          const lExtraLen = u16(lfhOff + 28);
          const dataStart = lfhOff + 30 + lNameLen + lExtraLen;
          const compSlice = zipBytes.slice(dataStart, Math.min(zipBytes.length, dataStart + compSz));
          if (method === 0) {
            entries.set(name, compSlice);
          } else if (method === 8) {
            entries.set(name, FormatConverter.inflateRaw(compSlice));
          }
        }
      }
      if (entries.size > 0) {
        return entries;
      }
    }

    let lpos = 0;
    while (lpos + 30 <= zipBytes.length && u32(lpos) === 0x04034b50) {
      const method = u16(lpos + 8);
      const compSz = u32(lpos + 18);
      const nameLen = u16(lpos + 26);
      const extraLen = u16(lpos + 28);
      const name = Integrity.bytesToUtf8(zipBytes.slice(lpos + 30, lpos + 30 + nameLen));
      const dStart = lpos + 30 + nameLen + extraLen;
      const slice = zipBytes.slice(dStart, Math.min(zipBytes.length, dStart + compSz));
      if (method === 0) {
        entries.set(name, slice);
      } else if (method === 8) {
        entries.set(name, FormatConverter.inflateRaw(slice));
      }
      lpos = dStart + compSz;
    }
    return entries;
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

  static exportToAnkiTsv(questions: QuestionItem[], title: string, variantKey: string = 'withAnswersRed'): Uint8Array {
    Integrity.validateQuestions(questions);
    const hideAns = variantKey === 'withoutAnswers';
    const cleanDeck = (title || '知卷题库').replace(/[\t\r\n]+/g, ' ').trim() || '知卷题库';
    const lines: string[] = ['#separator:tab', '#html:true', `#deck:${cleanDeck}`];
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      const opts = q.options
        .map((o: QuestionOption, idx: number): string => `${String.fromCharCode(65 + idx)}. ${Integrity.escapeHtml(Integrity.htmlToPlainText(o.html))}`)
        .join('<br>');
      const front = `[${Integrity.escapeHtml(q.questionType)}] ${Integrity.escapeHtml(Integrity.htmlToPlainText(q.subjectHtml))}${opts ? '<br><br>' + opts : ''}`
        .replace(/[\t\r\n]+/g, ' ');
      const back = hideAns
        ? '<b>答案：</b>（无答案自测模式已隐藏）'
        : `<b>答案：</b>${Integrity.escapeHtml(Integrity.htmlToPlainText(q.answer))}${q.analysisHtml ? '<br><b>解析：</b>' + Integrity.escapeHtml(Integrity.htmlToPlainText(q.analysisHtml)) : ''}`
            .replace(/[\t\r\n]+/g, ' ');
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

  static importFromBytes(fileName: string, bytes: Uint8Array): ParseBankResult {
    const ext = fileName.includes('.') ? fileName.slice(fileName.lastIndexOf('.') + 1).toLowerCase() : '';
    const baseTitle = fileName.replace(/\.[^.]+$/, '') || '导入题库';
    const isZip = bytes.length >= 4 && bytes[0] === 0x50 && bytes[1] === 0x4b;
    if (ext === 'xlsx' || (isZip && ext !== 'docx' && ext !== 'pptx')) {
      const entries = FormatConverter.readZipEntries(bytes);
      return FormatConverter.parseXlsxEntries(baseTitle, entries);
    }
    if (ext === 'docx') {
      const entries = FormatConverter.readZipEntries(bytes);
      const docBytes = entries.get('word/document.xml');
      if (!docBytes) {
        throw new Error('DOCX 文件缺少 word/document.xml 正文');
      }
      const txt = FormatConverter.extractDocxParagraphs(Integrity.bytesToUtf8(docBytes));
      return FormatConverter.parseMarkdownOrTextBank(baseTitle, txt);
    }
    return FormatConverter.importFromText(fileName, Integrity.bytesToUtf8(bytes));
  }

  static extractDocxParagraphs(docXml: string): string {
    const paras = docXml.match(/<w:p\b[\s\S]*?<\/w:p>/g) || [];
    const lines: string[] = [];
    for (let i = 0; i < paras.length; i++) {
      const runs = paras[i].match(/<w:t(?:\s[^/>]*)?>([\s\S]*?)<\/w:t>/g) || [];
      let line = '';
      for (let r = 0; r < runs.length; r++) {
        line += FormatConverter.unescapeXml(runs[r].replace(/^<w:t(?:\s[^/>]*)?>|<\/w:t>$/g, ''));
      }
      if (line.trim().length > 0) {
        lines.push(line.trim());
      }
    }
    return lines.join('\n');
  }

  private static parseXlsxEntries(baseTitle: string, entries: Map<string, Uint8Array>): ParseBankResult {
    const sst: string[] = [];
    const sstBytes = entries.get('xl/sharedStrings.xml');
    if (sstBytes) {
      const sstXml = Integrity.bytesToUtf8(sstBytes);
      const siBlocks = sstXml.match(/<si\b[\s\S]*?<\/si>/g) || [];
      for (let i = 0; i < siBlocks.length; i++) {
        const ts = siBlocks[i].match(/<t(?:\s[^/>]*)?>([\s\S]*?)<\/t>/g) || [];
        let val = '';
        for (let k = 0; k < ts.length; k++) {
          val += FormatConverter.unescapeXml(ts[k].replace(/^<t(?:\s[^/>]*)?>|<\/t>$/g, ''));
        }
        sst.push(val);
      }
    }

    let sheetBytes: Uint8Array | undefined = entries.get('xl/worksheets/sheet1.xml');
    if (!sheetBytes) {
      entries.forEach((data: Uint8Array, k: string): void => {
        if (!sheetBytes && /^xl\/worksheets\/sheet\d+\.xml$/i.test(k)) {
          sheetBytes = data;
        }
      });
    }
    if (!sheetBytes) {
      throw new Error('Excel 文件缺少工作表数据');
    }

    const sheetXml = Integrity.bytesToUtf8(sheetBytes);
    const rowMatches = sheetXml.match(/<row\b[^>]*>[\s\S]*?<\/row>/g) || [];
    const rawRows: string[][] = [];
    for (let r = 0; r < rowMatches.length; r++) {
      const cellMatches = rowMatches[r].match(/<c\b[^>]*?(?:\/>|>[\s\S]*?<\/c>)/g) || [];
      const rowCells: string[] = [];
      let fallbackCol = 0;
      for (let c = 0; c < cellMatches.length; c++) {
        const cm = cellMatches[c];
        const rAttr = cm.match(/\br="([A-Z]+\d+)"/i);
        const colIdx = rAttr ? FormatConverter.colLettersToIndex(rAttr[1]) : fallbackCol;
        fallbackCol = colIdx + 1;
        while (rowCells.length <= colIdx) {
          rowCells.push('');
        }
        const tAttr = cm.match(/\bt="([^"]+)"/i);
        const cellType = tAttr ? tAttr[1] : '';
        let cellText = '';
        if (cellType === 'inlineStr') {
          const ts = cm.match(/<t(?:\s[^/>]*)?>([\s\S]*?)<\/t>/g) || [];
          for (let ti = 0; ti < ts.length; ti++) {
            cellText += FormatConverter.unescapeXml(ts[ti].replace(/^<t(?:\s[^/>]*)?>|<\/t>$/g, ''));
          }
        } else {
          const vm = cm.match(/<v>([\s\S]*?)<\/v>/);
          if (vm) {
            const rawV = FormatConverter.unescapeXml(vm[1]);
            cellText = cellType === 's' ? (sst[Number(rawV)] ?? rawV) : rawV;
          }
        }
        rowCells[colIdx] = cellText.trim();
      }
      if (rowCells.some((x: string): boolean => x.length > 0)) {
        rawRows.push(rowCells);
      }
    }
    if (rawRows.length < 2) {
      throw new Error('Excel 表格至少需包含表头行与 1 行题目');
    }

    const colMap = new Map<string, number>();
    const optCols: number[] = [];
    const header = rawRows[0];
    for (let i = 0; i < header.length; i++) {
      const h = header[i].trim().toLowerCase();
      if (h === '题型' || h === '题目类型' || h === 'type') colMap.set('qtype', i);
      else if (h === '题干' || h === '题目' || h === '问题' || h === 'stem' || h === 'question') colMap.set('stem', i);
      else if (h === '答案' || h === '正确答案' || h === '标准答案' || h === 'answer') colMap.set('answer', i);
      else if (h === '解析' || h === '答案解析' || h === 'analysis') colMap.set('analysis', i);
      else if (h === '章节' || h === 'chapter') colMap.set('chapter', i);
      else if (h === '学科' || h === '科目' || h === 'subject') colMap.set('subject', i);
      else if (/^选项[a-h]$/.test(h) || /^[a-h]$/.test(h)) optCols.push(i);
    }
    if (!colMap.has('stem')) {
      colMap.set('qtype', 0);
      colMap.set('stem', Math.min(1, header.length - 1));
    }

    const out: QuestionItem[] = [];
    for (let r = 1; r < rawRows.length; r++) {
      const row = rawRows[r];
      const stem = (row[colMap.get('stem') ?? 1] ?? '').trim();
      if (stem.length === 0) {
        continue;
      }
      const qtype = (colMap.has('qtype') ? row[colMap.get('qtype')!] : '单选题') || '单选题';
      const ans = (colMap.has('answer') ? row[colMap.get('answer')!] : '') || '';
      const ana = (colMap.has('analysis') ? row[colMap.get('analysis')!] : '') || '';
      const chap = (colMap.has('chapter') ? row[colMap.get('chapter')!] : '') || '未分类章节';
      const subj = (colMap.has('subject') ? row[colMap.get('subject')!] : '') || baseTitle;
      const ansUpper = ans.toUpperCase();
      const opts: QuestionOption[] = [];
      for (let oi = 0; oi < optCols.length; oi++) {
        const text = (row[optCols[oi]] ?? '').trim();
        if (text.length > 0) {
          const letter = String.fromCharCode(65 + oi);
          opts.push(new QuestionOption(ansUpper.includes(letter), `<p>${Integrity.escapeHtml(text)}</p>`));
        }
      }
      out.push(
        new QuestionItem(
          `xlsx:${r}`,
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
    return new ParseBankResult(baseTitle, out);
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
