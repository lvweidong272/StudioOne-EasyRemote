# StudioOne-EasyRemote

专为 **PreSonus Studio One 6 / 7 / 8** 与 **Fender Studio Pro** 声卡机架打造的 **零焦点抢占无线控制台 + 游戏悬浮顶栏**。

无需触碰电脑鼠标、不打断全屏窗口化游戏（如《无畏契约》等），即可通过 **iPad / 手机浏览器** 或 **Windows 顶部悬浮条** 实时双向控制机架的 **内放开关（伴奏发给别人）**、**人声效果轨监听切换** 与 **0 dB 校准音量推子**。

---

## 界面预览

### 1. Windows 无边框游戏悬浮顶栏（零焦点抢占）

![Windows 游戏悬浮顶栏效果](docs/images/game-overlay.png)

### 2. iPad / 手机 / 桌面无线网页控制台

![网页控制台主界面](docs/images/web-console.png)

### 3. 32 轨智能识别与显示 / 隐藏管理

![32 轨智能识别与轨道管理](docs/images/track-manager.png)

---

## 核心特性

- **原生双向 MIDI 控制面（支持最多 32 轨）**
  - 内置 `StudioOneRackRemote` 原生 `JSControlSurfaceDevice` 控制面，支持中文轨道名 / 发送槽名 UTF-16 SysEx 实时双向同步。
  - 完全兼容 **Studio One 6 / 7 / 8** 及 **Fender Studio Pro**。
- **一键环境检测与自动安装向导 (`setup.py`)**
  - 自动检测 Python 与 `Pillow` 依赖（可选自动 `pip install`）。
  - 实测检测 `loopMIDI`（`teVirtualMIDI64.dll`）虚拟 MIDI 驱动是否真正可用，缺失时支持 `winget` 一键安装。
  - 自动扫描全盘、注册表与运行中进程，识别 Studio One 6/7/8 与 Fender Studio Pro 安装路径并自动写入控制面（`Program Files` 目录自动请求 UAC 权限），也支持绿色版手动粘贴路径。
  - 一键检测并放行 Windows 防火墙局域网端口。
- **多轨智能识别 + 可视化隐藏 / 绑定管理**
  - 工程有十几、二十几条轨道时，自动智能区分 **伴奏轨 / 人声效果轨 / 混响 FX 总线轨**，默认隐藏 FX / 混响 / 监听轨。
  - 在网页端「⚙ 轨道管理」中支持：
    - 搜索与一键隐藏 / 强制显示任意轨道（网页端与游戏顶栏实时同步）；
    - 一键智能识别重置；
    - 自定义绑定任意轨道 + Send 槽位（Slot 1 / Slot 2）作为 **内放开关（别人听到）**；
    - 极性反转开关、单选互斥 / 多轨叠加切换、一键闭麦。
- **游戏无边框悬浮顶栏 (`game_overlay.py`)**
  - 纯 Win32 原生分层顶置窗口（`WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`），**零游戏注入、零 Hook、绝不抢占游戏焦点**。
  - 适合《无畏契约》等全屏窗口化游戏：点击切换轨道/内放或拖动位置时，游戏不会切屏或最小化。
  - 2x 超采样抗锯齿磨砂胶囊界面，支持自由拖拽记忆位置、鼠标移开自动变淡、折叠迷你胶囊、系统托盘菜单。
- **高颜值 iPad / 手机局域网控制台 (`web/index.html`)**
  - 曜石黑 / 霓虹紫 / 浅霜白三套磨砂玻璃主题。
  - 严格对齐 Studio One 推子刻度（`100% = 0 dB` 对应 MIDI CC 96，上限 `+10 dB`），附带一键回 `0 dB` 按钮。

---

## 环境要求

| 组件 | 说明 | 是否必须 |
| --- | --- | --- |
| Windows 10 / 11 (64-bit) | 主控电脑系统 | 必须 |
| Python 3.8+ | 服务端与安装向导（服务端零第三方依赖） | 必须 |
| [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) (`teVirtualMIDI64.dll`) | 提供虚拟 MIDI 驱动（`setup.py` 支持 `winget` 一键安装） | 必须 |
| Studio One 6 / 7 / 8 或 Fender Studio Pro | 宿主声卡机架软件 | 必须 |
| `Pillow` (`pip install Pillow`) | 仅 Windows 游戏悬浮顶栏需要（网页/iPad 端无需） | 可选 |

---

## 快速上手（3 步完成）

