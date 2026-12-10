/**
 * 知卷 · AI 备考工坊 — HarmonyOS NEXT 融智云考原生网络与 RSA1024|PKCS1 加解密客户端
 * 采用鸿蒙原生 @kit.NetworkKit 与 @kit.CryptoArchitectureKit 实现。
 */
import { http } from '@kit.NetworkKit';
import { cryptoFramework } from '@kit.CryptoArchitectureKit';
import { FormatConverter } from './FormatConverter';
import { Integrity } from './Integrity';
import { ChapterItem, PracticeItem, QuestionItem, QuestionOption, QuestionTypeItem } from './Models';

const BASE_URL: string = 'https://api.cctrcloud.net/mobile/index.php';
const RSA_PUB_B64: string =
  'MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDO3r40irpueBqKoCSh01YG8qhX' +
  'XH10pgZje98q7ZvjOWad/da8Eejrbs3uyNOEwYmFJckUA8X0MiGOr3Mlv1VAXTA9' +
  'T9YxbBObkLNUMj2VWLbjgZNiDzZwqeprLVvIbQSLSEUseVf/EmdCeEgMOzxnahsK' +
  'KIs7u+iN13xPFBY0kwIDAQAB';

export class CctrApiClient {
  private authKey: string = '';
  private cookieJar: Map<string, string> = new Map<string, string>();

  getAuthKey(): string {
    return this.authKey;
  }

  clearSession(): void {
    this.authKey = '';
    this.cookieJar.clear();
  }

  private buildCookieHeader(): string {
    const pairs: string[] = [];
    this.cookieJar.forEach((val: string, key: string): void => {
      pairs.push(`${key}=${val}`);
    });
    return pairs.join('; ');
  }

  private captureSetCookie(headers: Record<string, Object> | undefined): void {
    if (!headers) {
      return;
    }
    const keys = Object.keys(headers);
    for (let i = 0; i < keys.length; i++) {
      const k = keys[i];
      if (k.toLowerCase() === 'set-cookie') {
        const rawVal = headers[k];
        const list: string[] = Array.isArray(rawVal)
          ? (rawVal as Object[]).map((x: Object): string => String(x))
          : [String(rawVal)];
        for (let j = 0; j < list.length; j++) {
          const firstSeg = list[j].split(';')[0] || '';
          const eqPos = firstSeg.indexOf('=');
          if (eqPos > 0) {
            const cName = firstSeg.slice(0, eqPos).trim();
            const cVal = firstSeg.slice(eqPos + 1).trim();
            if (cName.length > 0) {
              this.cookieJar.set(cName, cVal);
            }
          }
        }
      }
    }
  }

  async rsaEncryptPassword(plain: string): Promise<string> {
    const pubDer = Integrity.base64Decode(RSA_PUB_B64);
    const keyGen = cryptoFramework.createAsyKeyGenerator('RSA1024');
    const pubBlob: cryptoFramework.DataBlob = { data: pubDer };
    const keyPair = await keyGen.convertKey(pubBlob, null);
    const cipher = cryptoFramework.createCipher('RSA1024|PKCS1');
    await cipher.init(cryptoFramework.CryptoMode.ENCRYPT_MODE, keyPair.pubKey, null);
    const inputBlob: cryptoFramework.DataBlob = { data: Integrity.utf8ToBytes(plain) };
    const encrypted = await cipher.doFinal(inputBlob);
    return Integrity.base64Encode(encrypted.data);
  }

  async fetchCaptchaBase64(): Promise<string> {
    const client = http.createHttp();
    try {
      const reqHeaders: Record<string, string> = {
        'User-Agent': 'Mozilla/5.0'
      };
      const ck = this.buildCookieHeader();
      if (ck.length > 0) {
        reqHeaders['Cookie'] = ck;
      }
      const resp = await client.request(`${BASE_URL}?act=seccode&op=makecode&t=${Date.now()}`, {
        method: http.RequestMethod.GET,
        expectDataType: http.HttpDataType.ARRAY_BUFFER,
        connectTimeout: 15000,
        readTimeout: 20000,
        header: reqHeaders
      });
      this.captureSetCookie(resp.header as Record<string, Object>);
      if (resp.responseCode < 200 || resp.responseCode >= 300) {
        throw new Error(`获取验证码失败（HTTP ${resp.responseCode}）`);
      }
      const buf = resp.result as ArrayBuffer;
      const bytes = new Uint8Array(buf);
      const mime = Integrity.sniffImageMime(bytes);
      if (!mime) {
        throw new Error('验证码响应不是有效的图片');
      }
      return `data:${mime};base64,${Integrity.base64Encode(bytes)}`;
    } finally {
      client.destroy();
    }
  }

