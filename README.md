# Taobao Selenium 商品信息爬虫

这是一个基于 Selenium 的淘宝商品搜索结果爬虫示例项目。脚本会打开淘宝搜索页，等待你手动登录和处理验证码，然后抓取商品标题、价格、销量、店铺、发货地、商品链接等信息，并保存为 CSV 文件。

> 注意：淘宝页面结构和风控策略会变化，本项目不绕过登录、验证码或平台限制。请只在学习和合规范围内低频使用。

## 环境准备

1. 安装 Python 3.9+
2. 安装依赖：

```bash
pip install -r requirements.txt
```

3. 安装 Chrome 浏览器。Selenium 4 会优先使用 Selenium Manager 自动匹配驱动；如果网络或权限受限，也可以手动安装与 Chrome 版本匹配的 ChromeDriver，并确保它在系统 `PATH` 中。

## 使用方式

首次建议不要开启无头模式：

```bash
python taobao_spider.py --keyword 手机 --pages 3
```

脚本默认会使用 `.chrome-taobao-profile` 作为 Chrome 用户目录保存淘宝登录态。第一次运行时，浏览器打开后请手动登录淘宝账号；以后再次运行通常可以复用登录状态。

如果页面停在登录、验证码、滑块或安全验证页，脚本会提示你在浏览器里处理完之后回到终端按 Enter 继续。

## 常用参数

```bash
python taobao_spider.py --keyword 机械键盘 --pages 5 --output data/taobao_keyboard.csv
python taobao_spider.py --keyword 耳机 --pages 2 --wait-login 90
python taobao_spider.py --keyword 手机 --pages 1 --debug-dir debug
```

参数说明：

- `--keyword`：搜索关键词，必填。
- `--pages`：抓取页数，默认 `1`。
- `--output`：CSV 输出路径，默认 `data/taobao_goods.csv`。
- `--headless`：无头模式。首次登录不建议开启。
- `--wait-login`：打开页面后等待手动登录的秒数，默认 `45`。
- `--debug-dir`：抓取失败时保存截图和 HTML 的目录，默认 `debug`。
- `--no-pause-on-block`：检测到登录、验证码、安全页时不暂停等待。
- `--user-data-dir`：Chrome 用户目录，默认 `.chrome-taobao-profile`。

## 输出字段

CSV 包含以下字段：

- `keyword`
- `page`
- `title`
- `price`
- `sales`
- `shop`
- `location`
- `detail_url`

## 排查建议

如果 CSV 里仍然是 0 条，请查看 `debug` 目录里的截图和 HTML：

- 如果截图是登录页、验证码页或安全验证页，请手动完成后重跑。
- 如果截图是正常商品列表，但仍抓不到数据，说明淘宝 DOM 结构又变化了，可以根据 `debug/page_*_empty.html` 继续调整选择器。
- 控制台里的 ChromeDriver 下载失败、GPU、USB、libpng 警告通常不是爬取失败的原因。
