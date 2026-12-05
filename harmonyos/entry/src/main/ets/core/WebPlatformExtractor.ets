/**
 * 知卷 · AI 备考工坊 — HarmonyOS NEXT ArkWeb 全平台题库提取与 TrueType cmap 解析器
 * 支持：超星学习通、雨课堂（含 PPT slides 嵌题）、智慧树、中国大学MOOC（含 Shadow DOM）
 */
import { Integrity } from './Integrity';
import { PlatformPreset, QuestionItem, QuestionOption } from './Models';
import { ParseBankResult } from './FormatConverter';

export class WebPlatformExtractor {
  static readonly PLATFORM_PRESETS: PlatformPreset[] = [
    new PlatformPreset('chaoxing', '超星学习通', 'https://i.chaoxing.com'),
    new PlatformPreset('yuketang', '雨课堂', 'https://www.yuketang.cn/web'),
    new PlatformPreset('zhihuishu', '智慧树', 'https://www.zhihuishu.com/'),
    new PlatformPreset('icourse163', '中国大学MOOC', 'https://www.icourse163.org/'),
    new PlatformPreset('yuketang_cj', '长江雨课堂', 'https://changjiang.yuketang.cn/web'),
    new PlatformPreset('yuketang_ht', '荷塘雨课堂', 'https://hetang.yuketang.cn/web'),
    new PlatformPreset('yuketang_hh', '黄河雨课堂', 'https://huanghe.yuketang.cn/web')
  ];

  static readonly DESKTOP_UA: string =
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';

  static readonly XHR_INTERCEPT_JS: string = `(function(){
    if(window.__cctrHooked)return;window.__cctrHooked=true;window.__cctrApiPayloads=window.__cctrApiPayloads||[];
    function push(u,d){try{if(!d||typeof d!=='object')return;if(!/get_exercise_list|problem|exam|homework|quiz|work|paper|question|presentation/i.test(String(u||'')))return;window.__cctrApiPayloads.push({url:String(u||''),ts:Date.now(),data:d});if(window.__cctrApiPayloads.length>30)window.__cctrApiPayloads.shift();}catch(e){}}
    const of=window.fetch;if(typeof of==='function'){window.fetch=async function(...a){const r=await of.apply(this,a);try{const u=(a[0]&&a[0].url)?a[0].url:String(a[0]||'');r.clone().json().then(d=>push(u,d)).catch(()=>{});}catch(e){}return r;};}
    const oo=XMLHttpRequest.prototype.open,os=XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open=function(m,u){this.__cctrUrl=String(u||'');return oo.apply(this,arguments);};
    XMLHttpRequest.prototype.send=function(){this.addEventListener('load',function(){try{const t=this.responseType===''||this.responseType==='text'?this.responseText:'';if(t&&t.trim().startsWith('{'))push(this.__cctrUrl,JSON.parse(t));}catch(e){}});return os.apply(this,arguments);};
  })();`;

  static readonly DETECT_PAGE_STATUS_JS: string = `(function(){
    let c=0;try{for(const p of(window.__cctrApiPayloads||[])){const dt=(p.data&&p.data.data)?p.data.data:p.data;if(dt&&Array.isArray(dt.problems))c=Math.max(c,dt.problems.length);}
    c=Math.max(c,document.querySelectorAll('.TiMu,.questionLi,.singleQuestion,.subject-item,.problem-item,.question-item,.exam_item,.u-questionItem').length);}catch(e){}
    return JSON.stringify({count:c,title:(document.title||'').trim()});
  })();`;

