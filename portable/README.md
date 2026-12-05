# SmartClass 比赛版 Windows x64 单文件构建

在 Windows x64 构建机上使用 64 位 Python 3.12，进入比赛版工作树根目录。将 [Gyan FFmpeg 8.1.1 full build](https://www.gyan.dev/ffmpeg/builds/) 的 `bin` 加入构建机 PATH。以下命令只在构建机执行。

```powershell
python -m venv build\portable-env
& .\build\portable-env\Scripts\python -m pip install -e ".[desktop]" "PySide6-Addons==6.12.0" "pyinstaller==6.22.3" "pyinstaller-hooks-contrib==2026.10" "playwright==1.63.0"
& .\build\portable-env\Scripts\python portable\prepare.py
$env:PYINSTALLER_CONFIG_DIR = Join-Path (Get-Location) 'build\pyinstaller-cache'
& .\build\portable-env\Scripts\python -m PyInstaller --clean --noconfirm --workpath build\portable-pyi --distpath dist portable\SmartClass.spec
Get-Item -LiteralPath .\dist\SmartClass-Competition-Windows-x64.exe | Select-Object Name,Length
Get-FileHash -Algorithm SHA256 -LiteralPath .\dist\SmartClass-Competition-Windows-x64.exe
```

准备脚本校验 Chromium 快照和 FFmpeg 工具，收集发行所需的许可证。提交时分发 `dist/SmartClass-Competition-Windows-x64.exe`，并提供上述 SHA-256 校验值。EXE 包含 Python、Qt、Chromium、Playwright、FFmpeg、FFprobe 和程序资源。个人配置和课程资料由程序在评委电脑上单独创建。

评委下载 EXE 后双击打开。程序启动时会临时解包，建议系统临时目录至少保留 2 GB 可用空间。离线演示时点击「体验示例」，选一节课，再点「开始处理」。使用真实课程时，需手动登录校园账号并配置有权限的模型服务。比赛版的用户配置、课堂资料和日志保存在 `%LOCALAPPDATA%\SmartClass-Competition`。

随附组件的许可及源代码信息见 [第三方组件说明](THIRD-PARTY.md)。