### 第 1 步：运行一键环境检测与安装

双击运行 `scripts/一键环境检测与安装.bat`（或在终端执行）：

```bash
python setup.py
```

向导会自动完成：
1. 检查 Python 与 Pillow；
2. 检测并协助安装 `loopMIDI` 虚拟 MIDI 驱动；
3. 自动扫描你的 Studio One 6/7/8 或 Fender Studio Pro 安装目录，并将 `device/StudioOneRackRemote` 写入 `Devices\Custom\StudioOneRackRemote`；
4. 可选放行 Windows 防火墙 `8765` 端口（供 iPad/手机连接）。

> 如果仅想查看当前电脑环境状态而不做修改，可运行：`python setup.py --check`

### 第 2 步：在 DAW 中添加外部设备（仅首次需要）

1. 先双击 `scripts/启动控制台服务.bat`（确保虚拟 MIDI 端口 `StudioOneRackRemote` 已创建）。
2. **重启** Studio One 6/7/8 或 Fender Studio Pro。
3. 打开 **选项 (Options) → 外部设备 (External Devices) → 添加 (Add)**：
   - 左侧展开 **`Custom`**，选择 **`StudioOneRackRemote`**；
   - **接收自 (Receive From)** 选择 **`StudioOneRackRemote`**；
   - **发送至 (Send To)** 选择 **`StudioOneRackRemote`**；
   - 点击 **确定**，控制台状态灯立即变绿并同步所有轨道名称！

### 第 3 步：开始使用

- **iPad / 手机遥控**：用同一 Wi-Fi 下的浏览器打开终端显示的局域网地址（例如 `http://192.168.x.x:8765`），可添加到主屏幕全屏使用。
- **游戏悬浮顶栏**：双击 `scripts/启动游戏悬浮顶栏.vbs`（无黑框启动）。按住左侧 `⋮⋮` 可拖到屏幕顶部任意位置；右键顶栏或任务栏托盘图标可调透明度、重置位置或打开轨道管理页面。
- **日常静默后台 / 开机自启**：
  - 后台静默启动：`scripts/后台静默启动服务.vbs`
  - 停止后台服务：`scripts/停止控制台服务.bat`
  - 开启 / 关闭开机自启：`scripts/开启开机自启.bat` / `scripts/关闭开机自启.bat`

---

## 目录结构

```text
StudioOne-EasyRemote/
├── server.py                       # 32 轨虚拟 MIDI <-> HTTP/SSE 桥接服务（纯标准库）
├── game_overlay.py                 # Windows 零焦点抢占游戏悬浮顶栏（Win32 Layered Window）
├── setup.py                        # 环境检测 + loopMIDI / DAW 控制面一键安装向导
├── config.example.json             # 默认配置模板（首次运行自动生成 config.json）
├── requirements.txt                # 可选依赖（仅游戏顶栏需要 Pillow）
├── web/
│   └── index.html                  # iPad / 手机 / 桌面网页控制台（含 32 轨智能管理）
├── device/
│   └── StudioOneRackRemote/        # Studio One 6/7/8 & Fender Studio Pro 32 轨控制面文件
├── docs/
│   └── images/                     # README 界面效果图与截图
└── scripts/                        # Windows 一键安装 / 静默启停 / 开机自启脚本
```

---

## 常见问题

1. **在外部设备列表里看不到 `Custom → StudioOneRackRemote`？**
   - 请确认 `setup.py` 已成功将控制面复制到你当前运行的 DAW 的 `Devices\Custom\StudioOneRackRemote` 目录，并**完全重启** DAW。
2. **iPad 打不开局域网地址？**
   - 确认电脑和 iPad 在同一个 Wi-Fi 局域网内；
   - 确认 Windows 网络配置为「专用网络」，且已通过 `setup.py` 放行 TCP 8765 端口。
3. **工程轨道很多，或者内放开关绑错了轨道？**
   - 点击网页端右上角 **⚙ 轨道管理**，可直接手动指定「内放开关」绑定哪一条轨道的 Send 1 / Send 2，并逐一勾选哪些轨道显示/隐藏，修改后网页与游戏顶栏实时生效。
4. **打开悬浮顶栏会影响反作弊吗？**
   - 不会。`game_overlay.py` 仅为标准 Windows 外部顶置窗口，不注入游戏进程、不读写内存、不安装任何键盘鼠标底层钩子，仅通过本机 `127.0.0.1` HTTP 与 `server.py` 通信。

---

## License

[MIT License](LICENSE)