  private async postForm(url: string, fields: Record<string, string>): Promise<Record<string, Object>> {
    const client = http.createHttp();
    try {
      const encodedParts: string[] = [];
      const fKeys = Object.keys(fields);
      for (let i = 0; i < fKeys.length; i++) {
        const k = fKeys[i];
        encodedParts.push(`${encodeURIComponent(k)}=${encodeURIComponent(fields[k])}`);
      }
      const reqHeaders: Record<string, string> = {
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
        'User-Agent': 'Mozilla/5.0'
      };
      const ck = this.buildCookieHeader();
      if (ck.length > 0) {
        reqHeaders['Cookie'] = ck;
      }
      const resp = await client.request(url, {
        method: http.RequestMethod.POST,
        expectDataType: http.HttpDataType.STRING,
        extraData: encodedParts.join('&'),
        connectTimeout: 15000,
        readTimeout: 35000,
        header: reqHeaders
      });
      this.captureSetCookie(resp.header as Record<string, Object>);
      if (resp.responseCode < 200 || resp.responseCode >= 300) {
        throw new Error(`平台请求失败（HTTP ${resp.responseCode}）`);
      }
      const txt = String(resp.result || '').trim();
      const obj = JSON.parse(txt) as Record<string, Object>;
      const code = Number(obj['code'] ?? -1);
      if (code !== 200) {
        const datas = obj['datas'] as Record<string, Object> | undefined;
        const errMsg = datas && typeof datas['error'] === 'string' ? String(datas['error']) : `请求异常（code=${code}）`;
        throw new Error(errMsg);
      }
      return obj;
    } finally {
      client.destroy();
    }
  }

  async login(schoolCode: string, username: string, password: string, captcha: string): Promise<string> {
    const schoolResp = await this.postForm(`${BASE_URL}?act=login&op=getschoolData`, {
      'number': schoolCode.trim()
    });
    const schoolDatas = schoolResp['datas'] as Record<string, Object>;
    const schoolId = String(schoolDatas['ID'] ?? '');
    if (schoolId.length === 0) {
      throw new Error('未查询到该学校代码');
    }
    const encPw = await this.rsaEncryptPassword(password);
    const loginResp = await this.postForm(`${BASE_URL}?act=login`, {
      'username': username.trim(),
      'password': encPw,
      'schoolid': schoolId,
      'captcha': captcha.trim(),
      'client': 'web'
    });
    const datas = loginResp['datas'] as Record<string, Object>;
    if (typeof datas['error'] === 'string') {
      throw new Error(String(datas['error']));
    }
    const key = String(datas['key'] ?? '');
    if (key.length === 0) {
      throw new Error('登录未返回有效会话令牌');
    }
    this.authKey = key;
    return key;
  }

  private decodeRichField(raw: string): string {
    const compact = raw.replace(/\s+/g, '');
    if (compact.length === 0) {
      return '';
    }
    const gz = Integrity.base64Decode(compact);
    if (gz.length === 0) {
      return '';
    }
    const plain = FormatConverter.gunzipBytes(gz);
    return Integrity.bytesToUtf8(plain);
  }

  async getPracticeList(): Promise<PracticeItem[]> {
    const resp = await this.postForm(`${BASE_URL}?act=studentpracticeapi&op=getPractiseCourseList`, {
      'key': this.authKey
    });
    const list = (resp['datas'] as Record<string, Object>[]) || [];
    const out: PracticeItem[] = [];
    for (let i = 0; i < list.length; i++) {
      const it = list[i];
      const rawCount = String(it['questioncount'] ?? it['studentpractisequestioncount'] ?? '').trim();
      const cnt = /^\d+$/.test(rawCount) ? Number(rawCount) : 0;
      out.push(
        new PracticeItem(
          Number(it['id'] ?? it['ID'] ?? i + 1),
          String(it['courseid'] ?? it['courseId'] ?? '0'),
          String(it['practiseid'] ?? it['practiseId'] ?? ''),
          String(it['teacherid'] ?? it['teacherId'] ?? ''),
          String(it['lessonname'] ?? it['lessonName'] ?? '课程练习'),
          String(it['practicename'] ?? it['practiceName'] ?? '练习'),
          String(it['teachernumber'] ?? it['teachername'] ?? ''),
          String(it['finishtime'] ?? ''),
          cnt
        )
      );
    }
    return out;
  }

