# 课堂手记 · SmartClass BUCT

在周课表点选北京化工大学的课堂录播，将视频整理成带时间戳的转写、课件文字、课堂笔记和作业要求。

Windows x64 版下载后可直接双击打开。 [下载 Windows x64 版](https://github.com/YaNg7270/smartclass-buct/releases/latest)

![课堂手记桌面界面，左侧设置保存位置，右侧从周课表选中化工原理示例](docs/images/desktop-demo.png)

- **按整课整理**。同一门课的相邻录播小节合并处理，转写和课件时间戳对齐到整节课。
- **集中查看结果**。在同一页查看处理步骤，完成后直接打开笔记、作业和资料文件夹。
- **桌面或软件旁**。资料可以放在桌面或软件旁。笔记和作业同时保存为 Markdown 原稿与 HTML 阅读版。

## 先体验离线示例

打开课堂手记，点击「体验示例」，在周课表里选中「化工原理」并点击「开始处理」。软件会本地编码一段示例短片，用预置内容展示转写、课件文字和笔记的输出形式。这个过程无需校园账号、模型密钥或联网。

处理完成后，点击「查看课堂笔记」。HTML 阅读版可以在 Edge 等支持 MathML 的浏览器里离线打开，公式保留希腊字母和下标。

![化工原理示例笔记的 HTML 阅读版，网页中显示过滤压差公式](docs/images/notes-preview.png)

## 处理自己的录播

1. 点击「校园登录」，在打开的学校登录页手动完成验证，回到软件查看课表。
2. 点击「配置模型」。使用百炼时，可以点击「导入百炼 API Key CSV」选择自己的密钥文件，也可以粘贴自己的 API Key，再点击「保存配置」。导入 CSV 会使用文件中的业务空间地址，直接粘贴密钥使用百炼北京默认地址。其他服务可通过「手动配置」设置。
3. 点选录播，选好保存位置、录制画面和所需的生成内容，再点击「开始处理」。

百炼配置使用 `qwen-audio-3.1-asr-flash` 转写音频，使用同一个 `qwen4-max` 识别课件并生成笔记和作业要求。两个模型都需要在你的业务空间可用。所选模型服务会处理课程音频片段和课件画面。

![百炼快速配置窗口，可导入 API Key CSV 或粘贴自己的密钥](docs/images/model-setup.png)

软件仅用于个人复习，请处理自己在校平台有权访问的录播。校园账号、密码和验证码由本人在学校页面输入。

## 在 Windows 上运行

### 从源码打开桌面

安装 Python 3.11 或更高版本，将 FFmpeg 和 FFprobe 加入 PATH，然后在仓库根目录执行以下命令。

```powershell
python -m pip install -e ".[desktop]"
python -m playwright install chromium
python -m smartclass.desktop.competition
```

### 构建单文件 EXE

Windows x64 单文件包自带 Python、Qt、Chromium、FFmpeg 和 FFprobe，在目标电脑上双击即可打开。启动时会解包到系统临时目录。已在干净的 Windows 11 x64 虚拟机上验证离线示例与 HTML 阅读。构建步骤和许可条款见 [Windows 单文件构建](portable/README.md) 与 [第三方组件许可](portable/THIRD-PARTY.md)。

## 命令行与复习资料

命令行适合按课名、日期批量处理。将 [配置模板](config.example.toml) 复制为本地的 `smartclass.toml`，填写你有权使用的模型服务。示例日期和课程名可替换为你自己的课表。详见 [模型配置示例](docs/项目文档.md#42-最小配置)。

```powershell
scls login
scls list --date 2026-10-12
scls run --date 2026-10-12 --course "化工导论"
```

- `scls serve` 启动本机 Web 界面，浏览和搜索整课资料。
- `scls review --course "化工导论"` 将已有笔记和作业整理成 Obsidian 复习资料。
- `scls desktop` 打开原有的桌面工作台。上方源码命令打开本页展示的单页桌面。

更多命令、产物格式、定时处理和排查方法见 [项目文档](docs/项目文档.md)。架构、调度和测试说明见 [技术开发文档](docs/技术开发文档.md)。
