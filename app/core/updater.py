"""
在线更新检查模块：对接 GitHub Releases API 获取最新发布信息。
零 Qt 依赖，可在子线程中直接调用。
"""

from __future__ import annotations

import requests
from .version import __version__, is_newer
from .dem_fetch import make_proxies

GITHUB_REPO = "lifensame/LandlabGUI"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASE_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"


def check_for_updates(current_version: str = __version__,
                      proxy: str | None = None,
                      timeout: int | tuple[float, float] = 15) -> dict:
    """
    检查是否有新版本发布。
    返回结构:
    {
        "has_update": bool,
        "latest_version": str,      # 如 'v2.2.0'
        "current_version": str,     # 如 'v2.1.0'
        "release_name": str,        # 标题
        "release_notes": str,       # 更新日志 (Markdown)
        "published_at": str,        # ISO时间字符串
        "html_url": str,            # 网页查看地址
        "download_url": str | None, # Windows x64 安装包 / 便携包直链或发布页
        "asset_name": str | None,
        "asset_size": int | None,   # 字节
    }
    """
    headers = {
        "User-Agent": f"LandlabGUI/{current_version}",
        "Accept": "application/vnd.github.v3+json",
    }
    try:
        resp = requests.get(
            LATEST_RELEASE_API,
            headers=headers,
            proxies=make_proxies(proxy),
            timeout=timeout,
        )
        if resp.status_code == 404:
            raise RuntimeError(f"仓库或发布版本不存在 ({GITHUB_REPO})")
        if resp.status_code == 403:
            raise RuntimeError("GitHub API 访问速率受限，请稍候再试或配置代理")
        resp.raise_for_status()
        data = resp.json()
    except requests.exceptions.Timeout as e:
        raise ConnectionError("连接 GitHub 检查更新超时，请检查网络或配置代理") from e
    except requests.exceptions.RequestException as e:
        raise ConnectionError(f"检查更新网络请求失败: {e}") from e
    except ValueError as e:
        raise ConnectionError("GitHub 返回了非 JSON 响应") from e

    latest_tag = data.get("tag_name", "")
    release_name = data.get("name") or latest_tag
    body = data.get("body", "")
    published_at = data.get("published_at", "")
    html_url = data.get("html_url") or RELEASE_PAGE_URL

    # A release can include checksums, source bundles and unrelated platforms.
    # Never make a digest or the first arbitrary attachment the download button.
    available = [a for a in (data.get("assets") or []) if a.get("browser_download_url")]
    asset = next((a for a in available
                  if (a.get("name") or "").lower().endswith("-win64-setup.exe")), None)
    if asset is None:
        asset = next((a for a in available
                      if (a.get("name") or "").lower().endswith("-win64.zip")), {})
    download_url = asset.get("browser_download_url") or html_url
    asset_name = asset.get("name")
    asset_size = asset.get("size")

    has_up = is_newer(latest_tag, current_version)

    return {
        "has_update": has_up,
        "latest_version": latest_tag,
        "current_version": f"v{current_version}" if not current_version.startswith("v") else current_version,
        "release_name": release_name,
        "release_notes": body,
        "published_at": published_at,
        "html_url": html_url,
        "download_url": download_url,
        "asset_name": asset_name,
        "asset_size": asset_size,
    }
