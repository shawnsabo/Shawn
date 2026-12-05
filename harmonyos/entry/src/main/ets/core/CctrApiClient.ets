/**
 * 知卷 · AI 备考工坊 — HarmonyOS NEXT 融智云考原生网络与 RSA1024|PKCS1 加解密客户端
 * 采用鸿蒙原生 @kit.NetworkKit 与 @kit.CryptoArchitectureKit 实现。
 */
import { http } from '@kit.NetworkKit';
import { cryptoFramework } from '@kit.CryptoArchitectureKit';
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
      const buf = resp.result as ArrayBuffer;
      const bytes = new Uint8Array(buf);
      if (bytes.length < 32) {
        throw new Error('验证码响应无效');
      }
      const mime = bytes[0] === 0x89 && bytes[1] === 0x50 ? 'image/png' : 'image/jpeg';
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
      const txt = String(resp.result || '').trim();
      const obj = JSON.parse(txt) as Record<string, Object>;
      if (Number(obj['code'] ?? 200) !== 200 && obj['datas'] && typeof (obj['datas'] as Record<string, Object>)['error'] === 'string') {
        throw new Error(String((obj['datas'] as Record<string, Object>)['error']));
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
      'school': schoolId,
      'captcha': captcha.trim(),
      'client': 'wap'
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

  async getPracticeList(): Promise<PracticeItem[]> {
    const resp = await this.postForm(`${BASE_URL}?act=student_practise&op=getPractiseList`, {
      'key': this.authKey,
      'curpage': '1',
      'page': '200'
    });
    const datas = resp['datas'] as Record<string, Object>;
    const list = (datas['list'] as Record<string, Object>[]) || [];
    const out: PracticeItem[] = [];
    for (let i = 0; i < list.length; i++) {
      const it = list[i];
      out.push(
        new PracticeItem(
          Number(it['ID'] ?? i + 1),
          String(it['courseid'] ?? ''),
          String(it['practiseid'] ?? it['ID'] ?? ''),
          String(it['teacherid'] ?? ''),
          String(it['lesson_name'] ?? '课程练习'),
          String(it['name'] ?? it['practise_name'] ?? '练习'),
          String(it['teacher_name'] ?? ''),
          String(it['finishtime'] ?? ''),
          Number(it['count'] ?? 0)
        )
      );
    }
    return out;
  }

  async queryPracticeQuestions(
    practice: PracticeItem,
    chapters: ChapterItem[] = [],
    qtypes: QuestionTypeItem[] = [],
    practicedOnly: boolean = false
  ): Promise<QuestionItem[]> {
    const pageSize = 50;
    let curPage = 1;
    let expectedTotal = -1;
    const all: QuestionItem[] = [];

    while (curPage <= 100) {
      const form: Record<string, string> = {
        'key': this.authKey,
        'courseid': practice.courseId,
        'practiseid': practice.practiseId,
        'curpage': String(curPage),
        'page': String(pageSize),
        'is_practise': practicedOnly ? '1' : '0'
      };
      if (chapters.length === 1) {
        form['chapter_id'] = chapters[0].id;
      }
      if (qtypes.length === 1) {
        form['question_type_id'] = qtypes[0].questionTypeId || qtypes[0].id;
      }
      const resp = await this.postForm(`${BASE_URL}?act=student_practise&op=getQuestionList`, form);
      const datas = resp['datas'] as Record<string, Object>;
      if (expectedTotal < 0 && datas['count'] !== undefined) {
        expectedTotal = Number(datas['count']);
      }
      const list = (datas['list'] as Record<string, Object>[]) || [];
      if (list.length === 0) {
        break;
      }
      for (let i = 0; i < list.length; i++) {
        const r = list[i];
        const qtype = String(r['question_type_name'] ?? r['type_name'] ?? '单选题');
        const stemRaw = String(r['subject'] ?? r['title'] ?? '');
        const ansRaw = String(r['answer'] ?? '');
        const anaRaw = String(r['analysis'] ?? '');
        const optsRaw = (r['options'] as Record<string, Object>[]) || [];
        const opts: QuestionOption[] = [];
        for (let k = 0; k < optsRaw.length; k++) {
          const o = optsRaw[k];
          opts.push(
            new QuestionOption(
              String(o['is_true'] ?? '0') === '1' || Boolean(o['isTrue']),
              Integrity.sanitizeRichHtml(String(o['option_content'] ?? o['html'] ?? ''))
            )
          );
        }
        all.push(
          new QuestionItem(
            String(r['ID'] ?? `${practice.practiseId}:${all.length + 1}`),
            qtype,
            Integrity.sanitizeRichHtml(stemRaw),
            ansRaw || '略',
            opts.length > 0,
            opts,
            practice.lessonName,
            String(r['chapter_name'] ?? practice.practiceName),
            Integrity.sanitizeRichHtml(anaRaw),
            opts.length > 0 || Integrity.isChoiceQuestion(qtype)
          )
        );
      }
      if (!Boolean(resp['hasmore']) || list.length < pageSize) {
        break;
      }
      curPage++;
    }
    if (expectedTotal > 0 && all.length < expectedTotal) {
      throw new Error(`分页拉取数量不完整（期望 ${expectedTotal} 题，实得 ${all.length} 题）`);
    }
    Integrity.validateQuestions(all);
    return all;
  }
}