  static readonly EXTRACT_QUESTIONS_JS: string = `(function(){
    function qDeep(root,sel){const out=[];try{root.querySelectorAll(sel).forEach(e=>out.push(e));const w=(root.ownerDocument||root).createTreeWalker(root,1);let n=w.currentNode;while(n){if(n.shadowRoot)qDeep(n.shadowRoot,sel).forEach(e=>out.push(e));n=w.nextNode();}}catch(e){}return out;}
    function clean(n,b){if(!n)return '';const c=n.cloneNode(true);c.querySelectorAll('script,style,iframe,button,input').forEach(x=>x.remove());c.querySelectorAll('img').forEach(im=>{const s=im.getAttribute('src')||im.getAttribute('data-original')||'';if(s&&!/^data:/i.test(s)){try{im.setAttribute('src',new URL(s,b).href);}catch(e){}}});return c.innerHTML.trim();}
    const wins=[window];try{for(let i=0;i<window.frames.length;i++){try{void window.frames[i].document.title;wins.push(window.frames[i]);}catch(e){}}}catch(e){}
    const host=(location.hostname||'').toLowerCase();
    const platform=/chaoxing|xuexitong/.test(host)?'超星学习通':(/yuketang|xuetangx/.test(host)?'雨课堂':(/zhihuishu/.test(host)?'智慧树':(/icourse163/.test(host)?'中国大学MOOC':'网页捕获')));
    let pageTitle=(document.title||'').replace(/\\s*[-–|].*$/,'').trim();
    const items=[];
    for(const w of wins){
      let doc;try{doc=w.document;}catch(e){continue;}
      const base=doc.location?doc.location.href:location.href;
      const pays=w.__cctrApiPayloads||[];let hit=false;
      for(let pi=pays.length-1;pi>=0;pi--){
        const dt=(pays[pi].data&&pays[pi].data.data)?pays[pi].data.data:pays[pi].data;if(!dt)continue;
        let probs=Array.isArray(dt.problems)?dt.problems:[];
        if(!probs.length&&Array.isArray(dt.slides))probs=dt.slides.filter(s=>s&&s.problem).map(s=>s.problem);
        if(!probs.length)continue;
        if(dt.name||dt.title)pageTitle=String(dt.name||dt.title);
        for(const pr of probs){
          const stem=String(pr.Body||pr.body||pr.question||'').trim();if(!stem)continue;
          const opts=(pr.Options||pr.options||[]).map(o=>({isTrue:!!(o&&(o.isCorrect||o.is_true)),html:String(typeof o==='string'?o:(o.value||o.text||''))})).filter(o=>o.html);
          let ans=pr.Answer??pr.answer??'';if(Array.isArray(ans))ans=ans.join('');
          items.push({id:String(pr.ProblemID||('ykt:'+(items.length+1))),questionType:String(pr.TypeText||(opts.length?'选择题':'简答题')),stemHtml:stem,options:opts,answerHtml:String(ans),analysisHtml:String(pr.Remark||''),chapterName:pageTitle});
        }
        hit=true;break;
      }
      if(hit)continue;
      const nodes=qDeep(doc,'.TiMu,.questionLi,.singleQuestion,.u-questionItem,.exam_item,.subject-item,.problem-item,.question-item');
      const top=nodes.filter(el=>!nodes.some(o=>o!==el&&o.contains(el)));
      top.forEach((el,idx)=>{
        const st=clean(el.querySelector('.Zy_TItle,.mark_name,.j-qbody,.subject_describe,.item-body,.problem-body,.stem,.title')||el,base);
        if(!st)return;
        const opts=[];el.querySelectorAll('ul.mark_letter li,.Zy_ulTop li,.choices li,.nodeLab,.item-option,.option-item').forEach(o=>{const h=clean(o,base);if(h)opts.push({isTrue:/correct|right|checked/i.test(o.className||''),html:h});});
        const ans=clean(el.querySelector('.rightAnswerContent,.colorGreen,.j-ans,.correct-answer,.answer'),base);
        const ana=clean(el.querySelector('.analysisInfo,.mark_jx,.analysis,.remark'),base);
        items.push({id:'dom:'+(idx+1),questionType:opts.length?'选择题':'问答题',stemHtml:st,options:opts,answerHtml:ans,analysisHtml:ana,chapterName:pageTitle||platform});
      });
    }
    return JSON.stringify({ok:items.length>0,error:items.length>0?'':'未在当前页检测到题目，请先进入具体作业或试卷详情页',title:pageTitle||(platform+'题库'),sourceLabel:platform,items:items});
  })();`;

