/**
 * 知卷 · AI 备考工坊 (ZhiJuan Studio v5.5.0) — HarmonyOS NEXT 原生自适应主界面
 * 适配鸿蒙直板机 (Mate / Pura)、折叠屏 (Mate X)、平板 (MatePad) 与鸿蒙电脑 (2in1 MateBook)。
 */
import { common, Want } from '@kit.AbilityKit';
import { promptAction } from '@kit.ArkUI';
import { webview } from '@kit.ArkWeb';
import { pasteboard } from '@kit.BasicServicesKit';
import { fileIo, picker } from '@kit.CoreFileKit';
import { AiKnowledgeEngine } from '../core/AiKnowledgeEngine';
import { AiRemoteClient } from '../core/AiRemoteClient';
import { CctrApiClient } from '../core/CctrApiClient';
import { FormatConverter, ParseBankResult } from '../core/FormatConverter';
import { Integrity } from '../core/Integrity';
import {
  AiConfig,
  AiProviderSpec,
  AiScenarioSpec,
  KnowledgeTopic,
  NoteItem,
  PlatformPreset,
  PracticeItem,
  PreprocessSummary,
  QuestionItem,
  QuestionOption,
  SavedExportItem,
  WebAssistantSpec
} from '../core/Models';
import { WebPlatformExtractor } from '../core/WebPlatformExtractor';

@Entry
@Component
struct Index {
  private apiClient: CctrApiClient = new CctrApiClient();
  private webCtrl: webview.WebviewController = new webview.WebviewController();
  private localBanks: Map<number, QuestionItem[]> = new Map<number, QuestionItem[]>();
  private nextBankId: number = -1;

  @StorageProp('sysDarkMode') @Watch('onSysDarkChanged') sysDarkMode: boolean = false;
  @State darkMode: boolean = false;
  @State isWideLayout: boolean = false;
  @State activeTab: number = 0; // 0=题库导出, 1=AI备考, 2=运行日志, 3=我的文件
  @State sourceIdx: number = 0; // 0=融智云考, 1=学习通/雨课堂/智慧树/MOOC, 2=本地导入
  @State webKey: number = 0;

  // 题库制版状态
  @State schoolCode: string = '';
  @State username: string = '';
  @State password: string = '';
  @State captchaCode: string = '';
  @State captchaDataUri: string = '';
  @State busyText: string = '';
  @State practices: PracticeItem[] = [];
  @State selectedPracticeIds: number[] = [];
  @State variantKey: string = 'withAnswersRed';
  @State exportFmt: string = 'html';

  // 内置 ArkWeb 多平台抓题器
  @State showWebCapture: boolean = false;
  @State webUrl: string = 'https://i.chaoxing.com';
  @State webStatus: string = '登录后进入作业或测验详情页，点右上角「提取本页」';

  // AI 备考工坊状态
  @State aiTitle: string = '知卷 AI 考点融合讲义';
  @State aiQuestions: QuestionItem[] = [];
  @State aiNotes: NoteItem[] = [];
  @State aiTopics: KnowledgeTopic[] = [];
  @State aiActiveTopicIdx: number = 0;
  @State aiScenarioIdx: number = 0;
  @State aiEngineMode: number = 0; // 0=本机秒速归类, 1=免打字跳豆包/千问, 2=局域网/云端AI
  @State aiBaseUrl: string = 'http://192.168.1.100:11434/v1';
  @State aiModelName: string = 'qwen3_1.7b';
  @State aiApiKey: string = '';
  @State aiPreprocessLine: string = '等待同步或导入题库与课堂资料';
  @State aiQuizMode: boolean = false;
  @State aiWrongOnly: boolean = false;
  @State revealedOpenQids: string[] = [];
  @State aiQuizPickedKey: string = ''; // 状态刷新触发键
  private quizPickMap: Map<string, number[]> = new Map<string, number[]>();
  private quizMultiDraftMap: Map<string, number[]> = new Map<string, number[]>();
  private quizSelfMarkMap: Map<string, boolean> = new Map<string, boolean>();
  @State editingTopic: boolean = false;
  @State draftTopicName: string = '';
  @State draftTopicImp: string = '核心高频';
  @State draftTopicSummary: string = '';
  @State draftTopicFormulas: string = '';
  @State tutorQid: string = '';
  @State tutorText: string = '';
  @State pastedReply: string = '';
  @State showPasteBox: boolean = false;

  // 日志与归档
  @State logs: string[] = [];
  @State savedExports: SavedExportItem[] = [];

  private bgCanvas(): ResourceColor {
    return this.darkMode ? '#111413' : '#F4F3EF';
  }
  private bgCard(): ResourceColor {
    return this.darkMode ? '#191D1B' : '#FFFFFF';
  }
  private bgSoft(): ResourceColor {
    return this.darkMode ? '#212724' : '#FAF9F6';
  }
  private inkPrimary(): ResourceColor {
    return this.darkMode ? '#F3F2EE' : '#141413';
  }
  private inkMuted(): ResourceColor {
    return this.darkMode ? '#9CA39F' : '#6D6A63';
  }
  private jadeColor(): ResourceColor {
    return this.darkMode ? '#34BC8C' : '#1E6B4E';
  }

