## Windows 64 位

下载 `LandlabGUI-3.0.0-win64-setup.exe`，关闭正在运行的工作台，再双击安装。自带 Python 和运行库，无需另装 Python。旧版用户请先备份自行修改过的预设和插件，推荐安装到新目录。旧版本仍可在历史发布页下载。

- 更新检查优先选择 Windows x64 安装包，不再把校验文件当作软件下载链接。
- 安装程序支持简体中文和英文。构建使用固定版本的 Windows 依赖，并校验下载内容。
- 校验：在安装包所在目录用 PowerShell 运行 `Get-FileHash .\LandlabGUI-3.0.0-win64-setup.exe -Algorithm SHA256`，将结果与同一发布页的 `SHA256SUMS.txt` 对照。

## Windows x64

Download and run `LandlabGUI-3.0.0-win64-setup.exe`. Python and runtime dependencies are bundled. Before upgrading, close the app, back up edited presets and plugins, and choose a fresh installation directory.

- The updater prefers the Windows x64 setup file and no longer offers a checksum as the app download.
- The installer supports English and Simplified Chinese and uses a hash-locked Windows runtime.
- Compare the installer’s SHA-256 against the accompanying `SHA256SUMS.txt`.
