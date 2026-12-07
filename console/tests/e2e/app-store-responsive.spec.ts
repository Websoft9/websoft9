import { expect, test, type Page } from '@playwright/test'

import { currentDelta, measureScope } from './scope-geometry'

/**
 * Regression for "an already open app detail does not follow the window".
 *
 * Content-scoped overlays are portalled to `document.body` and positioned with fixed pixel
 * coordinates measured from `#app-shell-main`. The original implementation captured that rectangle
 * once when the overlay opened, so a dialog opened on a small window kept its geometry after the
 * window grew back and only looked right after being closed and reopened. The overlay must keep
 * matching the live content area in both directions - and on layout changes that never resize the
 * window at all (the sidebar collapse), which only an observed element can catch.
 */

const username = process.env.W9_USER || 'websoft9'
const password = process.env.W9_PASSWORD || 'Websoft9@'

const OVERLAY = '[role="dialog"]'

async function apiLogin(page: Page) {
    const response = await page.request.post('/api/auth/login', { data: { username, password } })
    expect(response.ok(), `login failed: ${response.status()}`).toBeTruthy()
}

for (const mode of ['domain', 'port'] as const) {
    test(`services install submits only the selected ${mode} on the Caddy pilot`, async ({ page }) => {
        test.setTimeout(60_000)
        await page.setViewportSize({ width: mode === 'domain' ? 1400 : 390, height: 900 })
        await apiLogin(page)
        const isLocal = mode === 'port'
        const installPath = isLocal ? '/api/apps/local/install' : '/api/apps/install'
        const caddy = {
            key: 'caddy', trademark: 'Caddy', is_web_app: true, settings: {},
            distribution: [{ dist: 'community', value: ['2.11'] }],
            app_origin: isLocal ? 'local' : 'official',
            service_install: { service: 'caddy', container_port: 80, protocol: 'tcp', role: 'gateway' },
        }
        await page.route('**/api/apps/available/*', (route) => route.fulfill({ json: isLocal ? [] : [caddy] }))
        await page.route('**/api/apps/local/available', (route) => route.fulfill({ json: isLocal ? [caddy] : [] }))
        await page.route('**/media/json/app-store-manifest_*.json', (route) => route.fulfill({ json: { apps: [caddy] } }))
        await page.route('**/api/apps/images/prewarm/status?**', (route) => route.fulfill({ json: { status: 'ready' } }))
        await page.route('**/api/domains/check', (route) => route.fulfill({
            json: {
                results: (route.request().postDataJSON().domains as string[]).map((domain) => ({ domain, status: 'ok' })),
            }
        }))
        await page.route(`**${installPath}`, (route) => route.fulfill({ json: { app_id: 'caddypilot_test' } }))
        await page.goto('/appstore')
        await page.getByText(isLocal ? /^(Custom|自定义)$/ : /^Caddy$/).first().click({ timeout: 30000 })
        const dialog = page.locator(OVERLAY).first()
        const installButton = dialog.getByRole('button', { name: /^(Install|安装)$/ })
        await installButton.click({ timeout: 30000 })
        const nextStep = dialog.getByRole('button', { name: /^(Next|下一步)$/ })
        await expect(nextStep).toBeEnabled({ timeout: 30000 })
        await expect(dialog.getByPlaceholder(/erpnext/i)).toHaveValue('caddy')
        await nextStep.click()
        await expect(dialog.getByText('80/TCP')).toBeVisible()
        await expect(dialog.getByText(/^(Access settings|访问设置)$/)).toBeVisible()
        const removeDomain = dialog.getByRole('button', { name: /Remove custom domain|删除自定义域名/i })
        if (mode === 'port') await expect(removeDomain.first()).toBeVisible()
        while (await removeDomain.count()) await removeDomain.first().click()
        if (mode === 'domain') {
            await dialog.getByRole('button', { name: /add.*domain|添加.*域名/i }).click()
            await dialog.getByRole('textbox').last().fill('caddy.example.test')
        } else {
            await dialog.getByRole('textbox', { name: /Enter.*port|请输入端口/i }).fill('19001')
        }
        const submitted = page.waitForRequest((request) => new URL(request.url()).pathname === installPath)
        await installButton.click()
        const payload = (await submitted).postDataJSON()
        expect(payload).toMatchObject({ app_name: 'caddy', app_id: 'caddy', proxy_enabled: mode === 'domain' })
        expect(payload.settings).toEqual(mode === 'domain' ? {} : { W9_HTTP_PORT_SET: '19001' })
        if (mode === 'domain') expect(payload.domain_names).toEqual(['caddy.example.test'])
        expect(payload).not.toHaveProperty('access')
        expect(payload).not.toHaveProperty('ports')
    })
}

