/**
 * 知卷 · AI 备考工坊 — HarmonyOS NEXT 局域网内置 AI (llama-server / Ollama) 与云端多模态客户端
 */
import { http } from '@kit.NetworkKit';
import { AiKnowledgeEngine } from './AiKnowledgeEngine';
import { Integrity } from './Integrity';
import { AiConfig, AiScenarioSpec, KnowledgeTopic, NoteItem, QuestionItem, QuestionOption } from './Models';

export class AiRemoteClient {
  static async chatCompletion(config: AiConfig, promptText: string, imageDataUri: string = '', jsonMode: boolean = false): Promise<string> {
    const base = config.baseUrl.trim().replace(/\/+$/, '');
    if (!base.startsWith('http://') && !base.startsWith('https://')) {
      throw new Error('请填写合法的 http/https AI 接口地址');
    }
    const endpoint = base.endsWith('/chat/completions')
      ? base
      : (base.endsWith('/v1') || base.includes('/api/v3') ? `${base}/chat/completions` : `${base}/v1/chat/completions`);

    let contentJson = JSON.stringify(promptText);
    if (imageDataUri.length > 0) {
      contentJson = `[{"type":"text","text":${JSON.stringify(promptText)}},{"type":"image_url","image_url":{"url":${JSON.stringify(imageDataUri)}}}]`;
    }
    const fmtPart = jsonMode && imageDataUri.length === 0 ? `,"response_format":{"type":"json_object"}` : '';
    const bodyStr = `{"model":${JSON.stringify(config.modelName || 'qwen3_1.7b')},"temperature":0.2,"messages":[{"role":"user","content":${contentJson}}]${fmtPart}}`;

    const headers: Record<string, string> = {
      'Content-Type': 'application/json; charset=UTF-8'
    };
    if (config.apiKey.trim().length > 0) {
      headers['Authorization'] = `Bearer ${config.apiKey.trim()}`;
    }

    const client = http.createHttp();
    try {
      const resp = await client.request(endpoint, {
        method: http.RequestMethod.POST,
        expectDataType: http.HttpDataType.STRING,
        extraData: bodyStr,
        connectTimeout: 20000,
        readTimeout: 95000,
        header: headers
      });
      if (resp.responseCode >= 400) {
        if (jsonMode && (resp.responseCode === 400 || resp.responseCode === 422)) {
          return await AiRemoteClient.chatCompletion(config, promptText, imageDataUri, false);
        }
        throw new Error(`AI 服务响应异常 (HTTP ${resp.responseCode})`);
      }
      const parsed = JSON.parse(String(resp.result || '{}')) as Record<string, Object>;
      const choices = (parsed['choices'] as Record<string, Object>[]) || [];
      if (choices.length === 0) {
        return '';
      }
      const msg = choices[0]['message'] as Record<string, Object>;
      const rawContent = String(msg ? (msg['content'] ?? '') : '');
      return rawContent.replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
    } finally {
      client.destroy();
    }
  }

  static async analyzeNote(note: NoteItem, config: AiConfig): Promise<NoteItem> {
    const prompt = note.sourceType === 'image'
      ? '请完整识别这张课堂黑板/课件图片中的文字、数学公式与核心考点，严格只输出 JSON：{"suggested_topic":"所属考点","ocr_summary":"清晰分点摘要","formulas":["核心公式1"]}'
      : `请提炼以下课堂资料的核心考点、分点摘要与公式，严格只输出 JSON：{"suggested_topic":"所属考点","ocr_summary":"分点摘要","formulas":["公式1"]}\n\n${note.rawText.slice(0, 3000)}`;
    const raw = await AiRemoteClient.chatCompletion(config, prompt, note.imageDataUri, note.sourceType !== 'image');
    const repaired = AiKnowledgeEngine.repairLlmJsonString(raw);
    try {
      const obj = JSON.parse(repaired) as Record<string, Object>;
      const fsRaw = (obj['formulas'] as Object[]) || [];
      const fs = fsRaw.map((x: Object): string => String(x));
      return new NoteItem(
        note.id,
        note.title,
        note.sourceType,
        note.rawText,
        note.imageDataUri,
        AiKnowledgeEngine.prettifyMathText(String(obj['ocr_summary'] || raw).trim()),
        AiKnowledgeEngine.dedupeMathFormulas(note.formulas.concat(fs), 8),
        note.keyPoints,
        String(obj['suggested_topic'] || note.suggestedTopic).trim()
      );
    } catch (_e) {
      return new NoteItem(
        note.id,
        note.title,
        note.sourceType,
        note.rawText,
        note.imageDataUri,
        AiKnowledgeEngine.prettifyMathText(raw.slice(0, 1000)),
        note.formulas,
        note.keyPoints,
        note.suggestedTopic
      );
    }
  }

