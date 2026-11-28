# Tomatis 双问卷评估系统（精简版 + 完整版二合一）

本仓库通过 GitHub Pages 静态托管 Tomatis 双问卷评估与筛查系统。**所有客户填写与评估数据仅保存在本地浏览器 `localStorage` 中，不上传至 GitHub 或任何第三方服务器。**

## 线上访问入口（GitHub Pages）

开启 GitHub Pages 后访问地址为 `https://mandel1984.github.io/TM-assessment/`：

- **双入口主界面（训练师 / iPad 添加至主屏幕）**：`https://mandel1984.github.io/TM-assessment/`
- **精简版客户扫码填写页（14 题快筛）**：`https://mandel1984.github.io/TM-assessment/?mode=lite&fill=1`
- **完整版客户扫码填写页（SR 必答 + 可选 ER）**：`https://mandel1984.github.io/TM-assessment/?mode=full&fill=1`

## iPad 使用方法

1. 在 iPad 上使用 **Safari** 打开主界面地址；
2. 点击右上角分享按钮 → **添加到主屏幕**，即可像原生 App 一样全屏运行，并可直接调用摄像头扫描客户手机生成的「结果二维码」；
3. 在主界面点击 **「生成 iPad 双码屏保海报」**，保存高清 PNG 设为 iPad 锁屏壁纸，客户微信/相机扫码即可直接填写。

## 目录结构与迭代构建

```text
TM-assessment/
├── index.html              # GitHub Pages 发布入口（由脚本自动生成的二合一单文件）
├── .nojekyll               # 禁用 Jekyll 处理
└── src/
    ├── build_combined.py   # 构建脚本：将精简版、完整版与离线二维码库合并为 index.html
    ├── lite/               # 精简版（14 题快速筛查）源码
    ├── full/               # 完整版（SR + ER 全面发展评估）源码与依赖
    └── qrlibs/             # 离线二维码编解码库（qrcode-generator / jsQR）
```

修改 `src/` 下任意源码后，在仓库根目录运行：

```bash
python src/build_combined.py
```

重新生成 `index.html`，提交并 `git push` 后，GitHub Pages 约 1–2 分钟自动生效。
