import type { EngineInfo } from "./api";

export interface SpineSource {
  id: string;
  primary_path: string;
}

export interface SpineFileUrls {
  atlasUrl: string;
  skeletonUrl: string;
  isBinary: boolean;
}

const PREFERRED_ANIMATION = /^(idle|run|walk|default|open|show|appear)/i;

export function spineFileUrls(engine: EngineInfo, source: SpineSource): SpineFileUrls {
  const base = `${engine.baseUrl}/api/assets/${source.id}/spine/${engine.token}`;
  return {
    atlasUrl: `${base}/atlas`,
    skeletonUrl: `${base}/skeleton`,
    isBinary: source.primary_path.toLowerCase().endsWith(".skel"),
  };
}

export function preferredSpineAnimation(names: string[]): string | undefined {
  return names.find((name) => PREFERRED_ANIMATION.test(name)) ?? names[0];
}

export interface StopableSpinePlayer {
  stopRendering?: () => void;
  context?: { gl?: { getExtension: (name: string) => unknown } };
}

export function stopSpinePlayer(player: StopableSpinePlayer | null): void {
  player?.stopRendering?.();
  const extension = player?.context?.gl?.getExtension("WEBGL_lose_context") as
    | { loseContext?: () => void }
    | undefined;
  extension?.loseContext?.();
}
