"""Depop listing tracker.

Opens a Depop shop in a headless browser, reads likes, bags and offers for
every active listing, and sends the results to a Google Apps Script web app
that updates the "Active Listings" tab of the sheet.

Environment variables (set as GitHub Actions secrets):
  SHEET_WEBHOOK_URL  the Apps Script web app URL (ends in /exec)
  SHEET_TOKEN        the shared secret that matches TOKEN in Code.gs
  DEPOP_USERNAME     optional, defaults to davidliaison
"""

import json
import os
import re
import sys
import time

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

USERNAME = os.environ.get("DEPOP_USERNAME", "davidliaison").strip().lstrip("@")
WEBHOOK = os.environ.get("SHEET_WEBHOOK_URL", "").strip()
TOKEN = os.environ.get("SHEET_TOKEN", "").strip()
DRY_RUN = os.environ.get("DRY_RUN", "") == "1"

BASE = "https://www.depop.com"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Runs in the shop page: splits product links into active and sold, using the
# "Sold items" heading as the divider.
SHOP_JS = r"""
() => {
  const heads = [...document.querySelectorAll('h1,h2,h3,p,span,div')]
    .filter(el => el.children.length === 0 && el.textContent.trim() === 'Sold items');
  const soldHead = heads[0] || null;
  const active = [], sold = [];
  for (const a of document.querySelectorAll('a[href*="/products/"]')) {
    const href = new URL(a.getAttribute('href'), location.origin);
    const url = href.origin + href.pathname.replace(/\/?$/, '/');
    const isSold = soldHead
      ? !!(soldHead.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING)
      : /\bSold\b/.test(a.innerText);
    (isSold ? sold : active).push(url);
  }
  return {
    active: [...new Set(active)],
    sold: [...new Set(sold)].filter(u => !active.includes(u)),
    hasSoldHeading: !!soldHead,
    title: document.title,
  };
}
"""

# Runs in a listing page: reads the stats and caption.
LISTING_JS = r"""
() => {
  const out = {likes: null, bags: '0', offers: '0', price: null, caption: null};

  const likeBtn = [...document.querySelectorAll('button[aria-label]')]
    .find(b => /like product/i.test(b.getAttribute('aria-label')));
  if (likeBtn) {
    const m = likeBtn.getAttribute('aria-label').match(/([\d,]+\+?)\s+likes?/i);
    out.likes = m ? m[1].replace(/,/g, '') : '0';
  }

  // Only look at the listing's own section, not the recommendations below it.
  const main = document.querySelector('main') || document.body;
  let text = main.innerText;
  for (const stop of ['More from this seller', 'You might also like', 'Recent reviews']) {
    const i = text.indexOf(stop);
    if (i > 0) text = text.slice(0, i);
  }
  const bags = text.match(/In\s+([\d,]+\+?)\s+(?:people's|person's|people’s|person’s)\s+bags?/i);
  if (bags) out.bags = bags[1].replace(/,/g, '');
  const offers = text.match(/([\d,]+\+?)\s+offers?\s+sent/i);
  if (offers) out.offers = offers[1].replace(/,/g, '');

  // Structured data first, page text as a fallback.
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const data = JSON.parse(s.textContent);
      const items = Array.isArray(data) ? data : (data['@graph'] || [data]);
      for (const it of items) {
        if (it && it['@type'] === 'Product') {
          const offer = Array.isArray(it.offers) ? it.offers[0] : it.offers;
          if (offer && offer.price != null) out.price = Number(offer.price);
          if (it.description && !out.caption) out.caption = it.description;
        }
      }
    } catch (e) {}
  }
  if (out.price == null) {
    const p = text.match(/\$([\d,]+(?:\.\d{2})?)/);
    if (p) out.price = Number(p[1].replace(/,/g, ''));
  }

  const more = [...document.querySelectorAll('button')]
    .find(b => /^show (more|less)$/i.test(b.innerText.trim()));
  const descEl = more && more.parentElement ? more.parentElement.querySelector('p') : null;
  if (descEl && descEl.innerText.trim()) out.caption = descEl.innerText;
  if (!out.caption) {
    const meta = document.querySelector('meta[name="description"], meta[property="og:description"]');
    if (meta) out.caption = meta.getAttribute('content');
  }
  if (!out.caption) out.caption = document.title.replace(/\s*\|\s*Depop\s*$/, '');
  out.caption = out.caption.split(/\r?\n/).map(s => s.trim()).find(Boolean) || '';
  return out;
}
"""


def scroll_to_bottom(page, rounds=15):
    last = -1
    for _ in range(rounds):
        count = page.locator('a[href*="/products/"]').count()
        if count == last:
            break
        last = count
        page.mouse.wheel(0, 20000)
        time.sleep(1.5)


def read_shop(page):
    page.goto(f"{BASE}/{USERNAME}/", wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_selector('a[href*="/products/"]', timeout=30000)
    except PWTimeout:
        pass
    time.sleep(2)
    scroll_to_bottom(page)
    return page.evaluate(SHOP_JS)


def read_listing(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_selector('button[aria-label*="ike product"]', timeout=20000)
    except PWTimeout:
        pass
    time.sleep(1.5)
    data = page.evaluate(LISTING_JS)
    data["url"] = url
    return data


def main():
    if not DRY_RUN and (not WEBHOOK or not TOKEN):
        sys.exit("SHEET_WEBHOOK_URL and SHEET_TOKEN must be set.")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=UA, locale="en-US", timezone_id="America/New_York",
            viewport={"width": 1280, "height": 1000},
        )
        page = context.new_page()

        shop = None
        for attempt in range(2):
            try:
                shop = read_shop(page)
                if shop["active"] or shop["sold"]:
                    break
            except Exception as e:  # network hiccup, retry once
                print(f"Shop load failed (attempt {attempt + 1}): {e}")
            time.sleep(5)

        if not shop or not (shop["active"] or shop["sold"]):
            browser.close()
            sys.exit(
                "Could not read any listings from the shop page "
                f"(title: {shop and shop.get('title')}). Depop may be blocking "
                "the bot. The sheet was not changed."
            )

        print(f"Active: {len(shop['active'])}, sold shown: {len(shop['sold'])}")

        active = []
        for url in shop["active"]:
            try:
                item = read_listing(page, url)
                print(json.dumps(item))
                active.append(item)
            except Exception as e:
                print(f"Could not read {url}: {e}")
                active.append({"url": url, "error": str(e)})
        browser.close()

    payload = {"token": TOKEN, "active": active, "sold": shop["sold"]}
    if DRY_RUN:
        print(json.dumps(payload, indent=2))
        return

    # Apps Script answers a POST with a redirect to the result; requests follows it.
    resp = requests.post(WEBHOOK, json=payload, timeout=60)
    print(f"Sheet response {resp.status_code}: {resp.text[:1000]}")
    try:
        result = resp.json()
    except ValueError:
        result = {}
    if not result.get("ok"):
        sys.exit("The sheet script reported a problem (see above).")
    if result.get("unreadable"):
        sys.exit(
            f"{len(result['unreadable'])} listing(s) could not be read, so their rows "
            "were not updated. See the listing lines above."
        )


if __name__ == "__main__":
    main()
