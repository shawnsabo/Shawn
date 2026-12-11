/**
 * 知卷 · AI 备考工坊 (ZhiJuan Studio v6.0.0) — HarmonyOS NEXT ArkTS 强类型数据模型
 */

export class QuestionOption {
  isTrue: boolean = false;
  html: string = '';

  constructor(isTrue: boolean = false, html: string = '') {
    this.isTrue = isTrue;
    this.html = html;
  }
}

export class QuestionItem {
  id: string = '';
  questionType: string = '单选题';
  subjectHtml: string = '';
  answer: string = '';
  hasOptions: boolean = false;
  options: QuestionOption[] = [];
  subjectName: string = '未分类学科';
  chapterName: string = '未分类章节';
  analysisHtml: string = '';
  isChoice: boolean = false;

  constructor(
    id: string = '',
    questionType: string = '单选题',
    subjectHtml: string = '',
    answer: string = '',
    hasOptions: boolean = false,
    options: QuestionOption[] = [],
    subjectName: string = '未分类学科',
    chapterName: string = '未分类章节',
    analysisHtml: string = '',
    isChoice: boolean = false
  ) {
    this.id = id;
    this.questionType = questionType;
    this.subjectHtml = subjectHtml;
    this.answer = answer;
    this.hasOptions = hasOptions;
    this.options = options;
    this.subjectName = subjectName;
    this.chapterName = chapterName;
    this.analysisHtml = analysisHtml;
    this.isChoice = isChoice;
  }
}

export class PracticeItem {
  id: number = 0;
  courseId: string = '';
  practiseId: string = '';
  teacherId: string = '';
  lessonName: string = '';
  practiceName: string = '';
  teacherName: string = '';
  finishTime: string = '';
  questionCount: number = 0;

  constructor(
    id: number = 0,
    courseId: string = '',
    practiseId: string = '',
    teacherId: string = '',
    lessonName: string = '',
    practiceName: string = '',
    teacherName: string = '',
    finishTime: string = '',
    questionCount: number = 0
  ) {
    this.id = id;
    this.courseId = courseId;
    this.practiseId = practiseId;
    this.teacherId = teacherId;
    this.lessonName = lessonName;
    this.practiceName = practiceName;
    this.teacherName = teacherName;
    this.finishTime = finishTime;
    this.questionCount = questionCount;
  }
}

export class ChapterItem {
  id: string = '';
  courseId: string = '';
  name: string = '';

  constructor(id: string = '', courseId: string = '', name: string = '') {
    this.id = id;
    this.courseId = courseId;
    this.name = name;
  }
}

export class QuestionTypeItem {
  questionTypeId: string = '';
  id: string = '';
  name: string = '';

  constructor(questionTypeId: string = '', id: string = '', name: string = '') {
    this.questionTypeId = questionTypeId;
    this.id = id;
    this.name = name;
  }
}

export class PlatformPreset {
  key: string = '';
  label: string = '';
  url: string = '';

  constructor(key: string, label: string, url: string) {
    this.key = key;
    this.label = label;
    this.url = url;
  }
}

export class NoteItem {
  id: string = '';
  title: string = '';
  sourceType: string = 'md';
  rawText: string = '';
  imageDataUri: string = '';
  ocrSummary: string = '';
  formulas: string[] = [];
  keyPoints: string[] = [];
  suggestedTopic: string = '';

  constructor(
    id: string = '',
    title: string = '',
    sourceType: string = 'md',
    rawText: string = '',
    imageDataUri: string = '',
    ocrSummary: string = '',
    formulas: string[] = [],
    keyPoints: string[] = [],
    suggestedTopic: string = ''
  ) {
    this.id = id;
    this.title = title;
    this.sourceType = sourceType;
    this.rawText = rawText;
    this.imageDataUri = imageDataUri;
    this.ocrSummary = ocrSummary;
    this.formulas = formulas;
    this.keyPoints = keyPoints;
    this.suggestedTopic = suggestedTopic;
  }
}

export class KnowledgeTopic {
  id: string = '';
  name: string = '';
  importance: string = '核心高频';
  summaryMd: string = '';
  formulas: string[] = [];
  noteIds: string[] = [];
  questionIds: string[] = [];

  constructor(
    id: string = '',
    name: string = '',
    importance: string = '核心高频',
    summaryMd: string = '',
    formulas: string[] = [],
    noteIds: string[] = [],
    questionIds: string[] = []
  ) {
    this.id = id;
    this.name = name;
    this.importance = importance;
    this.summaryMd = summaryMd;
    this.formulas = formulas;
    this.noteIds = noteIds;
    this.questionIds = questionIds;
  }
}

export class PreprocessSummary {
  questionCount: number = 0;
  nearDuplicateCount: number = 0;
  noteCount: number = 0;
  imageNoteCount: number = 0;
  formulaCount: number = 0;
  keyPhrases: string[] = [];
  summaryLine: string = '等待导入题库或课堂笔记/板书照片';
}

export class AiScenarioSpec {
  key: string = 'standard';
  badge: string = '';
  role: string = '';
  instruction: string = '';

  constructor(key: string, badge: string, role: string, instruction: string) {
    this.key = key;
    this.badge = badge;
    this.role = role;
    this.instruction = instruction;
  }
}

export class WebAssistantSpec {
  key: string = '';
  label: string = '';
  url: string = '';

  constructor(key: string, label: string, url: string) {
    this.key = key;
    this.label = label;
    this.url = url;
  }
}

export class AiProviderSpec {
  key: string = '';
  label: string = '';
  baseUrl: string = '';
  defaultModel: string = '';

  constructor(key: string, label: string, baseUrl: string, defaultModel: string) {
    this.key = key;
    this.label = label;
    this.baseUrl = baseUrl;
    this.defaultModel = defaultModel;
  }
}

export class AiConfig {
  presetKey: string = 'lan_zhijuan';
  baseUrl: string = 'http://192.168.1.100:11434/v1';
  apiKey: string = '';
  modelName: string = 'qwen3_1.7b';
}

export class SavedExportItem {
  name: string = '';
  path: string = '';
  ext: string = '';
  sizeKb: number = 0;

  constructor(name: string, path: string, ext: string, sizeKb: number) {
    this.name = name;
    this.path = path;
    this.ext = ext;
    this.sizeKb = sizeKb;
  }
}
