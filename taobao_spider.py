import argparse
import csv
import random
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List, Optional
from urllib.parse import quote

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver import ChromeOptions
from selenium.webdriver.chrome.webdriver import WebDriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait


TAOBAO_SEARCH_URL = "https://s.taobao.com/search?q={keyword}&s={offset}"
ITEM_LINK_SELECTOR = (
    "a[href*='item.taobao.com'], "
    "a[href*='detail.tmall.com'], "
    "a[href*='detail.tmall.hk']"
)
CARD_SELECTORS = (
    "#mainsrp-itemlist .item",
    "[class*='Card--doubleCardWrapper']",
    "[class*='doubleCardWrapper']",
    "[class*='item-card']",
)


@dataclass
class GoodsItem:
    keyword: str
    page: int
    title: str
    price: str
    sales: str
    shop: str
    location: str
    detail_url: str


class TaobaoSpider:
    def __init__(
        self,
        keyword: str,
        pages: int,
        output: Path,
        headless: bool = False,
        wait_login: int = 45,
        debug_dir: Path = Path("debug"),
        no_pause_on_block: bool = False,
        user_data_dir: Optional[Path] = None,
    ) -> None:
        self.keyword = keyword
        self.pages = pages
        self.output = output
        self.wait_login = wait_login
        self.debug_dir = debug_dir
        self.no_pause_on_block = no_pause_on_block
        self.driver = self._build_driver(
            headless=headless,
            user_data_dir=user_data_dir,
        )
        self.wait = WebDriverWait(self.driver, 25)

    def _build_driver(
        self,
        headless: bool,
        user_data_dir: Optional[Path],
    ) -> WebDriver:
        options = ChromeOptions()
        if headless:
            options.add_argument("--headless=new")

        if user_data_dir:
            user_data_dir.mkdir(parents=True, exist_ok=True)
            options.add_argument(f"--user-data-dir={user_data_dir.resolve()}")

        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--disable-gpu")
        options.add_argument("--log-level=3")
        options.add_argument("--no-sandbox")
        options.add_argument("--window-size=1366,900")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        options.add_argument(
            "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
        )

        driver = webdriver.Chrome(options=options)
        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": (
                    "Object.defineProperty(navigator, 'webdriver', "
                    "{get: () => undefined})"
                )
            },
        )
        return driver

    def run(self) -> List[GoodsItem]:
        items: List[GoodsItem] = []
        try:
            self._open_first_page()
            self._wait_for_manual_login()

            for page in range(1, self.pages + 1):
                self._open_search_page(page)
                self._wait_for_goods(page)
                self._scroll_to_bottom()

                page_items = self._parse_goods(page)
                items.extend(page_items)
                print(f"Page {page}: scraped {len(page_items)} goods")

                if not page_items:
                    self._save_debug_files(page, "empty")

                time.sleep(random.uniform(2.0, 4.0))

            self._save_csv(items)
            return items
        finally:
            self.driver.quit()

    def _open_first_page(self) -> None:
        self.driver.get("https://www.taobao.com/")
        time.sleep(2)

    def _wait_for_manual_login(self) -> None:
        if self.wait_login <= 0:
            return
        print(
            f"Browser opened. Please finish login/captcha in {self.wait_login} seconds."
        )
        time.sleep(self.wait_login)

    def _open_search_page(self, page: int) -> None:
        offset = (page - 1) * 44
        url = TAOBAO_SEARCH_URL.format(keyword=quote(self.keyword), offset=offset)
        self.driver.get(url)

    def _wait_for_goods(self, page: int) -> None:
        for attempt in range(2):
            try:
                self.wait.until(lambda driver: self._has_goods(driver))
                return
            except TimeoutException:
                print("Goods list timed out.")
                print(f"Current title: {self.driver.title}")
                print(f"Current url: {self.driver.current_url}")
                self._save_debug_files(page, f"timeout_{attempt + 1}")
                if attempt == 0:
                    self._pause_for_manual_check()
                    continue
                return

    def _has_goods(self, driver: WebDriver) -> bool:
        if driver.find_elements(By.CSS_SELECTOR, ITEM_LINK_SELECTOR):
            return True
        if self._find_cards():
            return True
        return False

    def _pause_for_manual_check(self) -> None:
        if self.no_pause_on_block:
            return
        input(
            "If the browser shows login/captcha/security check, finish it, "
            "then press Enter here to continue..."
        )
        time.sleep(2)

    def _scroll_to_bottom(self) -> None:
        last_height = 0
        for _ in range(8):
            self.driver.execute_script("window.scrollBy(0, document.body.scrollHeight);")
            time.sleep(random.uniform(0.8, 1.5))
            current_height = self.driver.execute_script("return document.body.scrollHeight;")
            if current_height == last_height:
                break
            last_height = current_height

    def _parse_goods(self, page: int) -> List[GoodsItem]:
        cards = self._find_cards()
        parsed = [item for card in cards if (item := self._parse_card(card, page))]
        if parsed:
            return self._dedupe(parsed)

        parsed = self._parse_from_item_links(page)
        return self._dedupe(parsed)

    def _find_cards(self):
        cards = []
        for selector in CARD_SELECTORS:
            cards.extend(self.driver.find_elements(By.CSS_SELECTOR, selector))
        return cards

    def _parse_card(self, card, page: int) -> Optional[GoodsItem]:
        text = card.text.strip()
        if not text:
            return None

        lines = self._clean_lines(text.splitlines())
        title = self._first_title_line(lines)
        price = self._extract_price(lines)
        sales = self._extract_sales(lines)
        shop = self._extract_shop(lines, title)
        location = self._extract_location(lines)
        detail_url = self._attr(card, ITEM_LINK_SELECTOR, "href") or self._attr(
            card,
            "a",
            "href",
        )

        if not title or not detail_url:
            return None

        return GoodsItem(
            keyword=self.keyword,
            page=page,
            title=title,
            price=price,
            sales=sales,
            shop=shop,
            location=location,
            detail_url=self._normalize_url(detail_url),
        )

    def _parse_from_item_links(self, page: int) -> List[GoodsItem]:
        anchors = self.driver.find_elements(By.CSS_SELECTOR, ITEM_LINK_SELECTOR)
        items: List[GoodsItem] = []
        for anchor in anchors:
            detail_url = anchor.get_attribute("href") or ""
            card_text = self._nearest_card_text(anchor)
            lines = self._clean_lines(card_text.splitlines())
            title = anchor.get_attribute("title") or anchor.text or self._first_title_line(lines)
            title = " ".join(title.split())

            if not title:
                continue

            items.append(
                GoodsItem(
                    keyword=self.keyword,
                    page=page,
                    title=title,
                    price=self._extract_price(lines),
                    sales=self._extract_sales(lines),
                    shop=self._extract_shop(lines, title),
                    location=self._extract_location(lines),
                    detail_url=self._normalize_url(detail_url),
                )
            )
        return items

    def _nearest_card_text(self, element) -> str:
        return self.driver.execute_script(
            """
            const anchor = arguments[0];
            let node = anchor;
            for (let i = 0; i < 7 && node; i += 1) {
                const text = (node.innerText || '').trim();
                if (text.length > 20 && /[¥￥]|\\d+\\.\\d+|付款|销量/.test(text)) {
                    return text;
                }
                node = node.parentElement;
            }
            return (anchor.innerText || '').trim();
            """,
            element,
        )

    @staticmethod
    def _clean_lines(lines: Iterable[str]) -> List[str]:
        cleaned = []
        for line in lines:
            value = " ".join(line.strip().split())
            if value and value not in cleaned:
                cleaned.append(value)
        return cleaned

    @staticmethod
    def _first_title_line(lines: Iterable[str]) -> str:
        skip_words = (
            "¥",
            "￥",
            "付款",
            "销量",
            "评价",
            "广告",
            "找相似",
            "进店",
        )
        for line in lines:
            if any(word in line for word in skip_words):
                continue
            if re.fullmatch(r"[\d.]+", line):
                continue
            return line
        return ""

    @staticmethod
    def _extract_price(lines: Iterable[str]) -> str:
        joined = " ".join(lines)
        match = re.search(r"[¥￥]\s*\d+(?:\.\d+)?", joined)
        if match:
            return match.group(0).replace(" ", "")

        match = re.search(r"(?<!\d)\d+\.\d{1,2}(?!\d)", joined)
        return match.group(0) if match else ""

    @staticmethod
    def _extract_sales(lines: Iterable[str]) -> str:
        for line in lines:
            if "付款" in line or "销量" in line or "人收货" in line:
                return line
        return ""

    @staticmethod
    def _extract_shop(lines: Iterable[str], title: str) -> str:
        shop_words = ("店", "旗舰", "专营", "专卖", "淘宝", "天猫")
        for line in lines:
            if line == title:
                continue
            if any(word in line for word in shop_words):
                return line
        return ""

    @staticmethod
    def _extract_location(lines: Iterable[str]) -> str:
        common_locations = (
            "北京",
            "上海",
            "广州",
            "深圳",
            "杭州",
            "苏州",
            "成都",
            "武汉",
            "南京",
            "义乌",
            "东莞",
            "佛山",
            "浙江",
            "广东",
            "江苏",
            "福建",
            "山东",
            "河北",
            "河南",
            "四川",
        )
        for line in lines:
            if any(location in line for location in common_locations) and len(line) <= 12:
                return line
        return ""

    @staticmethod
    def _attr(parent, selector: str, name: str) -> str:
        try:
            return parent.find_element(By.CSS_SELECTOR, selector).get_attribute(name) or ""
        except Exception:
            return ""

    @staticmethod
    def _normalize_url(url: str) -> str:
        if url.startswith("//"):
            return f"https:{url}"
        return url

    @staticmethod
    def _dedupe(items: List[GoodsItem]) -> List[GoodsItem]:
        seen = set()
        result = []
        for item in items:
            key = item.detail_url or item.title
            if key in seen:
                continue
            seen.add(key)
            result.append(item)
        return result

    def _save_debug_files(self, page: int, reason: str) -> None:
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        base = self.debug_dir / f"page_{page}_{reason}"
        self.driver.save_screenshot(str(base.with_suffix(".png")))
        base.with_suffix(".html").write_text(
            self.driver.page_source,
            encoding="utf-8",
        )
        print(f"Debug saved: {base.with_suffix('.png')} and {base.with_suffix('.html')}")

    def _save_csv(self, items: List[GoodsItem]) -> None:
        self.output.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = list(GoodsItem.__annotations__.keys())
        with self.output.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            for item in items:
                writer.writerow(asdict(item))
        print(f"Saved {len(items)} goods to {self.output}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Taobao Selenium goods spider")
    parser.add_argument("--keyword", required=True, help="Search keyword")
    parser.add_argument("--pages", type=int, default=1, help="Page count")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/taobao_goods.csv"),
        help="CSV output path",
    )
    parser.add_argument("--headless", action="store_true", help="Run Chrome headless")
    parser.add_argument(
        "--wait-login",
        type=int,
        default=45,
        help="Seconds to wait for manual login/captcha",
    )
    parser.add_argument(
        "--debug-dir",
        type=Path,
        default=Path("debug"),
        help="Directory for timeout screenshots and HTML",
    )
    parser.add_argument(
        "--no-pause-on-block",
        action="store_true",
        help="Do not wait for Enter when login/captcha/security page is detected",
    )
    parser.add_argument(
        "--user-data-dir",
        type=Path,
        default=Path(".chrome-taobao-profile"),
        help="Chrome profile directory for keeping Taobao login cookies",
    )
    return parser.parse_args()