test('local WordPress exposes all web endpoints and keeps MySQL opt-in', async ({ page }) => {
    await apiLogin(page)
    const auth = await page.request.get('/api/auth/status')
    expect(auth.ok()).toBeTruthy()
    const authStatus = await auth.json()
    await page.route('**/api/auth/status', (route) => route.fulfill({ json: authStatus }))
    const catalog = await page.request.get('/api/apps/local/available')
    expect(catalog.ok()).toBeTruthy()
    const localApps = await catalog.json() as { key: string; service_install?: { ports?: unknown[] } }[]
    test.skip(!localApps.some((app) => app.key === 'wordpress' && app.service_install?.ports), 'Requires the local WordPress services package')
    await page.route('**/api/apps/local/available', (route) => route.fulfill({ json: localApps }))
    await page.route('**/api/apps/available/*', (route) => route.fulfill({ json: [] }))
    await page.route('**/api/settings/domain', (route) => route.fulfill({ json: { wildcard_domain: '*.example.test' } }))
    await page.route('**/api/apps/images/prewarm/status?**', (route) => route.fulfill({ json: { status: 'ready' } }))
    await page.route('**/api/ports/suggest', (route) => route.fulfill({ json: { suggestions: [] } }))
    await page.route('**/api/ports/check?**', (route) => route.fulfill({
        json: { results: [{ port: Number(new URL(route.request().url()).searchParams.get('ports')), available: true, reason: null }] },
    }))
    await page.route('**/api/domains/check', (route) => route.fulfill({
        json: {
            results: (route.request().postDataJSON().domains as string[]).map((domain) => ({ domain, status: 'ok' })),
        }
    }))
    await page.goto('/appstore?keyword=wordpress')
    await page.locator('.MuiCard-root')
        .filter({ has: page.getByText(/^(Custom|自定义)$/) }).filter({ hasText: /WordPress/i }).click()
    const dialog = page.locator(OVERLAY).first()
    const install = dialog.getByRole('button', { name: /^(Install|安装)$/ })
    await install.click()
    await dialog.getByRole('button', { name: /^(Next|下一步)$/ }).click()
    await expect(dialog.getByText('web', { exact: true })).toHaveAttribute('title', '/')
    await expect(dialog.getByText('· admin', { exact: true })).toHaveAttribute('title', '/wp-admin')
    await expect(dialog.getByText('3306/TCP')).toHaveCount(0)
    const expand = dialog.getByRole('button', { name: /Show more services|展开更多服务/ })
    await expect(expand).toHaveAttribute('aria-expanded', 'false')
    await expect(expand).toHaveText(/^(More services|更多服务)$/)
    const publicServices = dialog.getByRole('group', { name: /^(Service|服务)$/ })
    const moreServices = dialog.getByRole('group', { name: /^(More services|更多服务)$/ })
    await expect(publicServices.getByText('80/TCP')).toBeVisible()
    await expect(publicServices).toHaveCSS('border-top-width', '1px')
    await expect(moreServices).toHaveCSS('border-top-width', '1px')
    await expect(moreServices.locator('..')).toHaveCSS('row-gap', '8px')
    await expect(moreServices.locator('..').getByRole('group', { name: /^(Service|服务)$/ })).toBeVisible()
    await expand.click()
    await expect(moreServices.getByText('3306/TCP')).toBeVisible()
    await expect(publicServices.getByText('3306/TCP')).toHaveCount(0)
    const portHeader = dialog.getByText(/^(Public port access|开放公网端口访问)$/)
    const headerLeft = await portHeader.evaluate((element) => element.getBoundingClientRect().left)
    for (const label of ['80/TCP', '3306/TCP']) {
        const textLeft = await dialog.getByText(label, { exact: true }).evaluate((element) => {
            const text = document.createRange()
            text.selectNodeContents(element)
            return text.getBoundingClientRect().left
        })
        expect(Math.abs(textLeft - headerLeft)).toBeLessThan(1)
    }
    const mysql = dialog.getByText('3306/TCP').locator('../..')
    await expect(mysql.getByText(/^(No domain support|不支持域名)$/)).toBeVisible()
    await expect(mysql.getByPlaceholder(/^(Closed|未开放)$/)).toHaveValue('')
    await mysql.getByRole('button', { name: /Open public port|开放公网端口/ }).click()
    await mysql.getByPlaceholder(/Enter.*port|请输入端口/).fill('19003')
    await dialog.getByRole('button', { name: /Hide more services|收起更多服务/ }).click()
    await expect(dialog.getByText('3306/TCP')).toHaveCount(0)
    await expand.click()
    await expect(mysql.getByPlaceholder(/Enter.*port|请输入端口/)).toHaveValue('19003')
})