  async getChapterAndQuestionTypes(practice: PracticeItem): Promise<[ChapterItem[], QuestionTypeItem[]]> {
    try {
      const resp = await this.postForm(`${BASE_URL}?act=studentpracticeapi&op=getChapterListAndQuestionTypeList`, {
        'key': this.authKey,
        'courseid': practice.courseId,
        'practiseid': practice.practiseId
      });
      const datas = (resp['datas'] as Record<string, Object>) || {};
      const chRaw = (datas['chapterList'] as Record<string, Object>[]) || [];
      const qtRaw = (datas['questionTypeList'] as Record<string, Object>[]) || [];
      const chapters = chRaw.map((c: Record<string, Object>): ChapterItem =>
        new ChapterItem(String(c['id'] ?? ''), String(c['courseid'] ?? ''), String(c['name'] ?? ''))
      );
      const qtypes = qtRaw.map((qt: Record<string, Object>): QuestionTypeItem =>
        new QuestionTypeItem(String(qt['questiontypeid'] ?? ''), String(qt['id'] ?? ''), String(qt['cname'] ?? ''))
      );
      return [chapters, qtypes];
    } catch (_e) {
      return [[], []];
    }
  }

  async queryPracticeQuestions(
    practice: PracticeItem,
    chapters: ChapterItem[] = [],
    qtypes: QuestionTypeItem[] = [],
    practicedOnly: boolean = false
  ): Promise<QuestionItem[]> {
    const catPair = await this.getChapterAndQuestionTypes(practice);
    const chapterMap = new Map<string, string>();
    const chapterOrder = new Map<string, number>();
    for (let i = 0; i < catPair[0].length; i++) {
      const ch = catPair[0][i];
      chapterMap.set(ch.id, ch.name);
      chapterOrder.set(ch.id, i);
    }
    const typeMap = new Map<string, string>();
    const typeOrder = new Map<string, number>();
    for (let i = 0; i < catPair[1].length; i++) {
      const qt = catPair[1][i];
      const key = qt.questionTypeId || qt.id;
      typeMap.set(key, qt.name);
      typeOrder.set(key, i);
    }

    const fetchPage = async (pageIdx: number, pt: number, idParam: string): Promise<[Record<string, Object>[], string[], number]> => {
      const form: Record<string, string> = {
        'key': this.authKey,
        'courseid': practice.courseId,
        'practiseid': practice.practiseId,
        'studentpractiseid': String(practice.id),
        'teacherid': practice.teacherId,
        'pagecount': '100',
        'pageindex': String(pageIdx),
        'practisetype': String(pt),
        'statenum': '0',
        'id': idParam,
        'list': 'true',
        'studentpractisequestioncount': String(practice.questionCount || 0)
      };
      if (chapters.length > 0) {
        form['chapterid'] = chapters.map((c: ChapterItem): string => c.id).join(',');
      }
      if (qtypes.length > 0) {
        form['questiontypeid'] = qtypes.map((qt: QuestionTypeItem): string => qt.questionTypeId || qt.id).join(',');
      }
      const resp = await this.postForm(`${BASE_URL}?act=studentpracticeapi&op=getStudentPractiseQuestionList`, form);
      const datas = (resp['datas'] as Record<string, Object>) || {};
      const qArr = (datas['questionlist'] as Record<string, Object>[]) || [];
      const spArrRaw = (datas['split'] as Object[]) || [];
      const split = spArrRaw.map((x: Object): string => String(x || ''));
      const rawCnt = String(datas['questioncount'] ?? '').trim();
      const repCnt = /^\d+$/.test(rawCnt) ? Number(rawCnt) : -1;
      return [qArr, split, repCnt];
    };

    const pTypes = practicedOnly ? [1] : [0, 1];
    const rawAll: Record<string, Object>[] = [];
    const seenIds = new Set<string>();
    let observedReported = -1;

    for (let ti = 0; ti < pTypes.length; ti++) {
      const pt = pTypes[ti];
      const first = await fetchPage(1, pt, '');
      const firstRaw = first[0];
      const split = first[1];
      const repCnt = first[2];
      if (repCnt > 0 && observedReported < 0) {
        observedReported = repCnt;
      }
      if (firstRaw.length === 0 && split.length === 0) {
        continue;
      }
      const bucket: Record<string, Object>[] = firstRaw.slice();
      for (let pi = 1; pi < split.length; pi++) {
        const cursor = split[pi];
        if (!cursor) {
          throw new Error(`第 ${pi + 1} 页游标无效`);
        }
        const pg = await fetchPage(pi + 1, pt, cursor);
        if (pg[0].length === 0) {
          throw new Error(`第 ${pi + 1} 页为空，无法确认完整`);
        }
        for (let k = 0; k < pg[0].length; k++) {
          bucket.push(pg[0][k]);
        }
      }
      for (let k = 0; k < bucket.length; k++) {
        const qid = String(bucket[k]['questionid'] ?? '').trim();
        if (qid.length === 0 || seenIds.has(qid)) {
          throw new Error(`题目 ID 缺失或重复：${qid}`);
        }
        seenIds.add(qid);
        rawAll.push(bucket[k]);
      }
    }

    if (!practicedOnly) {
      if (observedReported > 0 && rawAll.length < observedReported) {
        throw new Error(`练习「${practice.practiceName}」题数不完整（接口报告 ${observedReported}，实得 ${rawAll.length}）`);
      }
      if (chapters.length === 0 && qtypes.length === 0 && practice.questionCount > 0 && rawAll.length < practice.questionCount) {
        throw new Error(`练习「${practice.practiceName}」总题数不完整（平台报告 ${practice.questionCount}，实得 ${rawAll.length}）`);
      }
    }

    rawAll.sort((a: Record<string, Object>, b: Record<string, Object>): number => {
      const ca = chapterOrder.get(String(a['chapterid'] ?? '')) ?? chapterOrder.size;
      const cb = chapterOrder.get(String(b['chapterid'] ?? '')) ?? chapterOrder.size;
      if (ca !== cb) return ca - cb;
      const ta = typeOrder.get(String(a['questiontypeid'] ?? '')) ?? typeOrder.size;
      const tb = typeOrder.get(String(b['questiontypeid'] ?? '')) ?? typeOrder.size;
      return ta - tb;
    });

    const out: QuestionItem[] = [];
    for (let i = 0; i < rawAll.length; i++) {
      const r = rawAll[i];
      const qid = String(r['questionid'] ?? `${practice.practiseId}:${i + 1}`).trim();
      const qtId = String(r['questiontypeid'] ?? '').trim();
      const qtype = typeMap.get(qtId) ?? (String(r['questiontypename'] ?? '未分类题型').trim() || '未分类题型');
      const choice = Integrity.isChoiceQuestion(qtype);
      const stem = Integrity.sanitizeRichHtml(this.decodeRichField(String(r['subjecthtml_svg'] ?? '')));
      const rawAnsHtml = Integrity.sanitizeRichHtml(this.decodeRichField(String(r['answerhtml_svg'] ?? '')));
      const ansHtml = Integrity.hasVisibleRichContent(rawAnsHtml) ? rawAnsHtml : '';
      const rawAnaHtml = Integrity.sanitizeRichHtml(this.decodeRichField(String(r['analysishtml_svg'] ?? '')));
      const anaHtml = Integrity.hasVisibleRichContent(rawAnaHtml) ? rawAnaHtml : '';

      const optsRaw = (r['options'] as Record<string, Object>[]) || [];
      let opts: QuestionOption[] = [];
      let hasOptions = Array.isArray(r['options']);
      for (let k = 0; k < optsRaw.length; k++) {
        const o = optsRaw[k];
        const svgHtml = this.decodeRichField(String(o['questionoptionhtml_svg'] ?? ''));
        const optHtml = Integrity.sanitizeRichHtml(svgHtml.length > 0 ? svgHtml : String(o['questionoptionhtml'] ?? o['content'] ?? ''));
        const isTrueStr = String(o['istrue'] ?? '0').trim().toLowerCase();
        const isTrue = isTrueStr === '1' || isTrueStr === 'true' || isTrueStr === 'yes';
        opts.push(new QuestionOption(isTrue, optHtml));
      }

      const rawAnsStr = String(r['answer'] ?? r['rightanswer'] ?? r['correctanswer'] ?? '').trim();
      let derived = '';
      if (choice && opts.length > 0) {
        const letters: string[] = [];
        for (let oi = 0; oi < opts.length; oi++) {
          if (opts[oi].isTrue) {
            letters.push(String.fromCharCode(65 + oi));
          }
        }
        derived = letters.join('、');
      } else if (!choice && opts.length > 0) {
        const trueOpts = opts.filter((o: QuestionOption): boolean => o.isTrue);
        if (trueOpts.length === 1) {
          derived = trueOpts[0].html;
        } else if (trueOpts.length > 1) {
          derived = '<div>' + trueOpts.map((o: QuestionOption): string => `<div>${o.html}</div>`).join('') + '</div>';
        } else if (ansHtml.length === 0 && rawAnsStr.length === 0) {
          derived = opts.length === 1
            ? opts[0].html
            : '<div>' + opts.map((o: QuestionOption, idx: number): string => `<div><strong>（空 ${idx + 1}）</strong>${o.html}</div>`).join('') + '</div>';
          opts = [];
          hasOptions = false;
        }
      }
      const answer = ansHtml || rawAnsStr || derived || '（平台未提供参考答案）';
      const chapId = String(r['chapterid'] ?? '').trim();
      const chapName = chapId.length > 0 && chapId !== '0' ? (chapterMap.get(chapId) ?? '未分类章节') : '未分类章节';
      out.push(
        new QuestionItem(
          `${practice.id}:${qid}`,
          qtype,
          stem,
          answer,
          hasOptions,
          opts,
          practice.lessonName || practice.practiceName || '未分类学科',
          chapName,
          anaHtml,
          choice
        )
      );
    }
    Integrity.validateQuestions(out);
    return out;
  }
}
