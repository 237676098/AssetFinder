# Spine Render Service

离线渲染 Spine 3.8 骨架，为 AssetFinder 生成“骨架组装后的默认姿态图”，避免把 atlas 合图当作素材视觉。

## 用法

```bash
npm install
npm run smoke      # 合成骨架冒烟测试
node server.mjs    # stdio JSON-RPC：每行一个渲染请求
```

请求：

```json
{
  "id": "job-1",
  "jsonPath": "D:/assets/hero.json",
  "atlasPath": "D:/assets/hero.atlas",
  "outPath": "D:/cache/renders/hero.png",
  "size": 512,
  "animation": null,
  "time": null
}
```

- 默认选择 `idle/run/walk/default/open`，否则第一个动画；取时长 20% 的代表帧。
- 输出 512×512 透明 PNG。
- 支持 `.atlas` 与 `.atlas.txt`。
- 当前只支持 Spine 3.8；真实素材库 870 个 Spine 全部为 3.8。

## 实现

- `vendor/spine-canvas-3.8.js`：官方 Spine 3.8 Canvas 运行时（含许可证头）。
- `@napi-rs/canvas`：Node 端 Canvas 2D 实现。
- 纹理页按 atlas 自动加载，不依赖浏览器或 Electron。

## 许可证

Spine Runtimes 受 **Spine Runtimes License** 约束。集成或再分发时必须保留 `vendor/spine-canvas-3.8.js` 顶部的许可证与版权声明；每个使用者需自行获取 Spine Editor 许可。

参考：https://esotericsoftware.com/spine-editor-license