  static async aiFuseTopics(
    questions: QuestionItem[],
    notes: NoteItem[],
    config: AiConfig,
    scenario: AiScenarioSpec
  ): Promise<KnowledgeTopic[]> {
    const baseTopics = AiKnowledgeEngine.offlineClassifyAndFuse(questions, notes);
    const qMap = new Map<string, QuestionItem>();
    for (let i = 0; i < questions.length; i++) {
      qMap.set(questions[i].id, questions[i]);
    }
    const out: KnowledgeTopic[] = [];
    for (let i = 0; i < baseTopics.length; i++) {
      const tp = baseTopics[i];
      const samples = tp.questionIds.slice(0, 6)
        .map((qid: string): string => {
          const q = qMap.get(qid);
          return q ? `- [${q.questionType}] ${Integrity.htmlToPlainText(q.subjectHtml).slice(0, 110)} [答:${Integrity.htmlToPlainText(q.answer).slice(0, 45)}]` : '';
        })
        .filter((x: string): boolean => x.length > 0)
        .join('\n');
      const prompt = `${scenario.role}（模式：${scenario.badge}）。\n请围绕当前唯一考点《${tp.name}》撰写精讲，严禁混入其他章节概念，严格保持最小/最大与不等号方向一致！${scenario.instruction}\n严格只输出 JSON：{"summary_md":"- **核心原理**：...\\n- **解题抓手**：...\\n- **高频避坑**：...","formulas":["公式1"]}\n【已知讲义】\n${tp.summaryMd.slice(0, 500)}\n【配套真题】\n${samples}`;
      try {
        const raw = await AiRemoteClient.chatCompletion(config, prompt, '', true);
        const obj = JSON.parse(AiKnowledgeEngine.repairLlmJsonString(raw)) as Record<string, Object>;
        const sum = AiKnowledgeEngine.prettifyMathText(String(obj['summary_md'] || '').trim());
        const fsRaw = (obj['formulas'] as Object[]) || [];
        const fs = fsRaw.map((x: Object): string => String(x));
        out.push(
          new KnowledgeTopic(
            tp.id,
            tp.name,
            tp.importance,
            sum.length >= 20 ? sum : tp.summaryMd,
            AiKnowledgeEngine.dedupeMathFormulas(tp.formulas.concat(fs), 8),
            tp.noteIds,
            tp.questionIds
          )
        );
      } catch (_e) {
        out.push(tp);
      }
    }
    return out;
  }

  static async generateVariants(topic: KnowledgeTopic, seeds: QuestionItem[], config: AiConfig): Promise<QuestionItem[]> {
    const seedTxt = seeds.slice(0, 3)
      .map((q: QuestionItem): string => `- ${Integrity.htmlToPlainText(q.subjectHtml).slice(0, 120)} [答:${Integrity.htmlToPlainText(q.answer).slice(0, 40)}]`)
      .join('\n');
    const prompt = `你是严谨的高校命题专家。请围绕考点《${topic.name}》新命制 2 道单选题（必须先写出完整算式推导 analysis，再核对选项字母 correct_option）：\n严格只输出 JSON：{"variants":[{"stem":"题干","options":["选项A内容","选项B内容","选项C内容","选项D内容"],"analysis":"完整逐步推导","correct_option":"A"}]}\n【母题】\n${seedTxt}`;
    try {
      const raw = await AiRemoteClient.chatCompletion(config, prompt, '', true);
      const root = JSON.parse(AiKnowledgeEngine.repairLlmJsonString(raw)) as Record<string, Object>;
      const arr = (root['variants'] as Record<string, Object>[]) || [];
      const out: QuestionItem[] = [];
      for (let i = 0; i < arr.length; i++) {
        const o = arr[i];
        const stem = AiKnowledgeEngine.prettifyMathText(String(o['stem'] || '').trim());
        const ana = AiKnowledgeEngine.prettifyMathText(String(o['analysis'] || '').trim());
        const corr = String(o['correct_option'] || 'A').trim().toUpperCase().slice(0, 1);
        const optRaw = (o['options'] as Object[]) || [];
        const optTexts = optRaw
          .map((x: Object): string => AiKnowledgeEngine.prettifyMathText(String(x).replace(/^[A-D][.、)）:：]\s*/, '').trim()))
          .filter((x: string): boolean => x.length > 0);
        if (!AiKnowledgeEngine.isSaneVariant(stem, optTexts, corr, ana)) {
          continue;
        }
        const corrIdx = corr.charCodeAt(0) - 65;
        const qOpts = optTexts.map((t: string, idx: number): QuestionOption =>
          new QuestionOption(idx === corrIdx, Integrity.escapeHtml(t))
        );
        out.push(
          new QuestionItem(
            `var_ai_${Date.now()}_${i}`,
            '单选题（AI 变式）',
            `<p>${Integrity.escapeHtml(stem)}</p>`,
            corr,
            true,
            qOpts,
            'AI 举一反三',
            topic.name,
            `<p>${Integrity.escapeHtml(ana)}</p>`,
            true
          )
        );
      }
      if (out.length > 0) {
        return out;
      }
    } catch (_e) {
      // fallback below
    }
    return AiKnowledgeEngine.generateOfflinePracticeVariants(topic, seeds);
  }
}