  private addLog(msg: string): void {
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, '0');
    const mm = String(now.getMinutes()).padStart(2, '0');
    const ss = String(now.getSeconds()).padStart(2, '0');
    this.logs = [`[${hh}:${mm}:${ss}] ${msg}`].concat(this.logs.slice(0, 99));
  }

  private toast(msg: string): void {
    this.addLog(msg);
    try {
      promptAction.showToast({ message: msg, duration: 2200 });
    } catch (_e) {}
  }

  onSysDarkChanged(): void {
    this.darkMode = this.sysDarkMode;
  }

  aboutToAppear(): void {
    this.darkMode = this.sysDarkMode;
    this.refreshSavedDir();
    this.restoreWorkspace();
    this.refreshCaptcha();
  }

  onBackPress(): boolean {
    if (this.showWebCapture) {
      this.showWebCapture = false;
      return true;
    }
    if (this.editingTopic) {
      this.editingTopic = false;
      return true;
    }
    if (this.showPasteBox) {
      this.showPasteBox = false;
      return true;
    }
    return false;
  }

  private workspaceStatePath(): string {
    const ctx = getContext(this) as common.UIAbilityContext;
    return `${ctx.filesDir}/zhijuan_workspace.json`;
  }

  private persistWorkspace(): void {
    try {
      const path = this.workspaceStatePath();
      const localArr: Object[] = [];
      for (let i = 0; i < this.practices.length; i++) {
        const p = this.practices[i];
        if (p.courseId === '__local_bank__') {
          const qs = this.localBanks.get(p.id) || [];
          const qObjs: Object[] = [];
          for (let qi = 0; qi < qs.length; qi++) {
            const q = qs[qi];
            qObjs.push({
              'id': q.id,
              'question_type': q.questionType,
              'subject_html': q.subjectHtml,
              'answer': q.answer,
              'subject_name': q.subjectName,
              'chapter_name': q.chapterName,
              'analysis_html': q.analysisHtml,
              'is_choice': q.isChoice,
              'options': q.options.map((o: QuestionOption): Record<string, Object> => ({ 'is_true': o.isTrue, 'html': o.html }))
            });
          }
          localArr.push({ 'id': p.id, 'lessonName': p.lessonName, 'practiceName': p.practiceName, 'questions': qObjs });
        }
      }
      const graphStr = this.aiQuestions.length > 0 || this.aiNotes.length > 0 || this.aiTopics.length > 0
        ? Integrity.bytesToUtf8(AiKnowledgeEngine.exportKnowledgeGraphJson(this.aiTitle, this.aiTopics, this.aiQuestions, this.aiNotes))
        : '';
      const picksObj: Record<string, number[]> = {};
      this.quizPickMap.forEach((v: number[], k: string): void => { picksObj[k] = v; });
      const marksObj: Record<string, boolean> = {};
      this.quizSelfMarkMap.forEach((v: boolean, k: string): void => { marksObj[k] = v; });
      const payload = JSON.stringify({
        'localBanks': localArr,
        'aiGraphJson': graphStr,
        'aiQuizMode': this.aiQuizMode,
        'aiQuizPicks': picksObj,
        'aiQuizSelfMarks': marksObj
      });
      const tmp = `${path}.tmp`;
      const f = fileIo.openSync(tmp, fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC | fileIo.OpenMode.READ_WRITE);
      try {
        const bytes = Integrity.utf8ToBytes(payload);
        fileIo.writeSync(f.fd, bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
      } finally {
        fileIo.closeSync(f);
      }
      fileIo.renameSync(tmp, path);
    } catch (_e) {}
  }

  private restoreWorkspace(): void {
    try {
      const path = this.workspaceStatePath();
      if (!fileIo.accessSync(path)) {
        return;
      }
      const f = fileIo.openSync(path, fileIo.OpenMode.READ_ONLY);
      let raw = '';
      try {
        const st = fileIo.statSync(f.fd);
        const buf = new ArrayBuffer(st.size);
        fileIo.readSync(f.fd, buf);
        raw = Integrity.bytesToUtf8(new Uint8Array(buf));
      } finally {
        fileIo.closeSync(f);
      }
      const root = JSON.parse(raw) as Record<string, Object>;
      const banks = (root['localBanks'] as Record<string, Object>[]) || [];
      const restoredPracts: PracticeItem[] = [];
      for (let i = 0; i < banks.length; i++) {
        const b = banks[i];
        const bid = Number(b['id'] ?? this.nextBankId--);
        if (bid <= this.nextBankId) this.nextBankId = bid - 1;
        const parsed = FormatConverter.importFromText(String(b['practiceName'] ?? '恢复题库') + '.json', JSON.stringify({ 'questions': b['questions'] || [] }));
        this.localBanks.set(bid, parsed.questions);
        restoredPracts.push(new PracticeItem(bid, '__local_bank__', String(bid), 'LOCAL', String(b['lessonName'] ?? '本地恢复'), String(b['practiceName'] ?? parsed.title), '', '', parsed.questions.length));
      }
      if (restoredPracts.length > 0 && this.practices.length === 0) {
        this.practices = restoredPracts;
        this.selectedPracticeIds = restoredPracts.map((p: PracticeItem): number => p.id);
      }
      const graphStr = String(root['aiGraphJson'] ?? '');
      if (graphStr.length > 0) {
        const g = AiKnowledgeEngine.parseKnowledgeGraphJson(graphStr);
        if (g !== null) {
          this.aiTitle = g.title;
          this.aiQuestions = g.questions;
          this.aiNotes = g.notes;
          this.aiTopics = g.topics;
          this.aiActiveTopicIdx = 0;
          this.updateAiPreprocess();
        }
      }
      this.aiQuizMode = Boolean(root['aiQuizMode'] ?? false);
      const picksObj = (root['aiQuizPicks'] as Record<string, number[]>) || {};
      Object.keys(picksObj).forEach((k: string): void => {
        if (Array.isArray(picksObj[k])) this.quizPickMap.set(k, picksObj[k]);
      });
      const marksObj = (root['aiQuizSelfMarks'] as Record<string, boolean>) || {};
      Object.keys(marksObj).forEach((k: string): void => {
        this.quizSelfMarkMap.set(k, Boolean(marksObj[k]));
      });
    } catch (_e) {}
  }

  private loadDemoSampleQuestions(openAiTab: boolean): void {
    const q1 = new QuestionItem('demo_calc_01', '单选题', '已知函数 f(x) 在 x = 0 处连续，且 lim_{x->0} f(x)/x = 2，则 f\'(0) 的值为（ ）。', 'C', true, [
      new QuestionOption(false, '0'),
      new QuestionOption(false, '1'),
      new QuestionOption(true, '2'),
      new QuestionOption(false, '不存在')
    ], '高等数学演示库', '第一章 极限与导数', '由连续性知 f(0)=0，因此 f\'(0)=2。', true);
    const q2 = new QuestionItem('demo_ds_02', '单选题', '对包含 n 个顶点的连通无向图进行深度优先搜索（DFS），若采用邻接表存储，其时间复杂度为（ ）。', 'B', true, [
      new QuestionOption(false, 'O(n^2)'),
      new QuestionOption(true, 'O(n + e)'),
      new QuestionOption(false, 'O(n log n)'),
      new QuestionOption(false, 'O(e log n)')
    ], '数据结构演示库', '图与遍历算法', '邻接表遍历每个顶点与每条边各访问常数次，总复杂度 O(n+e)。', true);
    const q3 = new QuestionItem('demo_net_03', '多选题', '以下关于 TCP 协议拥塞控制机制的描述，正确的有（ ）。', 'ABD', true, [
      new QuestionOption(true, '慢开始阶段拥塞窗口 cwnd 按指数规律增长'),
      new QuestionOption(true, '收到三个重复 ACK 时触发快重传与快恢复'),
      new QuestionOption(false, 'TCP 流量控制和拥塞控制使用完全相同的窗口发送指令'),
      new QuestionOption(true, '拥塞避免阶段每个 RTT 使 cwnd 线性加 1')
    ], '计算机网络演示库', '传输层拥塞控制', '流量控制针对接收缓存，拥塞控制针对全网负载。', true);
    const q4 = new QuestionItem('demo_os_04', '判断题', '在操作系统页面置换算法中，LRU 属于堆栈式算法，不会出现 Belady 异常。', '正确', true, [
      new QuestionOption(true, '正确'),
      new QuestionOption(false, '错误')
    ], '操作系统演示库', '虚拟内存管理', 'LRU 满足栈包含性质，因此无 Belady 异常。', true);
    const q5 = new QuestionItem('demo_la_05', '简答题', '简述实对称矩阵的两个核心正交性质，并说明几何意义。', '① 实对称矩阵的特征值全为实数；② 不同特征值对应的特征向量彼此正交，且必可正交对角化。', false, [], '线性代数演示库', '特征值与二次型', '正交变换将二次型旋转到主轴坐标消去交叉项。', false);
    const demoQs: QuestionItem[] = [q1, q2, q3, q4, q5];
    const demoNote = new NoteItem('demo_note_01', '考前高频结论与易错点笔记', 'md', '# 考前核心要点\n- 图遍历邻接表复杂度 O(n+e)。\n- TCP 慢开始指数增长，快重传触发快恢复。', '', '', ["f'(0) = lim (f(x)-f(0))/x", 'T_DFS = O(n + e)'], ['LRU 无 Belady 异常'], '考前核心要点');
    const bid = this.nextBankId--;
    this.localBanks.set(bid, demoQs);
    const pract = new PracticeItem(bid, '__local_bank__', 'demo_5q', 'DEMO', '演示样题', '知卷 5 题融合演示库', '', '', demoQs.length);
    this.practices = this.practices.filter((x: PracticeItem): boolean => x.practiseId !== 'demo_5q').concat([pract]);
    this.selectedPracticeIds = [bid];
    this.aiTitle = '知卷 5 题融合演示讲义';
    this.aiQuestions = demoQs;
    this.aiNotes = [demoNote];
    this.aiTopics = AiKnowledgeEngine.offlineClassifyAndFuse(demoQs, [demoNote]);
    this.aiActiveTopicIdx = 0;
    this.aiQuizMode = true;
    this.aiWrongOnly = false;
    this.revealedOpenQids = [];
    this.quizPickMap.clear();
    this.quizMultiDraftMap.clear();
    this.quizSelfMarkMap.clear();
    this.updateAiPreprocess();
    if (openAiTab) {
      this.activeTab = 1;
    }
    this.persistWorkspace();
    this.toast('✓ 已载入 5 道演示样题，无需登录即可体验自测与导出！');
  }

  private async refreshCaptcha(): Promise<void> {
    try {
      this.captchaDataUri = await this.apiClient.fetchCaptchaBase64();
    } catch (_e) {
      this.captchaDataUri = '';
    }
  }

  private getExportDirPath(): string {
    const ctx = getContext(this) as common.UIAbilityContext;
    const dir = `${ctx.filesDir}/exports`;
    try {
      if (!fileIo.accessSync(dir)) {
        fileIo.mkdirSync(dir);
      }
    } catch (_e) {}
    return dir;
  }

  private refreshSavedDir(): void {
    try {
      const dir = this.getExportDirPath();
      const names = fileIo.listFileSync(dir);
      const list: SavedExportItem[] = [];
      for (let i = 0; i < names.length; i++) {
        const fn = names[i];
        const full = `${dir}/${fn}`;
        const st = fileIo.statSync(full);
        const ext = fn.includes('.') ? fn.slice(fn.lastIndexOf('.') + 1).toUpperCase() : 'FILE';
        list.push(new SavedExportItem(fn, full, ext, Math.max(1, Math.round(st.size / 1024))));
      }
      this.savedExports = list.reverse();
    } catch (_e) {
      this.savedExports = [];
    }
  }

  private async saveBytesToAppAndPicker(fileName: string, bytes: Uint8Array, askSavePicker: boolean): Promise<void> {
    const full = `${this.getExportDirPath()}/${fileName}`;
    const f = fileIo.openSync(full, fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC | fileIo.OpenMode.READ_WRITE);
    try {
      fileIo.writeSync(f.fd, bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
    } finally {
      fileIo.closeSync(f);
    }
    this.refreshSavedDir();
    this.toast(`✓ 已生成成稿：${fileName}`);

    if (askSavePicker) {
      try {
        const ctx = getContext(this) as common.UIAbilityContext;
        const docPicker = new picker.DocumentViewPicker(ctx);
        const saveOpts = new picker.DocumentSaveOptions();
        saveOpts.newFileNames = [fileName];
        const uris = await docPicker.save(saveOpts);
        if (uris && uris.length > 0) {
          const outF = fileIo.openSync(uris[0], fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.TRUNC);
          try {
            fileIo.writeSync(outF.fd, bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
            this.toast(`✓ 已另存至系统文件管理：${fileName}`);
          } finally {
            fileIo.closeSync(outF);
          }
        }
      } catch (_e) {}
    }
  }

  private async pickAndImportBank(toAiStudio: boolean): Promise<void> {
    try {
      const ctx = getContext(this) as common.UIAbilityContext;
      const docPicker = new picker.DocumentViewPicker(ctx);
      const uris = await docPicker.select(new picker.DocumentSelectOptions());
      if (!uris || uris.length === 0) {
        return;
      }
      for (let i = 0; i < uris.length; i++) {
        const uri = uris[i];
        const name = decodeURIComponent(uri.slice(uri.lastIndexOf('/') + 1)) || '导入文件.json';
        const f = fileIo.openSync(uri, fileIo.OpenMode.READ_ONLY);
        let bytes: Uint8Array = new Uint8Array(0);
        try {
          const st = fileIo.statSync(f.fd);
          const buf = new ArrayBuffer(st.size);
          fileIo.readSync(f.fd, buf);
          bytes = new Uint8Array(buf);
        } finally {
          fileIo.closeSync(f);
        }
        const ext = name.includes('.') ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : '';
        if (toAiStudio && (ext === 'png' || ext === 'jpg' || ext === 'jpeg' || ext === 'webp' || ext === 'bmp')) {
          const note = AiKnowledgeEngine.importNoteFromBytes(name, bytes);
          this.aiNotes = this.aiNotes.concat([note]);
          this.updateAiPreprocess();
          continue;
        }
        if (toAiStudio && ext === 'json') {
          const jsonTxt = Integrity.bytesToUtf8(bytes);
          const graph = AiKnowledgeEngine.parseKnowledgeGraphJson(jsonTxt);
          if (graph !== null) {
            this.aiTitle = graph.title;
            if (graph.questions.length > 0) {
              this.aiQuestions = graph.questions;
            }
            if (graph.notes.length > 0) {
              this.aiNotes = graph.notes;
            }
            if (graph.topics.length > 0) {
              this.aiTopics = graph.topics;
            }
            this.aiActiveTopicIdx = 0;
            this.updateAiPreprocess();
            this.toast(`✓ 已无损恢复知识图谱「${graph.title}」（${this.aiTopics.length} 考点）`);
            continue;
          }
        }
        if (toAiStudio && ext === 'pptx') {
          const note = AiKnowledgeEngine.importNoteFromBytes(name, bytes);
          this.aiNotes = this.aiNotes.concat([note]);
          this.updateAiPreprocess();
          this.toast(`✓ 已导入课件笔记「${note.title}」`);
          continue;
        }
        if (toAiStudio && (ext === 'md' || ext === 'txt' || ext === 'docx')) {
          let maybeBank: ParseBankResult | null = null;
          try {
            maybeBank = ext === 'docx'
              ? FormatConverter.importFromBytes(name, bytes)
              : FormatConverter.importFromText(name, Integrity.bytesToUtf8(bytes));
          } catch (_e) {
            maybeBank = null;
          }
          if (maybeBank !== null && maybeBank.questions.length >= 2) {
            this.aiTitle = maybeBank.title;
            this.aiQuestions = this.aiQuestions.concat(maybeBank.questions);
            this.updateAiPreprocess();
            this.aiTopics = AiKnowledgeEngine.offlineClassifyAndFuse(this.aiQuestions, this.aiNotes);
            this.aiActiveTopicIdx = 0;
            this.toast(`✓ 已载入「${maybeBank.title}」（${maybeBank.questions.length} 题）`);
          } else {
            const note = AiKnowledgeEngine.importNoteFromBytes(name, bytes);
            this.aiNotes = this.aiNotes.concat([note]);
            this.updateAiPreprocess();
            this.toast(`✓ 已导入课堂资料「${note.title}」`);
          }
          this.persistWorkspace();
          continue;
        }
        const res = FormatConverter.importFromBytes(name, bytes);
        if (toAiStudio) {
          this.aiTitle = res.title;
          this.aiQuestions = this.aiQuestions.concat(res.questions);
          this.updateAiPreprocess();
          this.aiTopics = AiKnowledgeEngine.offlineClassifyAndFuse(this.aiQuestions, this.aiNotes);
          this.aiActiveTopicIdx = 0;
        } else {
          const bid = this.nextBankId--;
          this.localBanks.set(bid, res.questions);
          const p = new PracticeItem(bid, '__local_bank__', String(bid), 'LOCAL', '本地导入', res.title, '', '', res.questions.length);
          this.practices = this.practices.concat([p]);
          this.selectedPracticeIds = this.selectedPracticeIds.concat([bid]);
        }
        this.persistWorkspace();
        this.toast(`✓ 已载入「${res.title}」（${res.questions.length} 题）`);
      }
    } catch (e) {
      this.toast(`✗ 导入失败：${(e as Error).message}`);
    }
  }

  private computeQuizProgressLabel(): string {
    const _trigger = this.aiQuizPickedKey.length;
    let done = _trigger >= 0 ? 0 : 0;
    let right = 0;
    for (let i = 0; i < this.aiQuestions.length; i++) {
      const q = this.aiQuestions[i];
      if (q.options.length > 0) {
        const picked = this.quizPickMap.get(q.id);
        if (picked !== undefined) {
          done++;
          const truth: number[] = [];
          for (let oi = 0; oi < q.options.length; oi++) {
            if (q.options[oi].isTrue) {
              truth.push(oi);
            }
          }
          if (picked.length === truth.length && picked.every((v: number, idx: number): boolean => v === truth[idx])) {
            right++;
          }
        }
      } else if (this.quizSelfMarkMap.has(q.id)) {
        done++;
        if (this.quizSelfMarkMap.get(q.id) === true) {
          right++;
        }
      }
    }
    return `已判分 ${done}/${this.aiQuestions.length} · 正确 ${right} 题`;
  }

  private isQuestionWrong(q: QuestionItem): boolean {
    if (q.options.length > 0) {
      const picked = this.quizPickMap.get(q.id);
      if (picked === undefined) {
        return false;
      }
      const truth: number[] = [];
      for (let oi = 0; oi < q.options.length; oi++) {
        if (q.options[oi].isTrue) truth.push(oi);
      }
      return !(picked.length === truth.length && picked.every((v: number, idx: number): boolean => v === truth[idx]));
    }
    return this.quizSelfMarkMap.get(q.id) === false;
  }

  private optionButtonBg(q: QuestionItem, opt: QuestionOption, oIdx: number): ResourceColor {
    const _trigger = this.aiQuizPickedKey.length;
    const picked = _trigger >= 0 ? this.quizPickMap.get(q.id) : undefined;
    if (!this.aiQuizMode || picked !== undefined) {
      if (opt.isTrue) {
        return this.darkMode ? '#153528' : '#EBF7F1';
      }
      if (picked !== undefined && picked.includes(oIdx)) {
        return this.darkMode ? '#3B1E1A' : '#FDF0EE';
      }
      return this.bgCard();
    }
    const draft = this.quizMultiDraftMap.get(q.id);
    if (draft !== undefined && draft.includes(oIdx)) {
      return this.darkMode ? '#1E2B42' : '#EEF4FF';
    }
    return this.bgCard();
  }

  private updateAiPreprocess(): void {
    const rep: PreprocessSummary = AiKnowledgeEngine.analyzePreprocess(this.aiQuestions, this.aiNotes);
    this.aiPreprocessLine = rep.summaryLine;
  }

  private async collectSelectedQuestions(): Promise<QuestionItem[]> {
    const chosen = this.practices.filter((p: PracticeItem): boolean => this.selectedPracticeIds.includes(p.id));
    const all: QuestionItem[] = [];
    for (let i = 0; i < chosen.length; i++) {
      const p = chosen[i];
      const qs = p.courseId === '__local_bank__'
        ? (this.localBanks.get(p.id) || [])
        : await this.apiClient.queryPracticeQuestions(p);
      for (let k = 0; k < qs.length; k++) {
        all.push(qs[k]);
      }
    }
    return all;
  }

  private async runWorkspaceExport(): Promise<void> {
    if (this.selectedPracticeIds.length === 0) {
      this.toast('请先勾选至少一项练习题库');
      return;
    }
    this.busyText = '正在拉取并校验题目完整性…';
    try {
      const qs = await this.collectSelectedQuestions();
      const chosen = this.practices.filter((p: PracticeItem): boolean => this.selectedPracticeIds.includes(p.id));
      const base = Integrity.safeArchiveSegment(chosen.length === 1 ? chosen[0].practiceName : `多平台题库_${chosen.length}份`);
      if (this.exportFmt === 'xlsx') {
        await this.saveBytesToAppAndPicker(`${base}.xlsx`, FormatConverter.exportToXlsx(qs, this.variantKey, base), true);
      } else if (this.exportFmt === 'tsv') {
        await this.saveBytesToAppAndPicker(`${base}_Anki.tsv`, FormatConverter.exportToAnkiTsv(qs, base, this.variantKey), true);
      } else if (this.exportFmt === 'md') {
        await this.saveBytesToAppAndPicker(`${base}.md`, FormatConverter.exportToMarkdown(qs, this.variantKey, base), true);
      } else if (this.exportFmt === 'json') {
        await this.saveBytesToAppAndPicker(`${base}.json`, FormatConverter.exportToJson(qs, this.variantKey, base), true);
      } else {
        const html = Integrity.buildPrintDocumentHtml(qs, this.variantKey, base, true);
        await this.saveBytesToAppAndPicker(`${base}_A4打印版.html`, Integrity.utf8ToBytes(html), true);
      }
    } catch (e) {
      this.toast(`✗ 导出失败：${(e as Error).message}`);
    } finally {
      this.busyText = '';
    }
  }

  private copyPromptAndOpenAssistant(target: WebAssistantSpec): void {
    if (this.aiQuestions.length === 0) {
      this.toast('请先同步或导入题库');
      return;
    }
    const sc: AiScenarioSpec = AiKnowledgeEngine.SCENARIOS[this.aiScenarioIdx];
    const prompt = AiKnowledgeEngine.buildWorkbenchPrompt(this.aiTitle, this.aiQuestions, this.aiNotes, sc);
    try {
      const pbData = pasteboard.createData(pasteboard.MIMETYPE_TEXT_PLAIN, prompt);
      pasteboard.getSystemPasteboard().setDataSync(pbData);
      this.toast(`✓ 已复制「${sc.badge}」专业提示词，粘贴发送即可！`);
    } catch (_e) {}

    try {
      const ctx = getContext(this) as common.UIAbilityContext;
      const want: Want = {
        action: 'ohos.want.action.viewData',
        entities: ['entity.system.browsable'],
        uri: target.url
      };
      ctx.startAbility(want);
    } catch (_e) {}
  }

  build() {
    Stack() {
      Column() {
        // ── 顶部品牌状态栏 ──
        Row() {
          Image($r('app.media.app_icon'))
            .width(28)
            .height(28)
            .borderRadius(7)
            .margin({ right: 10 })
          Column() {
            Text('知卷 · AI 备考工坊')
              .fontSize(15)
              .fontWeight(FontWeight.Bold)
              .fontColor(this.inkPrimary())
            Text('ZHIJUAN STUDIO · HARMONYOS NEXT V5.5')
              .fontSize(9.5)
              .fontColor(this.inkMuted())
          }
          .alignItems(HorizontalAlign.Start)
          Blank()
          Button(this.darkMode ? '☀ 浅色' : '☾ 深色')
            .height(30)
            .fontSize(11.5)
            .backgroundColor(this.bgSoft())
            .fontColor(this.inkPrimary())
            .onClick((): void => {
              this.darkMode = !this.darkMode;
            })
        }
        .width('100%')
        .padding({ left: 16, right: 16, top: 10, bottom: 10 })
        .backgroundColor(this.bgCard())

        Divider().color(this.darkMode ? '#2A312E' : '#E2DFD7')

        // ── 自适应主导航 Tabs（平板/PC 左侧栏，手机底部栏） ──
        Tabs({
          barPosition: this.isWideLayout ? BarPosition.Start : BarPosition.End,
          index: this.activeTab
        }) {
          TabContent() {
            this.buildWorkspaceTab()
          }.tabBar('01 题库制版')

          TabContent() {
            this.buildAiStudioTab()
          }.tabBar('02 AI 备考')

          TabContent() {
            this.buildLogsTab()
          }.tabBar('03 审校日志')

          TabContent() {
            this.buildArchiveTab()
          }.tabBar('04 我的文件')
        }
        .vertical(this.isWideLayout)
        .barWidth(this.isWideLayout ? 156 : '100%')
        .barHeight(this.isWideLayout ? '100%' : 52)
        .onChange((idx: number): void => {
          this.activeTab = idx;
          if (idx === 3) {
            this.refreshSavedDir();
          }
        })
        .layoutWeight(1)
      }
      .width('100%')
      .height('100%')
      .backgroundColor(this.bgCanvas())
      .onAreaChange((_oldVal: Area, newVal: Area): void => {
        this.isWideLayout = Number(newVal.width) >= 680;
      })

      // ── 内置 ArkWeb 全平台题库捕获浮层 ──
      if (this.showWebCapture) {
        Column() {
          Row({ space: 8 }) {
            Button('关闭')
              .height(32)
              .fontSize(12)
              .backgroundColor(this.bgSoft())
              .fontColor(this.inkPrimary())
              .onClick((): void => {
                this.showWebCapture = false;
              })
            Text(this.webStatus)
              .fontSize(11.5)
              .fontColor(this.jadeColor())
              .maxLines(1)
              .layoutWeight(1)
            Button('提取本页')
              .height(32)
              .fontSize(12)
              .backgroundColor('#1E6B4E')
              .fontColor('#FFFFFF')
              .onClick((): void => {
                this.webCtrl.runJavaScript(WebPlatformExtractor.EXTRACT_QUESTIONS_JS)
                  .then((raw: string): void => {
                    const parsed = WebPlatformExtractor.parseCapturedPayload(raw);
                    const bid = this.nextBankId--;
                    this.localBanks.set(bid, parsed.questions);
                    const p = new PracticeItem(bid, '__local_bank__', String(bid), 'ARKWEB', parsed.title, parsed.title, '', '', parsed.questions.length);
                    this.practices = this.practices.concat([p]);
                    this.selectedPracticeIds = this.selectedPracticeIds.concat([bid]);
                    this.webStatus = `✓ 已捕获「${parsed.title}」(${parsed.questions.length} 题)`;
                    this.toast(this.webStatus);
                  })
                  .catch((e: Error): void => {
                    this.toast(`✗ 提取提示：${e.message}`);
                  });
              })
          }
          .width('100%')
          .padding(10)
          .backgroundColor(this.bgCard())

          Scroll() {
            Row({ space: 6 }) {
              ForEach(WebPlatformExtractor.PLATFORM_PRESETS, (preset: PlatformPreset) => {
                Button(preset.label)
                  .height(28)
                  .fontSize(11)
                  .backgroundColor(this.bgSoft())
                  .fontColor(this.inkPrimary())
                  .onClick((): void => {
                    this.webUrl = preset.url;
                    try {
                      this.webCtrl.loadUrl(preset.url);
                    } catch (_e) {}
                  })
              }, (p: PlatformPreset): string => p.key)
            }
            .padding({ left: 10, right: 10, bottom: 8 })
          }
          .scrollable(ScrollDirection.Horizontal)
          .backgroundColor(this.bgCard())

          Web({ src: this.webUrl, controller: this.webCtrl })
            .domStorageAccess(true)
            .javaScriptAccess(true)
            .fileAccess(false)
            .mixedMode(MixedMode.None)
            .userAgent(WebPlatformExtractor.DESKTOP_UA)
            .onPageEnd((): void => {
              this.webCtrl.runJavaScript(WebPlatformExtractor.XHR_INTERCEPT_JS).catch((): void => {});
              this.webCtrl.runJavaScript(WebPlatformExtractor.DETECT_PAGE_STATUS_JS)
                .then((res: string): void => {
                  const s = res.startsWith('"') ? (JSON.parse(res) as string) : res;
                  const o = JSON.parse(s) as Record<string, Object>;
                  const cnt = Number(o['count'] ?? 0);
                  if (cnt > 0) {
                    this.webStatus = `✓ 检测到当前页约 ${cnt} 道题，点右上角「提取本页」`;
                  }
                })
                .catch((): void => {});
            })
            .layoutWeight(1)
            .width('100%')
        }
        .width('100%')
        .height('100%')
        .backgroundColor(this.bgCanvas())
      }
      if (this.busyText.length > 0) {
        Column() {
          Column({ space: 10 }) {
            LoadingProgress().width(36).height(36).color(this.jadeColor())
            Text(this.busyText)
              .fontSize(13)
              .fontWeight(FontWeight.Medium)
              .fontColor(this.inkPrimary())
              .textAlign(TextAlign.Center)
          }
          .padding(20)
          .borderRadius(12)
          .backgroundColor(this.bgCard())
          .width(260)
        }
        .width('100%')
        .height('100%')
        .justifyContent(FlexAlign.Center)
        .alignItems(HorizontalAlign.Center)
        .backgroundColor('#66000000')
      }
    }
    .width('100%')
    .height('100%')
  }

  @Builder
  buildWorkspaceTab() {
    Scroll() {
      Column({ space: 12 }) {
        // 来源切换卡
        Column({ space: 10 }) {
          Text('连接题库来源（全平台捕获 & 本地导入）')
            .fontSize(14)
            .fontWeight(FontWeight.Bold)
            .fontColor(this.inkPrimary())
          Scroll() {
            Row({ space: 8 }) {
              Button('融智云考')
                .height(32)
                .fontSize(12)
                .backgroundColor(this.sourceIdx === 0 ? '#141413' : this.bgSoft())
                .fontColor(this.sourceIdx === 0 ? '#FFFFFF' : this.inkPrimary())
                .onClick((): void => { this.sourceIdx = 0; })
              Button('学习通 / 雨课堂 / 智慧树 / MOOC')
                .height(32)
                .fontSize(12)
                .backgroundColor(this.sourceIdx === 1 ? '#141413' : this.bgSoft())
                .fontColor(this.sourceIdx === 1 ? '#FFFFFF' : this.inkPrimary())
                .onClick((): void => { this.sourceIdx = 1; })
              Button('系统文件导入')
                .height(32)
                .fontSize(12)
                .backgroundColor(this.sourceIdx === 2 ? '#141413' : this.bgSoft())
                .fontColor(this.sourceIdx === 2 ? '#FFFFFF' : this.inkPrimary())
                .onClick((): void => { this.sourceIdx = 2; })
            }
          }.scrollable(ScrollDirection.Horizontal)

          if (this.sourceIdx === 0) {
            TextInput({ placeholder: '学校代码（例如 u101441）', text: this.schoolCode })
              .fontColor(this.inkPrimary()).placeholderColor(this.inkMuted()).backgroundColor(this.bgSoft())
              .onChange((v: string): void => { this.schoolCode = v; })
            TextInput({ placeholder: '学号 / 登录账号', text: this.username })
              .fontColor(this.inkPrimary()).placeholderColor(this.inkMuted()).backgroundColor(this.bgSoft())
              .onChange((v: string): void => { this.username = v; })
            TextInput({ placeholder: '登录密码', text: this.password })
              .fontColor(this.inkPrimary()).placeholderColor(this.inkMuted()).backgroundColor(this.bgSoft())
              .type(InputType.Password)
              .onChange((v: string): void => { this.password = v; })
            Row({ space: 8 }) {
              TextInput({ placeholder: '图形验证码', text: this.captchaCode })
                .fontColor(this.inkPrimary()).placeholderColor(this.inkMuted()).backgroundColor(this.bgSoft())
                .layoutWeight(1)
                .onChange((v: string): void => { this.captchaCode = v; })
              if (this.captchaDataUri.length > 0) {
                Image(this.captchaDataUri)
                  .width(104)
                  .height(38)
                  .objectFit(ImageFit.Contain)
                  .onClick((): void => { this.refreshCaptcha(); })
              } else {
                Button('刷新验证码')
                  .height(38)
                  .fontSize(11.5)
                  .onClick((): void => { this.refreshCaptcha(); })
              }
            }
            Button('登录并拉取课程练习目录')
              .width('100%')
              .height(38)
              .enabled(this.busyText.length === 0)
              .backgroundColor('#1E6B4E')
              .fontColor('#FFFFFF')
              .onClick((): void => {
                if (this.busyText.length > 0) return;
                this.busyText = '正在加密登录融智云考…';
                this.apiClient.login(this.schoolCode, this.username, this.password, this.captchaCode)
                  .then((): Promise<PracticeItem[]> => this.apiClient.getPracticeList())
                  .then((list: PracticeItem[]): void => {
                    this.practices = list;
                    this.selectedPracticeIds = list.map((p: PracticeItem): number => p.id);
                    this.busyText = '';
                    this.toast(`✓ 登录成功，共读取 ${list.length} 项练习`);
                  })
                  .catch((e: Error): void => {
                    this.busyText = '';
                    this.toast(`✗ 登录失败：${e.message}`);
                    this.refreshCaptcha();
                  });
              })
          } else if (this.sourceIdx === 1) {
            Text('内置鸿蒙 ArkWeb 直连抓取：支持超星学习通、雨课堂（含课件页）、智慧树与中国大学MOOC。')
              .fontSize(12)
              .fontColor(this.inkMuted())
            Flex({ wrap: FlexWrap.Wrap }) {
              ForEach(WebPlatformExtractor.PLATFORM_PRESETS, (preset: PlatformPreset) => {
                Button(`打开 ${preset.label}`)
                  .height(34)
                  .fontSize(12)
                  .margin({ right: 8, bottom: 8 })
                  .backgroundColor('#1E6B4E')
                  .fontColor('#FFFFFF')
                  .onClick((): void => {
                    this.webCtrl = new webview.WebviewController();
                    this.webKey++;
                    this.webUrl = preset.url;
                    this.showWebCapture = true;
                  })
              }, (p: PlatformPreset): string => p.key)
            }
          } else {
            Text('通过鸿蒙系统安全文件选择器（零存储权限）导入 Excel (.xlsx) / Word (.docx) / JSON / Markdown / TXT / Anki TSV 题库。')
              .fontSize(12)
              .fontColor(this.inkMuted())
            Button('选择题库文件导入 →')
              .width('100%')
              .height(38)
              .backgroundColor('#1E6B4E')
              .fontColor('#FFFFFF')
              .onClick((): void => { this.pickAndImportBank(false); })
            Button('✨ 免登录体验：载入 5 道演示样题')
              .width('100%')
              .height(34)
              .backgroundColor(this.bgSoft())
              .fontColor(this.inkPrimary())
              .onClick((): void => { this.loadDemoSampleQuestions(false); })
          }
        }
        .width('100%')
        .padding(14)
        .borderRadius(10)
        .backgroundColor(this.bgCard())

        // 已载入练习与导出设置卡
        if (this.practices.length > 0) {
          Column({ space: 10 }) {
            Row() {
              Text(`已载入 ${this.practices.length} 项练习（已选 ${this.selectedPracticeIds.length} 项）`)
                .fontSize(13.5)
                .fontWeight(FontWeight.Bold)
                .fontColor(this.inkPrimary())
              Blank()
              Button('✨ 送入 AI 备考工坊')
                .height(30)
                .fontSize(11.5)
                .backgroundColor('#1E6B4E')
                .fontColor('#FFFFFF')
                .onClick((): void => {
                  this.collectSelectedQuestions().then((qs: QuestionItem[]): void => {
                    this.aiQuestions = qs;
                    this.updateAiPreprocess();
                    this.aiTopics = AiKnowledgeEngine.offlineClassifyAndFuse(this.aiQuestions, this.aiNotes);
                    this.activeTab = 1;
                    this.toast(`✓ 已同步 ${qs.length} 题并生成 ${this.aiTopics.length} 个考点`);
                  });
                })
            }.width('100%')

            ForEach(this.practices, (p: PracticeItem) => {
              Row() {
                Checkbox()
                  .select(this.selectedPracticeIds.includes(p.id))
                  .onChange((val: boolean): void => {
                    if (val && !this.selectedPracticeIds.includes(p.id)) {
                      this.selectedPracticeIds = this.selectedPracticeIds.concat([p.id]);
                    } else if (!val) {
                      this.selectedPracticeIds = this.selectedPracticeIds.filter((x: number): boolean => x !== p.id);
                    }
                  })
                Text(`${p.lessonName} · ${p.practiceName}（${p.questionCount} 题）`)
                  .fontSize(12.5)
                  .fontColor(this.inkPrimary())
                  .layoutWeight(1)
              }.width('100%')
            }, (p: PracticeItem): string => String(p.id))

            Scroll() {
              Row({ space: 6 }) {
                ForEach([
                  ['html', 'A4 打印版'],
                  ['xlsx', 'Excel (.xlsx)'],
                  ['tsv', 'Anki (.tsv)'],
                  ['md', 'Markdown'],
                  ['json', '标准 JSON']
                ], (pair: string[]) => {
                  Button(pair[1])
                    .height(30)
                    .fontSize(11.5)
                    .backgroundColor(this.exportFmt === pair[0] ? '#141413' : this.bgSoft())
                    .fontColor(this.exportFmt === pair[0] ? '#FFFFFF' : this.inkPrimary())
                    .onClick((): void => { this.exportFmt = pair[0]; })
                }, (pair: string[]): string => pair[0])
              }
            }.scrollable(ScrollDirection.Horizontal)

            Scroll() {
              Row({ space: 6 }) {
                ForEach([
                  ['withAnswersRed', '朱批红标'],
                  ['withAnswersPlain', '墨字附答'],
                  ['withoutAnswers', '空白试卷']
                ], (vp: string[]) => {
                  Button(vp[1])
                    .height(30)
                    .fontSize(11.5)
                    .backgroundColor(this.variantKey === vp[0] ? '#C83E2B' : this.bgSoft())
                    .fontColor(this.variantKey === vp[0] ? '#FFFFFF' : this.inkPrimary())
                    .onClick((): void => { this.variantKey = vp[0]; })
                }, (vp: string[]): string => vp[0])
              }
            }.scrollable(ScrollDirection.Horizontal)

            Button('开始生成并另存到系统文件')
              .width('100%')
              .height(40)
              .enabled(this.busyText.length === 0)
              .backgroundColor('#141413')
              .fontColor('#FFFFFF')
              .onClick((): void => { this.runWorkspaceExport(); })
          }
          .width('100%')
          .padding(14)
          .borderRadius(10)
          .backgroundColor(this.bgCard())
        }
      }
      .padding(14)
      if (this.busyText.length > 0) {
        Column() {
          Column({ space: 10 }) {
            LoadingProgress().width(36).height(36).color(this.jadeColor())
            Text(this.busyText)
              .fontSize(13)
              .fontWeight(FontWeight.Medium)
              .fontColor(this.inkPrimary())
              .textAlign(TextAlign.Center)
          }
          .padding(20)
          .borderRadius(12)
          .backgroundColor(this.bgCard())
          .width(260)
        }
        .width('100%')
        .height('100%')
        .justifyContent(FlexAlign.Center)
        .alignItems(HorizontalAlign.Center)
        .backgroundColor('#66000000')
      }
    }
    .width('100%')
    .height('100%')
  }

  @Builder
  buildAiStudioTab() {
    Scroll() {
      Column({ space: 12 }) {
        // 1. 材料导入与免打字引擎卡
        Column({ space: 10 }) {
          Text('① AI 备考工坊 · 课堂板书识图与考点重组')
            .fontSize(14)
            .fontWeight(FontWeight.Bold)
            .fontColor(this.inkPrimary())
          Text(this.aiPreprocessLine)
            .fontSize(11.5)
            .fontColor(this.jadeColor())

          Scroll() {
            Row({ space: 8 }) {
              Button('导入题库 / 笔记 / 板书图')
                .height(32)
                .fontSize(12)
                .backgroundColor('#1E6B4E')
                .fontColor('#FFFFFF')
                .onClick((): void => { this.pickAndImportBank(true); })
              Button('秒速生成考点树')
                .height(32)
                .fontSize(12)
                .backgroundColor(this.bgSoft())
                .fontColor(this.inkPrimary())
                .onClick((): void => {
                  if (this.aiQuestions.length === 0) {
                    this.toast('请先导入题库');
                    return;
                  }
                  this.aiTopics = AiKnowledgeEngine.offlineClassifyAndFuse(this.aiQuestions, this.aiNotes);
                  this.aiActiveTopicIdx = 0;
                  this.persistWorkspace();
                  this.toast(`✓ 已融合生成 ${this.aiTopics.length} 个核心考点`);
                })
              Button('✨ 体验 5 道演示样题')
                .height(32)
                .fontSize(12)
                .backgroundColor(this.bgSoft())
                .fontColor(this.inkPrimary())
                .onClick((): void => { this.loadDemoSampleQuestions(true); })
            }
          }.scrollable(ScrollDirection.Horizontal)

          if (this.aiNotes.length > 0) {
            Column({ space: 6 }) {
              ForEach(this.aiNotes, (n: NoteItem) => {
                Row({ space: 8 }) {
                  Text(n.title)
                    .fontSize(12)
                    .fontColor(this.inkPrimary())
                    .maxLines(1)
                    .layoutWeight(1)
                  if (this.aiEngineMode === 2) {
                    Button('AI 识图提炼')
                      .height(26)
                      .fontSize(11)
                      .backgroundColor(this.bgSoft())
                      .fontColor(this.jadeColor())
                      .onClick((): void => {
                        const cfg = new AiConfig();
                        cfg.baseUrl = this.aiBaseUrl;
                        cfg.modelName = this.aiModelName;
                        cfg.apiKey = this.aiApiKey;
                        this.busyText = `正在用 AI 识别提炼「${n.title}」…`;
                        AiRemoteClient.analyzeNote(n, cfg)
                          .then((updated: NoteItem): void => {
                            this.aiNotes = this.aiNotes.map((x: NoteItem): NoteItem => x.id === n.id ? updated : x);
                            this.updateAiPreprocess();
                            this.persistWorkspace();
                            this.busyText = '';
                            this.toast(`✓ 已提炼「${updated.title}」`);
                          })
                          .catch((e: Error): void => {
                            this.busyText = '';
                            this.toast(`✗ 提炼失败：${e.message}`);
                          });
                      })
                  }
                  Button('移除')
                    .height(26)
                    .fontSize(11)
                    .backgroundColor(this.bgSoft())
                    .fontColor('#C83E2B')
                    .onClick((): void => {
                      this.aiNotes = this.aiNotes.filter((x: NoteItem): boolean => x.id !== n.id);
                      this.updateAiPreprocess();
                      this.persistWorkspace();
                    })
                }.width('100%')
              }, (n: NoteItem): string => n.id)
            }.width('100%')
          }

          // 四大免打字场景切换
          Scroll() {
            Row({ space: 6 }) {
              ForEach(AiKnowledgeEngine.SCENARIOS, (sc: AiScenarioSpec, idx: number) => {
                Button(sc.badge)
                  .height(30)
                  .fontSize(11.5)
                  .backgroundColor(this.aiScenarioIdx === idx ? '#141413' : this.bgSoft())
                  .fontColor(this.aiScenarioIdx === idx ? '#FFFFFF' : this.inkPrimary())
                  .onClick((): void => { this.aiScenarioIdx = idx; })
              }, (sc: AiScenarioSpec): string => sc.key)
            }
          }.scrollable(ScrollDirection.Horizontal)

          // 引擎模式切换
          Row({ space: 6 }) {
            Button('🚀 免打字跳豆包/千问')
              .height(30)
              .fontSize(11.5)
              .backgroundColor(this.aiEngineMode === 1 ? '#1E6B4E' : this.bgSoft())
              .fontColor(this.aiEngineMode === 1 ? '#FFFFFF' : this.inkPrimary())
              .onClick((): void => { this.aiEngineMode = 1; })
            Button('🧠 局域网/云端 AI 直连')
              .height(30)
              .fontSize(11.5)
              .backgroundColor(this.aiEngineMode === 2 ? '#1E6B4E' : this.bgSoft())
              .fontColor(this.aiEngineMode === 2 ? '#FFFFFF' : this.inkPrimary())
              .onClick((): void => { this.aiEngineMode = 2; })
          }

          if (this.aiEngineMode === 1) {
            Flex({ wrap: FlexWrap.Wrap }) {
              ForEach(AiKnowledgeEngine.WEB_ASSISTANTS, (target: WebAssistantSpec) => {
                Button(`复制并打开 ${target.label}`)
                  .height(32)
                  .fontSize(11.5)
                  .margin({ right: 8, bottom: 8 })
                  .backgroundColor('#141413')
                  .fontColor('#FFFFFF')
                  .onClick((): void => { this.copyPromptAndOpenAssistant(target); })
              }, (t: WebAssistantSpec): string => t.key)
              Button('粘贴导回 AI 回复')
                .height(32)
                .fontSize(11.5)
                .margin({ bottom: 8 })
                .backgroundColor(this.bgSoft())
                .fontColor(this.inkPrimary())
                .onClick((): void => { this.showPasteBox = !this.showPasteBox; })
            }
            if (this.showPasteBox) {
              TextArea({ placeholder: '粘贴豆包/千问回复的完整内容…', text: this.pastedReply })
                .height(96)
                .onChange((v: string): void => { this.pastedReply = v; })
              Button('解析并生成考点卡片')
                .height(34)
                .backgroundColor('#1E6B4E')
                .fontColor('#FFFFFF')
                .onClick((): void => {
                  try {
                    this.aiTopics = AiKnowledgeEngine.parseExternalAiReply(this.pastedReply, this.aiQuestions, this.aiNotes);
                    this.aiActiveTopicIdx = 0;
                    this.showPasteBox = false;
                    this.persistWorkspace();
                    this.toast(`✓ 已解析 ${this.aiTopics.length} 个考点`);
                  } catch (e) {
                    this.toast(`✗ ${(e as Error).message}`);
                  }
                })
            }
          } else if (this.aiEngineMode === 2) {
            Scroll() {
              Row({ space: 6 }) {
                ForEach(AiKnowledgeEngine.PROVIDERS, (pr: AiProviderSpec) => {
                  Button(pr.label.slice(0, 10))
                    .height(28)
                    .fontSize(11)
                    .backgroundColor(this.bgSoft())
                    .fontColor(this.inkPrimary())
                    .onClick((): void => {
                      this.aiBaseUrl = pr.baseUrl;
                      this.aiModelName = pr.defaultModel;
                    })
                }, (pr: AiProviderSpec): string => pr.key)
              }
            }.scrollable(ScrollDirection.Horizontal)

            TextInput({ placeholder: 'AI 接口地址（如 http://192.168.1.x:端口/v1）', text: this.aiBaseUrl })
              .fontColor(this.inkPrimary()).placeholderColor(this.inkMuted()).backgroundColor(this.bgSoft())
              .onChange((v: string): void => { this.aiBaseUrl = v; })
            Row({ space: 8 }) {
              TextInput({ placeholder: '模型名', text: this.aiModelName })
                .fontColor(this.inkPrimary()).placeholderColor(this.inkMuted()).backgroundColor(this.bgSoft())
                .layoutWeight(1)
                .onChange((v: string): void => { this.aiModelName = v; })
              TextInput({ placeholder: 'API Key（局域网留空）', text: this.aiApiKey })
                .type(InputType.Password)
                .fontColor(this.inkPrimary()).placeholderColor(this.inkMuted()).backgroundColor(this.bgSoft())
                .layoutWeight(1)
                .onChange((v: string): void => { this.aiApiKey = v; })
            }
            Button('✨ 启动 AI 深度融合与板书识图')
              .width('100%')
              .height(36)
              .enabled(this.busyText.length === 0)
              .backgroundColor('#1E6B4E')
              .fontColor('#FFFFFF')
              .onClick((): void => {
                if (this.aiQuestions.length === 0 || this.busyText.length > 0) {
                  this.toast('请先导入题库');
                  return;
                }
                const cfg = new AiConfig();
                cfg.baseUrl = this.aiBaseUrl;
                cfg.modelName = this.aiModelName;
                cfg.apiKey = this.aiApiKey;
                this.busyText = 'AI 正在识图并精讲各个考点…';
                AiRemoteClient.aiFuseTopics(this.aiQuestions, this.aiNotes, cfg, AiKnowledgeEngine.SCENARIOS[this.aiScenarioIdx])
                  .then((tps: KnowledgeTopic[]): void => {
                    this.aiTopics = tps;
                    this.aiActiveTopicIdx = 0;
                    this.busyText = '';
                    this.persistWorkspace();
                    this.toast(`✓ AI 精讲完成（共 ${tps.length} 个考点）`);
                  })
                  .catch((e: Error): void => {
                    this.busyText = '';
                    this.toast(`✗ AI 请求失败：${e.message}`);
                  });
              })
          }
        }
        .width('100%')
        .padding(14)
        .borderRadius(10)
        .backgroundColor(this.bgCard())

        // 2. 考点精讲 + 原生刷题自测 + 导出
        if (this.aiTopics.length > 0) {
          Column({ space: 10 }) {
            Scroll() {
              Row({ space: 8 }) {
                Button('📖 背题精讲')
                  .height(30)
                  .fontSize(11.5)
                  .backgroundColor(!this.aiQuizMode ? '#141413' : this.bgSoft())
                  .fontColor(!this.aiQuizMode ? '#FFFFFF' : this.inkPrimary())
                  .onClick((): void => { this.aiQuizMode = false; this.persistWorkspace(); })
                Button('✍️ 刷题自测')
                  .height(30)
                  .fontSize(11.5)
                  .backgroundColor(this.aiQuizMode ? '#141413' : this.bgSoft())
                  .fontColor(this.aiQuizMode ? '#FFFFFF' : this.inkPrimary())
                  .onClick((): void => { this.aiQuizMode = true; this.persistWorkspace(); })
                Button(this.aiWrongOnly ? '只看错题 ✓' : '只看错题')
                  .height(30)
                  .fontSize(11.5)
                  .backgroundColor(this.aiWrongOnly ? '#C83E2B' : this.bgSoft())
                  .fontColor(this.aiWrongOnly ? '#FFFFFF' : this.inkPrimary())
                  .onClick((): void => { this.aiWrongOnly = !this.aiWrongOnly; })
                Button('➕ 新增考点')
                  .height(30)
                  .fontSize(11.5)
                  .backgroundColor(this.bgSoft())
                  .fontColor(this.inkPrimary())
                  .onClick((): void => {
                    const newTp = new KnowledgeTopic(
                      `tp_custom_${Date.now()}`,
                      `自定义考点 ${this.aiTopics.length + 1}`,
                      '重要掌握',
                      '- **核心要点**：点击「编辑」补充老师课堂划重点内容。',
                      [],
                      [],
                      []
                    );
                    this.aiTopics = this.aiTopics.concat([newTp]);
                    this.aiActiveTopicIdx = this.aiTopics.length - 1;
                    this.editingTopic = false;
                    this.persistWorkspace();
                  })
                Button('🎲 变式题')
                  .height(30)
                  .fontSize(11.5)
                  .enabled(this.busyText.length === 0)
                  .backgroundColor(this.bgSoft())
                  .fontColor(this.inkPrimary())
                  .onClick((): void => {
                    const curIdx = Math.max(0, Math.min(this.aiActiveTopicIdx, this.aiTopics.length - 1));
                    const tp = this.aiTopics[curIdx];
                    const seeds = this.aiQuestions.filter((q: QuestionItem): boolean => tp.questionIds.includes(q.id));
                    if (seeds.length === 0) {
                      this.toast('当前考点下暂无母题');
                      return;
                    }
                    if (this.aiEngineMode === 2) {
                      const cfg = new AiConfig();
                      cfg.baseUrl = this.aiBaseUrl;
                      cfg.modelName = this.aiModelName;
                      cfg.apiKey = this.aiApiKey;
                      this.busyText = `正在围绕「${tp.name}」生成变式题…`;
                      AiRemoteClient.generateVariants(tp, seeds, cfg)
                        .then((vars: QuestionItem[]): void => {
                          this.busyText = '';
                          if (vars.length > 0) {
                            this.aiQuestions = this.aiQuestions.concat(vars);
                            tp.questionIds = tp.questionIds.concat(vars.map((v: QuestionItem): string => v.id));
                            this.aiTopics = this.aiTopics.slice();
                            this.persistWorkspace();
                            this.toast(`✓ 已新增 ${vars.length} 道变式题`);
                          }
                        })
                        .catch((e: Error): void => {
                          this.busyText = '';
                          this.toast(`✗ 生成失败：${e.message}`);
                        });
                    } else {
                      const vars = AiKnowledgeEngine.generateOfflinePracticeVariants(tp, seeds);
                      if (vars.length > 0) {
                        this.aiQuestions = this.aiQuestions.concat(vars);
                        tp.questionIds = tp.questionIds.concat(vars.map((v: QuestionItem): string => v.id));
                        this.aiTopics = this.aiTopics.slice();
                        this.persistWorkspace();
                        this.toast(`✓ 已新增 ${vars.length} 道巩固变式题`);
                      }
                    }
                  })
              }
            }.scrollable(ScrollDirection.Horizontal)

            if (this.aiQuizMode) {
              Row({ space: 8 }) {
                Text(this.computeQuizProgressLabel())
                  .fontSize(11.5)
                  .fontColor(this.jadeColor())
                  .fontWeight(FontWeight.Medium)
                Blank()
                Button('重置刷题')
                  .height(26)
                  .fontSize(11)
                  .backgroundColor(this.bgSoft())
                  .fontColor(this.inkPrimary())
                  .onClick((): void => {
                    this.quizPickMap.clear();
                    this.quizMultiDraftMap.clear();
                    this.quizSelfMarkMap.clear();
                    this.aiQuizPickedKey = `reset:${Date.now()}`;
                  })
              }.width('100%')
            }

            Scroll() {
              Row({ space: 6 }) {
                ForEach(this.aiTopics, (tp: KnowledgeTopic, idx: number) => {
                  Button(`${idx + 1}. ${tp.name} (${tp.questionIds.length})`)
                    .height(30)
                    .fontSize(11.5)
                    .backgroundColor(this.aiActiveTopicIdx === idx ? '#1E6B4E' : this.bgSoft())
                    .fontColor(this.aiActiveTopicIdx === idx ? '#FFFFFF' : this.inkPrimary())
                    .onClick((): void => {
                      this.aiActiveTopicIdx = idx;
                      this.editingTopic = false;
                      this.tutorText = '';
                    })
                }, (tp: KnowledgeTopic): string => tp.id)
              }
            }.scrollable(ScrollDirection.Horizontal)

            // 当前选中考点详情与内联编辑器
            Column({ space: 6 }) {
              Row() {
                Text(`${this.aiTopics[this.aiActiveTopicIdx].name} · ${this.aiTopics[this.aiActiveTopicIdx].importance}`)
                  .fontSize(14)
                  .fontWeight(FontWeight.Bold)
                  .fontColor(this.inkPrimary())
                  .layoutWeight(1)
                Button(this.editingTopic ? '✓ 保存' : '✏️ 编辑')
                  .height(28)
                  .fontSize(11)
                  .backgroundColor(this.editingTopic ? '#1E6B4E' : this.bgCard())
                  .fontColor(this.editingTopic ? '#FFFFFF' : this.inkPrimary())
                  .onClick((): void => {
                    const cur = this.aiTopics[this.aiActiveTopicIdx];
                    if (!this.editingTopic) {
                      this.draftTopicName = cur.name;
                      this.draftTopicImp = cur.importance;
                      this.draftTopicSummary = cur.summaryMd;
                      this.draftTopicFormulas = cur.formulas.join('\n');
                      this.editingTopic = true;
                    } else {
                      const nextList = this.aiTopics.slice();
                      const lines = this.draftTopicFormulas.split('\n').map((x: string): string => x.trim()).filter((x: string): boolean => x.length > 0);
                      nextList[this.aiActiveTopicIdx] = new KnowledgeTopic(
                        cur.id,
                        this.draftTopicName.trim() || cur.name,
                        this.draftTopicImp,
                        this.draftTopicSummary,
                        AiKnowledgeEngine.dedupeMathFormulas(lines, 10),
                        cur.noteIds,
                        cur.questionIds
                      );
                      this.aiTopics = nextList;
                      this.editingTopic = false;
                      this.toast('✓ 已保存考点修订');
                    }
                  })
              }.width('100%')

              if (this.editingTopic) {
                TextInput({ placeholder: '考点标题', text: this.draftTopicName })
                  .onChange((v: string): void => { this.draftTopicName = v; })
                TextArea({ placeholder: '考点精要（支持 Markdown）', text: this.draftTopicSummary })
                  .height(84)
                  .onChange((v: string): void => { this.draftTopicSummary = v; })
                TextArea({ placeholder: '核心公式（每行一条）', text: this.draftTopicFormulas })
                  .height(64)
                  .onChange((v: string): void => { this.draftTopicFormulas = v; })
              } else {
                Text(AiKnowledgeEngine.prettifyMathText(this.aiTopics[this.aiActiveTopicIdx].summaryMd).replace(/\*\*/g, ''))
                  .fontSize(12.5)
                  .fontColor(this.inkPrimary())
                if (this.aiTopics[this.aiActiveTopicIdx].formulas.length > 0) {
                  Text('核心公式：' + this.aiTopics[this.aiActiveTopicIdx].formulas.join(' ； '))
                    .fontSize(12)
                    .fontColor(this.jadeColor())
                    .fontWeight(FontWeight.Medium)
                }
              }
            }
            .width('100%')
            .padding(12)
            .borderRadius(8)
            .backgroundColor(this.bgSoft())

            if (this.tutorText.length > 0 && this.tutorQid.length === 0) {
              Text(`👩‍🏫 私教答疑：\n${this.tutorText}`)
                .fontSize(12)
                .fontColor(this.jadeColor())
                .padding(10)
                .width('100%')
                .borderRadius(8)
                .backgroundColor(this.bgSoft())
            }

            // 题目卡片列表（支持单选秒判、多选复选确认、主观题先看参考答案再自评 + 内联 AI 讲题）
            ForEach(
              this.aiQuestions.filter((q: QuestionItem): boolean => {
                const curIdx = Math.max(0, Math.min(this.aiActiveTopicIdx, this.aiTopics.length - 1));
                const inTp = this.aiTopics[curIdx].questionIds.includes(q.id);
                return inTp && (!this.aiWrongOnly || this.isQuestionWrong(q));
              }),
              (q: QuestionItem, qIdx: number) => {
                Column({ space: 6 }) {
                  Row({ space: 6 }) {
                    Text(`#${qIdx + 1} [${q.questionType}]`)
                      .fontSize(11.5)
                      .fontWeight(FontWeight.Bold)
                      .fontColor(this.jadeColor())
                    Blank()
                    if (this.aiQuizMode && (this.aiQuizPickedKey.length >= 0 && (this.quizPickMap.has(q.id) || this.quizSelfMarkMap.has(q.id)))) {
                      Button('↻ 重做')
                        .height(26)
                        .fontSize(11)
                        .backgroundColor(this.bgCard())
                        .fontColor(this.inkPrimary())
                        .onClick((): void => {
                          this.quizPickMap.delete(q.id);
                          this.quizMultiDraftMap.delete(q.id);
                          this.quizSelfMarkMap.delete(q.id);
                          this.revealedOpenQids = this.revealedOpenQids.filter((x: string): boolean => x !== q.id);
                          this.aiQuizPickedKey = `redo:${q.id}:${Date.now()}`;
                          this.persistWorkspace();
                        })
                    }
                    Button('✨ AI 讲透')
                      .height(26)
                      .fontSize(11)
                      .backgroundColor(this.bgCard())
                      .fontColor(this.inkPrimary())
                      .onClick((): void => {
                        const curIdx = Math.max(0, Math.min(this.aiActiveTopicIdx, this.aiTopics.length - 1));
                        const tp = this.aiTopics[curIdx];
                        this.tutorQid = q.id;
                        if (this.aiEngineMode === 2) {
                          const cfg = new AiConfig();
                          cfg.baseUrl = this.aiBaseUrl;
                          cfg.modelName = this.aiModelName;
                          cfg.apiKey = this.aiApiKey;
                          this.tutorText = '✨ 正在请求 AI 助教精讲本题…';
                          const p = `请用通俗清晰的大白话讲解这道题并指出避坑点：\n【所属考点】${tp.name}\n【题干】${Integrity.htmlToPlainText(q.subjectHtml)}\n【参考答案】${Integrity.htmlToPlainText(q.answer)}`;
                          AiRemoteClient.chatCompletion(cfg, p, '', false)
                            .then((ans: string): void => {
                              this.tutorText = AiKnowledgeEngine.prettifyMathText(ans) || AiKnowledgeEngine.buildOfflineTutorExplanation(q, tp);
                            })
                            .catch((): void => {
                              this.tutorText = AiKnowledgeEngine.buildOfflineTutorExplanation(q, tp);
                            });
                        } else {
                          this.tutorText = AiKnowledgeEngine.buildOfflineTutorExplanation(q, tp);
                        }
                      })
                  }.width('100%')

                  Text(AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.subjectHtml)))
                    .fontSize(13)
                    .fontColor(this.inkPrimary())

                  ForEach(q.options, (opt: QuestionOption, oIdx: number) => {
                    Button(`${String.fromCharCode(65 + oIdx)}. ${AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(opt.html))}`)
                      .width('100%')
                      .fontSize(12)
                      .backgroundColor(this.optionButtonBg(q, opt, oIdx))
                      .fontColor(this.inkPrimary())
                      .onClick((): void => {
                        if (!this.aiQuizMode) {
                          return;
                        }
                        const isMulti = q.questionType.includes('多选') || q.options.filter((x: QuestionOption): boolean => x.isTrue).length > 1;
                        if (!isMulti) {
                          this.quizPickMap.set(q.id, [oIdx]);
                          this.aiQuizPickedKey = `${q.id}:${oIdx}:${Date.now()}`;
                          this.persistWorkspace();
                        } else if (!this.quizPickMap.has(q.id)) {
                          const cur = (this.quizMultiDraftMap.get(q.id) || []).slice();
                          const pos = cur.indexOf(oIdx);
                          if (pos >= 0) {
                            cur.splice(pos, 1);
                          } else {
                            cur.push(oIdx);
                          }
                          this.quizMultiDraftMap.set(q.id, cur);
                          this.aiQuizPickedKey = `draft:${q.id}:${cur.join(',')}:${Date.now()}`;
                        }
                      })
                  }, (_o: QuestionOption, idx: number): string => `${q.id}_opt_${idx}`)

                  if (
                    this.aiQuizMode &&
                    q.options.length > 0 &&
                    (q.questionType.includes('多选') || q.options.filter((x: QuestionOption): boolean => x.isTrue).length > 1) &&
                    !(this.aiQuizPickedKey.length >= 0 && this.quizPickMap.has(q.id))
                  ) {
                    Button('确认多选答案')
                      .height(30)
                      .fontSize(11.5)
                      .backgroundColor('#141413')
                      .fontColor('#FFFFFF')
                      .onClick((): void => {
                        const draft = (this.quizMultiDraftMap.get(q.id) || []).slice().sort((a: number, b: number): number => a - b);
                        if (draft.length > 0) {
                          this.quizPickMap.set(q.id, draft);
                          this.aiQuizPickedKey = `sub:${q.id}:${Date.now()}`;
                          this.persistWorkspace();
                        } else {
                          this.toast('请先勾选至少一个选项');
                        }
                      })
                  }

                  if (
                    this.aiQuizMode &&
                    q.options.length === 0 &&
                    !(this.aiQuizPickedKey.length >= 0 && this.quizSelfMarkMap.has(q.id))
                  ) {
                    if (!this.revealedOpenQids.includes(q.id)) {
                      Button('👁 查看参考答案')
                        .height(30)
                        .fontSize(11.5)
                        .backgroundColor('#141413')
                        .fontColor('#FFFFFF')
                        .onClick((): void => {
                          this.revealedOpenQids = this.revealedOpenQids.concat([q.id]);
                        })
                    } else {
                      Row({ space: 8 }) {
                        Button('✅ 我答对了')
                          .height(30)
                          .fontSize(11.5)
                          .backgroundColor('#EBF7F1')
                          .fontColor('#1E6B4E')
                          .onClick((): void => {
                            this.quizSelfMarkMap.set(q.id, true);
                            this.aiQuizPickedKey = `ok:${q.id}:${Date.now()}`;
                            this.persistWorkspace();
                          })
                        Button('❌ 记入待复习')
                          .height(30)
                          .fontSize(11.5)
                          .backgroundColor('#FDF0EE')
                          .fontColor('#C83E2B')
                          .onClick((): void => {
                            this.quizSelfMarkMap.set(q.id, false);
                            this.aiQuizPickedKey = `bad:${q.id}:${Date.now()}`;
                            this.persistWorkspace();
                          })
                      }
                    }
                  }

                  if (
                    !this.aiQuizMode ||
                    (q.options.length === 0 && this.revealedOpenQids.includes(q.id)) ||
                    (this.aiQuizPickedKey.length >= 0 && (this.quizPickMap.has(q.id) || this.quizSelfMarkMap.has(q.id)))
                  ) {
                    Text(`答案：${AiKnowledgeEngine.prettifyMathText(Integrity.htmlToPlainText(q.answer))}`)
                      .fontSize(12)
                      .fontWeight(FontWeight.Bold)
                      .fontColor('#C83E2B')
                  }

                  if (this.tutorQid === q.id && this.tutorText.length > 0) {
                    Text(`👩‍🏫 私教精讲：\n${this.tutorText}`)
                      .fontSize(12)
                      .fontColor(this.jadeColor())
                      .padding(8)
                      .width('100%')
                      .borderRadius(6)
                      .backgroundColor(this.bgCard())
                  }
                }
                .width('100%')
                .padding(12)
                .borderRadius(8)
                .backgroundColor(this.bgSoft())
              },
              (q: QuestionItem): string => q.id
            )

            // 导出按钮组
            Flex({ wrap: FlexWrap.Wrap }) {
              Button('导出交互刷题网页 (.html)')
                .height(34)
                .fontSize(11.5)
                .margin({ right: 8, bottom: 8 })
                .backgroundColor('#141413')
                .fontColor('#FFFFFF')
                .onClick((): void => {
                  const bytes = AiKnowledgeEngine.exportInteractiveQuizHtml(this.aiTitle, this.aiTopics, this.aiQuestions);
                  this.saveBytesToAppAndPicker(`${Integrity.safeArchiveSegment(this.aiTitle)}_交互刷题.html`, bytes, true);
                })
              Button('导出 Word (.docx)')
                .height(34)
                .fontSize(11.5)
                .margin({ right: 8, bottom: 8 })
                .backgroundColor('#1E6B4E')
                .fontColor('#FFFFFF')
                .onClick((): void => {
                  const bytes = AiKnowledgeEngine.exportFusedDocx(this.aiTitle, this.aiTopics, this.aiQuestions);
                  this.saveBytesToAppAndPicker(`${Integrity.safeArchiveSegment(this.aiTitle)}_融合讲义.docx`, bytes, true);
                })
              Button('导出双表 Excel (.xlsx)')
                .height(34)
                .fontSize(11.5)
                .margin({ right: 8, bottom: 8 })
                .backgroundColor(this.bgSoft())
                .fontColor(this.inkPrimary())
                .onClick((): void => {
                  const bytes = AiKnowledgeEngine.exportFusedXlsx(this.aiTitle, this.aiTopics, this.aiQuestions);
                  this.saveBytesToAppAndPicker(`${Integrity.safeArchiveSegment(this.aiTitle)}_考点双表.xlsx`, bytes, true);
                })
              Button('导出 Markdown (.md)')
                .height(34)
                .fontSize(11.5)
                .margin({ right: 8, bottom: 8 })
                .backgroundColor(this.bgSoft())
                .fontColor(this.inkPrimary())
                .onClick((): void => {
                  const bytes = AiKnowledgeEngine.exportFusedMarkdown(this.aiTitle, this.aiTopics, this.aiQuestions);
                  this.saveBytesToAppAndPicker(`${Integrity.safeArchiveSegment(this.aiTitle)}_融合讲义.md`, bytes, true);
                })
              Button('导出知识图谱 (.json)')
                .height(34)
                .fontSize(11.5)
                .margin({ bottom: 8 })
                .backgroundColor(this.bgSoft())
                .fontColor(this.inkPrimary())
                .onClick((): void => {
                  const bytes = AiKnowledgeEngine.exportKnowledgeGraphJson(this.aiTitle, this.aiTopics, this.aiQuestions, this.aiNotes);
                  this.saveBytesToAppAndPicker(`${Integrity.safeArchiveSegment(this.aiTitle)}_知识图谱.json`, bytes, true);
                })
            }
          }
          .width('100%')
          .padding(14)
          .borderRadius(10)
          .backgroundColor(this.bgCard())
        }
      }
      .padding(14)
      if (this.busyText.length > 0) {
        Column() {
          Column({ space: 10 }) {
            LoadingProgress().width(36).height(36).color(this.jadeColor())
            Text(this.busyText)
              .fontSize(13)
              .fontWeight(FontWeight.Medium)
              .fontColor(this.inkPrimary())
              .textAlign(TextAlign.Center)
          }
          .padding(20)
          .borderRadius(12)
          .backgroundColor(this.bgCard())
          .width(260)
        }
        .width('100%')
        .height('100%')
        .justifyContent(FlexAlign.Center)
        .alignItems(HorizontalAlign.Center)
        .backgroundColor('#66000000')
      }
    }
    .width('100%')
    .height('100%')
  }

  @Builder
  buildLogsTab() {
    Column({ space: 8 }) {
      Row() {
        Text('运行与完整性审校日志')
          .fontSize(14)
          .fontWeight(FontWeight.Bold)
          .fontColor(this.inkPrimary())
        Blank()
        Button('清空')
          .height(28)
          .fontSize(11.5)
          .backgroundColor(this.bgSoft())
          .fontColor(this.inkPrimary())
          .onClick((): void => { this.logs = []; })
      }.width('100%')

      List({ space: 6 }) {
        ForEach(this.logs, (line: string, idx: number) => {
          ListItem() {
            Text(line)
              .fontSize(11.5)
              .fontColor(line.includes('✗') ? '#C83E2B' : this.inkMuted())
          }
        }, (_l: string, idx: number): string => String(idx))
      }
      .layoutWeight(1)
      .width('100%')
    }
    .padding(14)
    .width('100%')
    .height('100%')
  }

  @Builder
  buildArchiveTab() {
    Column({ space: 10 }) {
      Text(`我的导出成稿（共 ${this.savedExports.length} 份）`)
        .fontSize(14)
        .fontWeight(FontWeight.Bold)
        .fontColor(this.inkPrimary())
      List({ space: 8 }) {
        ForEach(this.savedExports, (item: SavedExportItem) => {
          ListItem() {
            Row({ space: 10 }) {
              Text(item.ext)
                .fontSize(10.5)
                .fontWeight(FontWeight.Bold)
                .padding({ left: 8, right: 8, top: 4, bottom: 4 })
                .borderRadius(4)
                .backgroundColor(this.bgSoft())
                .fontColor(this.inkPrimary())
              Column() {
                Text(item.name).fontSize(13).fontWeight(FontWeight.Medium).fontColor(this.inkPrimary()).maxLines(1)
                Text(`${item.sizeKb} KB`).fontSize(11).fontColor(this.inkMuted())
              }.alignItems(HorizontalAlign.Start).layoutWeight(1)
              Button('另存系统文件')
                .height(30)
                .fontSize(11.5)
                .backgroundColor('#1E6B4E')
                .fontColor('#FFFFFF')
                .onClick((): void => {
                  try {
                    const f = fileIo.openSync(item.path, fileIo.OpenMode.READ_ONLY);
                    try {
                      const st = fileIo.statSync(f.fd);
                      const buf = new ArrayBuffer(st.size);
                      fileIo.readSync(f.fd, buf);
                      this.saveBytesToAppAndPicker(item.name, new Uint8Array(buf), true);
                    } finally {
                      fileIo.closeSync(f);
                    }
                  } catch (_e) {
                    this.toast('✗ 读取归档文件失败');
                  }
                })
            }
            .width('100%')
            .padding(12)
            .borderRadius(8)
            .backgroundColor(this.bgCard())
          }
        }, (it: SavedExportItem): string => it.path)
      }
      .layoutWeight(1)
      .width('100%')
    }
    .padding(14)
    .width('100%')
    .height('100%')
  }
}