test('an open app detail keeps tracking the content area when the window is resized', async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 900 })
    await apiLogin(page)
    await page.goto('/appstore?app=graylog')

    const dialog = page.locator(OVERLAY).first()
    await expect(dialog).toBeVisible({ timeout: 30000 })

    // The overlay starts aligned with the content area.
    await expect.poll(() => currentDelta(page, OVERLAY), { timeout: 15000 }).toBeLessThanOrEqual(1)
    const wide = await measureScope(page, OVERLAY)
    expect(wide).not.toBeNull()

    // Shrink the window: the overlay has to follow, not keep its original geometry.
    await page.setViewportSize({ width: 700, height: 900 })
    await expect.poll(async () => {
        const snapshot = await measureScope(page, OVERLAY)
        if (!snapshot) {
            return -1
        }
        return snapshot.main.width < wide!.main.width - 100 ? snapshot.delta : -1
    }, { timeout: 15000 }).toBeLessThanOrEqual(1)
    const narrow = await measureScope(page, OVERLAY)
    expect(narrow).not.toBeNull()
    // Guard against a frozen overlay: it must have actually shrunk, not merely matched a stale rect.
    expect(Math.abs(narrow!.overlay.width - wide!.overlay.width)).toBeGreaterThan(100)

    // Grow the window again - this is the case that used to stay frozen at the narrow geometry.
    await page.setViewportSize({ width: 1400, height: 900 })
    await expect.poll(async () => {
        const snapshot = await measureScope(page, OVERLAY)
        if (!snapshot) {
            return -1
        }
        return snapshot.main.width > narrow!.main.width + 100 ? snapshot.delta : -1
    }, { timeout: 15000 }).toBeLessThanOrEqual(1)

    const restored = await measureScope(page, OVERLAY)
    expect(restored).not.toBeNull()
    expect(Math.abs(restored!.overlay.width - wide!.overlay.width)).toBeLessThanOrEqual(1)
})

test('an open app detail follows a sidebar collapse, which never resizes the window', async ({ page }) => {
    // 这一条专门覆盖 ResizeObserver 分支:折叠侧边栏只改变内容区尺寸,不会触发 window.resize,
    // 早期版本用一次性快照实现,这里必然失败。
    await page.setViewportSize({ width: 1400, height: 900 })
    await apiLogin(page)
    await page.goto('/appstore?app=graylog')
    await expect(page.locator(OVERLAY).first()).toBeVisible({ timeout: 30000 })
    await expect.poll(() => currentDelta(page, OVERLAY), { timeout: 15000 }).toBeLessThanOrEqual(1)

    const expanded = await measureScope(page, OVERLAY)
    expect(expanded).not.toBeNull()

    const collapseButton = page.locator('.app-shell-nav-item--collapse')
    await expect(collapseButton).toBeVisible({ timeout: 15000 })
    await collapseButton.click()

    await expect.poll(async () => {
        const snapshot = await measureScope(page, OVERLAY)
        if (!snapshot) {
            return -1
        }
        return snapshot.main.width > expanded!.main.width + 50 ? snapshot.delta : -1
    }, { timeout: 15000 }).toBeLessThanOrEqual(1)

    const collapsed = await measureScope(page, OVERLAY)
    expect(collapsed).not.toBeNull()
    expect(collapsed!.overlay.width).toBeGreaterThan(expanded!.overlay.width + 50)

    // 再展开:浮层同样要跟着收回去
    await collapseButton.click()
    await expect.poll(async () => {
        const snapshot = await measureScope(page, OVERLAY)
        if (!snapshot) {
            return -1
        }
        return Math.abs(snapshot.main.width - expanded!.main.width) < 5 ? snapshot.delta : -1
    }, { timeout: 15000 }).toBeLessThanOrEqual(1)
})
