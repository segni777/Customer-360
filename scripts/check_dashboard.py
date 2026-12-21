"""Optional browser smoke check. Requires playwright + its Chromium installation.

Run after c360 demo: python scripts/check_dashboard.py
"""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]

def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={'width': 1440, 'height': 1050}, device_scale_factor=1)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto((ROOT / 'data/public/dashboard.html').as_uri())
        assert page.locator('#accounts').inner_text() == '24'
        assert page.locator('#balance').inner_text() == '$11,870.00'
        assert page.locator('#rows tr').count() == 24
        assert page.locator('#rejected').inner_text() == '5'
        page.screenshot(path=str(ROOT / 'docs/dashboard-desktop.jpg'), full_page=True)
        page.locator('#attention').select_option('urgent')
        assert page.locator('#rows tr').count() == 13
        page.locator('#search').fill('C001')
        assert page.locator('#rows tr').count() == 1
        assert '$50.00' in page.locator('#rows').inner_text()
        assert page.locator('#accounts').inner_text() == '24'  # Overview deliberately unfiltered.
        with page.expect_download() as download_event:
            page.locator('#download').click()
        download = download_event.value
        assert download.suggested_filename == 'account-attention.csv'
        content = Path(download.path()).read_text()
        assert content.count('\n') == 1 and 'C001' in content and '@example.invalid' not in content
        page.locator('#search').fill('no-such-account')
        assert page.locator('#empty').is_visible()
        page.locator('#search').fill('')
        page.locator('#attention').select_option('all')
        page.locator('#segment').select_option('growth')
        assert page.locator('#rows tr').count() == 9
        page.locator('#segment').select_option('all')
        page.locator('#sort').click()
        assert '$0.00' in page.locator('#rows tr').first.inner_text()
        page.locator('#sort').click()
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.screenshot(path=str(ROOT / 'docs/dashboard-mobile.jpg'), full_page=True)
        assert not errors, errors
        browser.close()
    print('Dashboard checks passed: metrics, filters, search, sorting, download, empty state, mobile width; no JS errors.')

if __name__ == '__main__':
    main()
