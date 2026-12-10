import type { McpInfo } from "../shared/types";

export {};

declare global {
  interface Window {
    assetfinder: {
      engine: { baseUrl: string; token: string };
      platform: string;
      pickFolder: () => Promise<string | null>;
      revealPath: (path: string) => Promise<void>;
      mcpInfo: () => Promise<McpInfo>;
    };
  }
}