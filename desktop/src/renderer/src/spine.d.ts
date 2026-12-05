export {};

declare global {
  interface SpinePlayerLike {
    setAnimation: (name: string, loop?: boolean) => void;
    play: () => void;
    pause: () => void;
  }

  interface Window {
    spine: {
      SpinePlayer: new (
        parent: string | HTMLElement,
        config: Record<string, unknown>,
      ) => SpinePlayerLike;
    };
  }
}
