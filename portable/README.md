# SmartClass 比赛版 Windows x64 单文件构建

在 Windows x64 构建机上使用 64 位 Python 3.12，进入比赛版工作树根目录。将 [Gyan FFmpeg 8.1.1 full build](https://www.gyan.dev/ffmpeg/builds/) 的 `bin` 加入构建机 PATH。以下命令只在构建机执行。

## 普通版

```powershell
python -m venv build\portable-env
& .\build\portable-env\Scripts\python -m pip install -e ".[desktop]" "PySide6-Addons==6.12.0" "pyinstaller==6.22.3" "pyinstaller-hooks-contrib==2026.10" "playwright==1.63.0"
& .\build\portable-env\Scripts\python portable\prepare.py
$env:PYINSTALLER_CONFIG_DIR = Join-Path (Get-Location) 'build\pyinstaller-cache'
Remove-Item Env:\SCLS_JURY_PROFILE -ErrorAction SilentlyContinue
Remove-Item Env:\SCLS_DISTRIBUTION_PROFILE -ErrorAction SilentlyContinue
& .\build\portable-env\Scripts\python -m PyInstaller --clean --noconfirm --workpath build\portable-pyi --distpath dist portable\SmartClass.spec
Get-Item -LiteralPath .\dist\SmartClass-Competition-Windows-x64.exe | Select-Object Name,Length
Get-FileHash -Algorithm SHA256 -LiteralPath .\dist\SmartClass-Competition-Windows-x64.exe
```

准备脚本校验 Chromium 快照和 FFmpeg 工具，收集发行所需的许可证。公开分发时使用 `dist/SmartClass-Competition-Windows-x64.exe`，并提供上述 SHA-256 校验值。EXE 包含 Python、Qt、Chromium、Playwright、FFmpeg、FFprobe 和程序资源。个人配置和课程资料由程序在接收者的电脑上单独创建。

## 评委私发版

完成上面的构建环境和资源准备后，使用专为评审开通的临时模型密钥 CSV 生成评委配置。将 CSV 保存在仓库外，配置输出到本地被 Git 忽略的 `build/` 目录。

```powershell
$juryProfile = Join-Path (Get-Location) 'build\jury-private\model.json'
New-Item -ItemType Directory -Force -Path (Split-Path $juryProfile) | Out-Null
& .\build\portable-env\Scripts\python portable\prepare_jury.py 'C:\本地非公开目录\评委密钥.csv' --output $juryProfile
if ($LASTEXITCODE -ne 0) { throw '评委配置生成失败' }
$env:SCLS_JURY_PROFILE = $juryProfile
try {
    & .\build\portable-env\Scripts\python -m PyInstaller --clean --noconfirm --workpath build\portable-jury-pyi --distpath dist\jury portable\SmartClass.spec
    if ($LASTEXITCODE -ne 0) { throw '评委版构建失败' }
} finally {
    Remove-Item Env:\SCLS_JURY_PROFILE
    Remove-Item -LiteralPath $juryProfile
}
Get-FileHash -Algorithm SHA256 -LiteralPath .\dist\jury\SmartClass-Competition-Windows-x64.exe
```

评委版内置的临时密钥可以从 EXE 提取。将 `dist/jury/SmartClass-Competition-Windows-x64.exe` 只通过私下渠道发给本次评委。应用对内置评委授权的默认有效期为 15 天，也可以在模型服务提供方随时吊销密钥。

## 内置模型服务的分发版

使用获准分发的独立百炼密钥 CSV。分发版没有应用内到期日，模型服务有效性由百炼控制。此 EXE 包含可提取的长期密钥。

```powershell
$distributionProfile = Join-Path (Get-Location) 'build\distribution-private\model.json'
& .\build\portable-env\Scripts\python portable\prepare_jury.py 'C:\本地非公开目录\分发密钥.csv' --distribution --output $distributionProfile
if ($LASTEXITCODE -ne 0) { throw '分发配置生成失败' }
Remove-Item Env:\SCLS_JURY_PROFILE -ErrorAction SilentlyContinue
$env:SCLS_DISTRIBUTION_PROFILE = $distributionProfile
try {
    & .\build\portable-env\Scripts\python -m PyInstaller --clean --noconfirm --workpath build\portable-distribution-pyi --distpath dist\distribution portable\SmartClass.spec
    if ($LASTEXITCODE -ne 0) { throw '分发版构建失败' }
} finally {
    Remove-Item Env:\SCLS_DISTRIBUTION_PROFILE
    Remove-Item -LiteralPath $distributionProfile
}
Get-FileHash -Algorithm SHA256 -LiteralPath .\dist\distribution\SmartClass-Distribution-Windows-x64.exe
```

分发版的配置、登录资料和日志使用 `%LOCALAPPDATA%\SmartClass-Distribution`，课堂成果保存在「课堂手记资料（分发版）」。

## 启动

评委下载 EXE 后双击打开。程序启动时会临时解包，建议系统临时目录至少保留 2 GB 可用空间。离线演示时点击「体验示例」，选一节课，再点「开始处理」。用评委版处理真实录播时，手动完成校园验证后即可选课并处理。普通版需要在高级设置中导入或填写获准使用的模型服务。

成果保存在桌面或 EXE 所在目录的「课堂手记资料」，默认使用桌面。笔记和作业各有 Markdown 原稿及 HTML 阅读版，可用 Edge 或 Chrome 离线查看公式。配置、校园会话和日志位于 `%LOCALAPPDATA%\SmartClass-Competition`。

随附组件的许可及源代码信息见 [第三方组件说明](THIRD-PARTY.md)。
