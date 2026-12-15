import type { ActivitySnapshot, ActivityTask } from "../../../../shared/types";
import { kindLabel, phaseLabel, stateLabel } from "./activityLabels";

function formatCount(value: number): string {
  return new Intl.NumberFormat("zh-CN").format(value);
}

function formatScanCount(value: number): string {
  if (value >= 10000) {
    return `${(value / 10000).toFixed(1).replace(/\.0$/, "")} 万`;
  }
  return formatCount(value);
}

export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${hours} 小时 ${minutes} 分`;
  }
  if (minutes > 0) {
    return `${minutes} 分 ${secs} 秒`;
  }
  return `${secs} 秒`;
}

export function formatEta(task: ActivityTask, now: number): string {
  if (
    task.state !== "running" ||
    task.phase_started_at === null ||
    task.total === null ||
    task.done <= 0 ||
    task.total <= task.done
  ) {
    return "";
  }
  const elapsed = now - task.phase_started_at;
  if (elapsed <= 0) {
    return "";
  }
  const remaining = (elapsed * (task.total - task.done)) / task.done;
  return `预计剩余 ${formatDuration(remaining)}`;
}

export function formatElapsed(task: ActivityTask, now: number): string {
  const start = task.started_at;
  if (start === null) {
    return "";
  }
  return `已用 ${formatDuration(now - start)}`;
}

function progressText(task: ActivityTask): string {
  if (task.done <= 0 && !task.total) {
    return "";
  }
  if (task.total && task.total > 0) {
    return `${formatCount(task.done)} / ${formatCount(task.total)}`;
  }
  return formatCount(task.done);
}

function taskSummary(task: ActivityTask): string {
  const count = progressText(task);

  if (task.kind === "index_scan") {
    if (task.phase === "discover") {
      return task.done > 0
        ? `正在扫描目录 · ${formatScanCount(task.done)}文件`
        : "正在扫描目录…";
    }
    if (task.phase === "process") {
      return count ? `正在索引 ${count}` : "正在索引素材…";
    }
    if (task.phase === "finalize") {
      return "正在整理索引…";
    }
  }

  if (task.kind === "model_prepare" || task.kind === "vlm_prepare") {
    if (task.phase === "download") {
      if (task.step === "verify") {
        return "正在校验模型文件…";
      }
      const percent =
        task.total && task.total > 0
          ? Math.round((task.done / task.total) * 100)
          : null;
      return percent !== null
        ? `正在下载模型 ${percent}%`
        : "正在下载模型…";
    }
    if (task.phase === "load") {
      return "正在加载语义模型…";
    }
  }

  if (task.kind === "embedding_backfill") {
    return count ? `正在补算向量 ${count}` : "正在补算素材向量…";
  }

  if (task.kind === "vlm_annotate") {
    if (task.phase === "start_runtime") {
      return "正在启动视觉模型…";
    }
    if (task.phase === "annotate") {
      return count ? `正在标注 ${count}` : "正在标注素材…";
    }
    if (task.phase === "flush") {
      return "正在写入标注向量…";
    }
  }

  return task.phase ? `正在${phaseLabel(task.phase)}…` : kindLabel(task.kind);
}

export interface ActivitySummary {
  header: string;
  statusBar: string;
  runningCount: number;
  hasFailure: boolean;
}

export function summarizeActivity(
  snapshot: ActivitySnapshot,
  now = Date.now() / 1000,
): ActivitySummary {
  const active = snapshot.active;
  const runningCount = active.filter(
    (task) => task.state === "running" || task.state === "canceling",
  ).length;
  const hasFailure = snapshot.recent.some((task) => task.state === "failed");
  const primary = active[0];

  if (!primary) {
    const last = snapshot.recent[0];
    let statusBar = "引擎空闲";
    if (last?.kind === "index_scan") {
      statusBar =
        last.state === "succeeded"
          ? `引擎空闲 · 上次索引 ${formatCount(last.done)} 个素材`
          : `引擎空闲 · 上次索引${stateLabel(last.state)}`;
    } else if (last) {
      statusBar = `引擎空闲 · 上次${kindLabel(last.kind)}${stateLabel(last.state)}`;
    }
    return { header: "引擎空闲", statusBar, runningCount: 0, hasFailure };
  }

  let header: string;
  if (primary.state === "paused") {
    header = "已暂停";
  } else if (primary.state === "queued") {
    header = "排队中";
  } else {
    header = taskSummary(primary);
    const eta = formatEta(primary, now);
    if (eta) {
      header = `${header} · ${eta}`;
    }
  }
  if (active.length > 1) {
    header = `${header} · 共 ${active.length} 项`;
  }

  return { header, statusBar: header, runningCount, hasFailure };
}