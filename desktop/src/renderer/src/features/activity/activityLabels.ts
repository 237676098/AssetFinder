import type { ActivityTask } from "../../../../shared/types";

const KIND_LABELS: Record<string, string> = {
  index_scan: "索引素材库",
  model_prepare: "准备语义模型",
  embedding_backfill: "补算素材向量",
  vlm_prepare: "准备视觉模型",
  vlm_annotate: "视觉语义标注",
};

const PHASE_LABELS: Record<string, string> = {
  discover: "扫描目录",
  process: "处理素材",
  finalize: "整理索引",
  download: "下载模型",
  load: "加载模型",
  encode: "补算向量",
  start_runtime: "启动视觉模型",
  annotate: "标注素材",
  flush: "写入向量",
};

const STEP_LABELS: Record<string, string> = {
  download: "下载文件",
  verify: "校验文件",
  parse: "解析素材",
  thumbnail: "生成缩略图",
  spine_render: "渲染 Spine",
  embed: "生成向量",
  save: "写入索引",
  cleanup: "清理失效索引",
  optimize: "整理向量库",
  infer: "识别语义",
  caption_embed: "生成标注向量",
};

const STATE_LABELS: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  paused: "已暂停",
  canceling: "正在停止",
  succeeded: "已完成",
  failed: "失败",
  canceled: "已取消",
};

const TRIGGER_LABELS: Record<string, string> = {
  startup: "启动时",
  workspace_added: "添加素材库",
  workspace_enabled: "启用素材库",
  watcher: "文件变化",
  manual: "手动",
  model_ready: "模型就绪",
};

function label(table: Record<string, string>, key: string | null, fallback: string) {
  if (!key) {
    return fallback;
  }
  return table[key] ?? key;
}

export function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind;
}

export function taskTitle(task: ActivityTask): string {
  const base = kindLabel(task.kind);
  return task.subject_name ? `${base} · ${task.subject_name}` : base;
}

export function phaseLabel(phase: string | null): string {
  return label(PHASE_LABELS, phase, "准备中");
}

export function stepLabel(step: string | null): string {
  return step ? (STEP_LABELS[step] ?? step) : "";
}

export function stateLabel(state: string): string {
  return STATE_LABELS[state] ?? state;
}

export function triggerLabel(trigger: string): string {
  return TRIGGER_LABELS[trigger] ?? trigger;
}