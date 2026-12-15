import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import type { ActivitySnapshot } from "../../../../shared/types";
import { buildApiUrl, buildSseUrl } from "../../../../shared/api";

export type TaskAction = "pause" | "resume" | "cancel";

interface ActivityContextValue {
  activity: ActivitySnapshot;
  dataVersion: number;
  runAction: (taskId: string, action: TaskAction) => Promise<void>;
}

const EMPTY: ActivitySnapshot = { active: [], recent: [] };

const ActivityContext = createContext<ActivityContextValue | null>(null);

export function ActivityProvider({ children }: { children: ReactNode }) {
  const [activity, setActivity] = useState<ActivitySnapshot>(EMPTY);
  const [dataVersion, setDataVersion] = useState(0);
  const activityRef = useRef(activity);
  const receivedEvent = useRef(false);
  const refreshTimer = useRef<number | null>(null);

  useEffect(() => {
    const engine = window.assetfinder.engine;
    let disposed = false;

    void fetch(buildApiUrl(engine.baseUrl, "/api/activity", engine.token))
      .then((response) => response.json())
      .then((snapshot: ActivitySnapshot) => {
        if (disposed || receivedEvent.current) {
          return;
        }
        activityRef.current = snapshot;
        setActivity(snapshot);
      })
      .catch(() => {});

    const source = new EventSource(buildSseUrl(engine.baseUrl, engine.token));
    source.onmessage = (event) => {
      const payload = JSON.parse(event.data);
      if (payload.type === "activity") {
        receivedEvent.current = true;
        const next = payload.data as ActivitySnapshot;
        const previous = new Set(activityRef.current.active.map((task) => task.id));
        const current = new Set(next.active.map((task) => task.id));
        const finished = [...previous].some((taskId) => !current.has(taskId));
        activityRef.current = next;
        setActivity(next);
        if (finished) {
          if (refreshTimer.current !== null) {
            window.clearTimeout(refreshTimer.current);
            refreshTimer.current = null;
          }
          setDataVersion((value) => value + 1);
        }
        return;
      }
      if (payload.type !== "asset_changed" || refreshTimer.current !== null) {
        return;
      }
      // 索引期间每个资产都会发 asset_changed，合并成每秒一次刷新。
      refreshTimer.current = window.setTimeout(() => {
        refreshTimer.current = null;
        setDataVersion((value) => value + 1);
      }, 1000);
    };

    return () => {
      disposed = true;
      source.close();
      if (refreshTimer.current !== null) {
        window.clearTimeout(refreshTimer.current);
        refreshTimer.current = null;
      }
    };
  }, []);

  const runAction = async (taskId: string, action: TaskAction): Promise<void> => {
    const engine = window.assetfinder.engine;
    const response = await fetch(`${engine.baseUrl}/api/activity/${taskId}/${action}`, {
      method: "POST",
      headers: { "X-AssetFinder-Token": engine.token },
    });
    if (!response.ok) {
      throw new Error(await response.text());
    }
  };

  return (
    <ActivityContext.Provider value={{ activity, dataVersion, runAction }}>
      {children}
    </ActivityContext.Provider>
  );
}

export function useActivity(): ActivityContextValue {
  const value = useContext(ActivityContext);
  if (!value) {
    throw new Error("useActivity 必须在 ActivityProvider 内使用");
  }
  return value;
}