# def main() -> None:
#     args = parse_args()
#     spider = TaobaoSpider(
#         keyword=args.keyword,
#         pages=max(args.pages, 1),
#         output=args.output,
#         headless=args.headless,
#         wait_login=max(args.wait_login, 0),
#         debug_dir=args.debug_dir,
#         no_pause_on_block=args.no_pause_on_block,
#         user_data_dir=args.user_data_dir,
#     )
#     spider.run()
def main() -> None:
    # 方式一：直接定义参数（推荐测试用）
    args = argparse.Namespace(
        keyword="手机",  # ← 改成你要搜索的关键词
        pages=3,  # ← 抓取页数
        output=Path("data/taobao_goods.csv"),
        headless=False,  # True=无头模式，False=显示浏览器
        wait_login=45,
        debug_dir=Path("debug"),
        no_pause_on_block=False,
        user_data_dir=Path(".chrome-taobao-profile"),
    )

    spider = TaobaoSpider(
        keyword=args.keyword,
        pages=max(args.pages, 1),
        output=args.output,
        headless=args.headless,
        wait_login=max(args.wait_login, 0),
        debug_dir=args.debug_dir,
        no_pause_on_block=args.no_pause_on_block,
        user_data_dir=args.user_data_dir,
    )
    spider.run()

if __name__ == "__main__":
    main()