  static parseTtfCmapCodepoints(ttfBytes: Uint8Array): number[] {
    if (ttfBytes.length < 12) {
      return [];
    }
    const dv = new DataView(ttfBytes.buffer, ttfBytes.byteOffset, ttfBytes.byteLength);
    const numTables = dv.getUint16(4, false);
    let cmapOff = -1;
    for (let i = 0; i < numTables; i++) {
      const rec = 12 + i * 16;
      if (rec + 16 > dv.byteLength) {
        break;
      }
      const tag = String.fromCharCode(dv.getUint8(rec), dv.getUint8(rec + 1), dv.getUint8(rec + 2), dv.getUint8(rec + 3));
      if (tag === 'cmap') {
        cmapOff = dv.getUint32(rec + 8, false);
        break;
      }
    }
    if (cmapOff < 0 || cmapOff + 4 > dv.byteLength) {
      return [];
    }
    const out = new Set<number>();
    const numSub = dv.getUint16(cmapOff + 2, false);
    for (let i = 0; i < numSub; i++) {
      const sRec = cmapOff + 4 + i * 8;
      if (sRec + 8 > dv.byteLength) {
        break;
      }
      const subOff = cmapOff + dv.getUint32(sRec + 4, false);
      if (subOff + 14 > dv.byteLength) {
        continue;
      }
      const fmt = dv.getUint16(subOff, false);
      if (fmt === 4) {
        const segCount = dv.getUint16(subOff + 6, false) >> 1;
        const endStart = subOff + 14;
        const startStart = endStart + segCount * 2 + 2;
        if (startStart + segCount * 2 > dv.byteLength) {
          continue;
        }
        for (let s = 0; s < segCount; s++) {
          const endC = dv.getUint16(endStart + s * 2, false);
          const startC = dv.getUint16(startStart + s * 2, false);
          if (startC === 0xffff && endC === 0xffff) {
            continue;
          }
          const lim = Math.min(endC, startC + 12000);
          for (let cp = startC; cp <= lim; cp++) {
            if (cp > 0x20 && cp !== 0xffff) {
              out.add(cp);
            }
          }
        }
      }
    }
    return Array.from(out);
  }

  static parseCapturedPayload(rawJson: string): ParseBankResult {
    let trimmed = rawJson.trim();
    if (trimmed.startsWith('"') && trimmed.endsWith('"')) {
      trimmed = JSON.parse(trimmed) as string;
    }
    const payload = JSON.parse(trimmed) as Record<string, Object>;
    if (!Boolean(payload['ok'])) {
      throw new Error(String(payload['error'] || '当前页面未检测到题目'));
    }
    const title = String(payload['title'] || '网页捕获题库').trim();
    const sourceLabel = String(payload['sourceLabel'] || '网页捕获').trim();
    const rawItems = (payload['items'] as Record<string, Object>[]) || [];
    const questions: QuestionItem[] = [];

    for (let i = 0; i < rawItems.length; i++) {
      const it = rawItems[i];
      const stem = Integrity.sanitizeRichHtml(String(it['stemHtml'] || ''));
      if (Integrity.htmlToPlainText(stem).length === 0) {
        continue;
      }
      const rawOpts = (it['options'] as Record<string, Object>[]) || [];
      const opts: QuestionOption[] = [];
      for (let k = 0; k < rawOpts.length; k++) {
        const oh = String(rawOpts[k]['html'] || '').replace(/^\s*[A-H][.、．)）:：]\s*/i, '');
        const cleanOpt = Integrity.sanitizeRichHtml(oh);
        if (cleanOpt.length > 0) {
          opts.push(new QuestionOption(Boolean(rawOpts[k]['isTrue']), cleanOpt));
        }
      }
      let ans = Integrity.sanitizeRichHtml(String(it['answerHtml'] || ''));
      if (ans.length === 0 && opts.some((o: QuestionOption): boolean => o.isTrue)) {
        ans = opts
          .map((o: QuestionOption, idx: number): string => (o.isTrue ? String.fromCharCode(65 + idx) : ''))
          .filter((x: string): boolean => x.length > 0)
          .join('');
      }
      if (ans.length === 0) {
        ans = '略（原页面未显示答案）';
      }
      const ana = Integrity.sanitizeRichHtml(String(it['analysisHtml'] || ''));
      const qtype = String(it['questionType'] || (opts.length > 0 ? '选择题' : '简答题'));
      const chap = String(it['chapterName'] || title);
      questions.push(
        new QuestionItem(
          String(it['id'] || `web:${i + 1}`),
          qtype,
          stem,
          ans,
          opts.length > 0,
          opts,
          sourceLabel,
          chap,
          ana,
          opts.length > 0 || Integrity.isChoiceQuestion(qtype)
        )
      );
    }
    Integrity.validateQuestions(questions);
    return new ParseBankResult(title, questions);
  }
}
