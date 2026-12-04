export {};

declare global {
  interface Window {
    assetfinder: {
      engine: { baseUrl: string; token: string };
      platform: string;
      pickFolder: () => Promise<string | null>;
      pickImage: () => Promise<{ name: string; data: ArrayBuffer } | null>;
      revealPath: (path: string) => Promise<void>;
    };
  }
}