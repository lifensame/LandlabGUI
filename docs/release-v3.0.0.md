## 3.0 新内容

- **等高线工作台**：深墨蓝与青绿配色，加入独立的等高线起始画面、预设和网格入口、顶部快捷栏。按 `F11` 专注画布，按 `Ctrl+K` 搜索组件，按 `Ctrl+1/2/3` 在组件库、预设和运行记录之间切换。
- **A/B 高程变化分析**：在运行历史按住 `Ctrl` 选择两次运行。以统一色标对比高程，可交换 A/B，按阈值统计升高、降低和变化不大的节点，并导出逐节点 CSV。仅支持同源、配准一致的规则栅格；在线 DEM 限同次下载。差值不等于直接测得的侵蚀量，节点数也不代表面积或体积。
- **地形时间轴**：修复回放无法启动，可用 0.5×、1× 或 2× 播放；画面显示实际模拟步号，并复用绘图对象，避免每次换帧重建绘图区。
- **运行与停止**：停止后不再执行收尾步骤，参数扫描可请求停止当前作业。修正东西向出水口高程方向、完成状态残留以及回滚后误重建网格的问题。东西向地形因纠错可能与旧版结果不同，如需对照原结果，请保留旧运行和旧版本。

## What’s new in 3.0

- **Contour workbench:** a redesigned desktop, quick access to common tasks, keyboard navigation and an `F11` plot-focus view.
- **A/B elevation change:** compare the same registered raster on a common color scale, swap A/B, set a change threshold and export node-by-node CSV. Differences are not direct measurements of erosion, area or sediment volume.
- **Terrain playback:** a working timeline with three speeds, actual simulation step numbers and less redraw work.
- **Run reliability:** cooperative stopping, corrected east/west outlet slopes, more reliable completion state, and continuation from restored terrain.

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
