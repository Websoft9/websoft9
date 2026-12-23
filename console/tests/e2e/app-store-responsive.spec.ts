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
            distribution: [{ key: 'community', value: ['2.11'] }],
            app_origin: isLocal ? 'local' : 'official',
            service_install: {
                declared: true, ports: [{
                    service: 'caddy', container_port: 80, protocol: 'tcp', scope: 'public', public: mode === 'port',
                    setting: 'W9_HTTP_PORT_SET', endpoints: [{ scheme: 'http', roles: ['gateway'] }],
                }]
            },
        }
        await page.route('**/api/apps/available/*', (route) => route.fulfill({ json: isLocal ? [] : [caddy] }))
        await page.route('**/api/apps/local/available', (route) => route.fulfill({ json: isLocal ? [caddy] : [] }))
        await page.route('**/media/json/app-store-manifest_*.json', (route) => route.fulfill({ json: { apps: [caddy] } }))
        await page.route('**/api/apps/images/prewarm/status?**', (route) => route.fulfill({ json: { status: 'ready' } }))
        await page.route('**/api/settings/domain', (route) => route.fulfill({ json: { wildcard_domain: mode === 'domain' ? 'example.test' : '' } }))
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
        if (mode === 'domain') {
            await expect(dialog.getByRole('textbox').last()).toHaveValue('caddy.example.test')
        } else {
            await expect(dialog.getByRole('button', { name: /add.*domain|添加.*域名/i })).toBeVisible()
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

test('Oracle edition switches the version list and submits the selected package', async ({ page }) => {
    await apiLogin(page)
    const installFor = (service: string, port: number) => ({
        declared: true, ports: [{
            service, container_port: port, protocol: 'tcp', scope: 'public', public: false,
            setting: `W9_${service}_${port}_tcp_PORT_SET`, endpoints: [{ scheme: 'oracle', roles: ['db'] }],
        }]
    })
    const oracle = {
        key: 'oracle', trademark: 'Oracle Database', is_web_app: false, settings: {},
        distribution: [{ key: 'enterprise', value: ['latest'] }, { key: 'community', value: ['21.3.0-xe', 'latest'] }],
        service_install_versions: {
            community: { '21.3.0-xe': installFor('oracleex', 1521), latest: installFor('oracleex', 1521) },
            enterprise: { latest: installFor('oracle', 1521) },
        },
    }
    await page.route('**/api/apps/available/*', (route) => route.fulfill({ json: [oracle] }))
    await page.route('**/api/apps/local/available', (route) => route.fulfill({ json: [] }))
    await page.route('**/api/apps/images/prewarm/status?**', (route) => route.fulfill({ json: { ready: true } }))
    await page.route('**/api/apps/install', (route) => route.fulfill({ json: { app_id: 'oracle-test' } }))
    await page.goto('/appstore')
    await page.getByText('Oracle Database', { exact: true }).first().click()
    const dialog = page.locator(OVERLAY).first()
    const install = dialog.getByRole('button', { name: /^(Install|安装)$/ })
    await install.click()
    const edition = dialog.getByRole('combobox', { name: /Application edition|应用发行版/ })
    const next = dialog.getByRole('button', { name: /^(Next|下一步)$/ })
    const version = dialog.getByRole('combobox').last()
    await expect(edition).toHaveText(/^(Community|社区版)$/)
    await expect(version).toContainText('21.3.0-xe')
    expect((await edition.boundingBox())?.height).toBe((await version.boundingBox())?.height)
    await version.click()
    await expect(dialog.locator('[role="option"]')).toHaveText(['21.3.0-xe', 'latest'])
    await dialog.locator('[role="option"]').filter({ hasText: /^latest$/ }).click()
    await expect(version).toContainText('latest')
    await edition.click()
    await dialog.locator('[role="option"]').filter({ hasText: /^(Enterprise|企业版)$/ }).click()
    await expect(dialog.getByRole('textbox').last()).toHaveValue('latest')
    await next.click()
    await expect(dialog.getByText('1521/TCP')).toBeVisible()
    const submitted = page.waitForRequest((request) => new URL(request.url()).pathname === '/api/apps/install')
    await install.click()
    expect((await submitted).postDataJSON()).toMatchObject({
        app_name: 'oracle', edition: { dist: 'enterprise', version: 'latest' },
        port_groups: [{ id: 'oracle:1521/tcp', mapped_port: null, domains: [] }],
    })
})

test('Kong defaults to the pinned version and skips an occupied recommendation', async ({ page }) => {
    await apiLogin(page)
    const ports = [
        { container_port: 5432, endpoints: [{ scheme: 'postgresql', roles: ['db'] }], can_bind_domain: false },
        { container_port: 8002, usage: 'web-access', endpoints: [{ scheme: 'http', roles: ['admin'] }], can_bind_domain: true },
        { container_port: 8000, usage: 'gateway-traffic', endpoints: [{ scheme: 'http', roles: ['gateway'] }], can_bind_domain: true },
        { container_port: 8001, usage: 'api-access', endpoints: [{ scheme: 'http', roles: ['api'] }], can_bind_domain: true },
    ].map((port) => ({ ...port, service: 'kong', protocol: 'tcp', scope: 'public', public: port.can_bind_domain }))
    const serviceInstall = { declared: true, ports }
    const kong = {
        key: 'kong', trademark: 'Kong', distribution: [{ key: 'community', value: ['3.9', 'latest'] }],
        service_install_versions: { community: { '3.9': serviceInstall, latest: serviceInstall } },
    }
    await page.route('**/api/apps/available/*', (route) => route.fulfill({ json: [kong] }))
    await page.route('**/api/apps/local/available', (route) => route.fulfill({ json: [] }))
    await page.route('**/api/apps/images/prewarm/status?**', (route) => route.fulfill({ json: { status: 'ready' } }))
    await page.route('**/api/settings/domain', (route) => route.fulfill({ json: { wildcard_domain: 'example.test' } }))
    const availability = Promise.withResolvers<void>()
    await page.route('**/api/domains/check', async route => {
        const request = route.request().postDataJSON()
        if (request.availability_only) await availability.promise
        return route.fulfill({
            json: {
                results: (request.domains as string[]).map(domain => ({
                    domain, status: domain === 'kongtest-web-access.example.test' ? 'conflict' : 'ok',
                }))
            }
        })
    })
    await page.goto('/appstore')
    await page.getByText('Kong', { exact: true }).first().click()
    const dialog = page.locator(OVERLAY).first()
    await dialog.getByRole('button', { name: /^(Install|安装)$/ }).click()
    await expect(dialog.getByRole('combobox')).toContainText('3.9')
    await dialog.getByPlaceholder(/erpnext/i).fill('kongtest')
    const availabilityRequest = page.waitForRequest(request => request.url().endsWith('/api/domains/check') && request.postDataJSON().availability_only)
    await dialog.getByRole('button', { name: /^(Next|下一步)$/ }).click()
    await availabilityRequest
    await expect(dialog.getByText('8002/TCP', { exact: true })).toHaveCount(0)
    availability.resolve()
    const domains = dialog.getByRole('textbox', { name: '', exact: true })
    await expect(domains).toHaveCount(3)
    for (const [index, usage] of ['web-access-1', 'gateway-traffic', 'api-access'].entries()) {
        await expect(domains.nth(index)).toHaveValue(`kongtest-${usage}.example.test`)
    }
    await expect(dialog.getByPlaceholder(/^(Closed|未开放)$/)).toHaveCount(4)
    await expect(dialog.getByText(/^(8002|8000|8001|5432)\/TCP$/)).toHaveText(['8002/TCP', '8000/TCP', '8001/TCP', '5432/TCP'])
    await expect(dialog.getByRole('button', { name: /Domain access.*port|已启用域名访问.*端口/i })).toHaveCount(3)
    await expect(dialog.getByText(/^(No domain support|不支持域名)$/)).toBeVisible()
})

test('local WordPress keeps web access when switching to an external database', async ({ page }) => {
    await apiLogin(page)
    const auth = await page.request.get('/api/auth/status')
    expect(auth.ok()).toBeTruthy()
    const authStatus = await auth.json()
    await page.route('**/api/auth/status', (route) => route.fulfill({ json: authStatus }))
    const catalog = await page.request.get('/api/apps/local/available')
    expect(catalog.ok()).toBeTruthy()
    const localApps = await catalog.json() as { key: string; service_install?: { ports?: unknown[]; database_options?: unknown[] } }[]
    test.skip(
        !localApps.some((app) => app.key === 'wordpress' && app.service_install?.ports)
        || localApps.some((app) => app.key === 'wordpress' && (app.service_install?.database_options?.length ?? 0) > 0),
        'Requires the legacy local WordPress services package',
    )
    await page.route('**/api/apps/local/available', (route) => route.fulfill({ json: localApps }))
    await page.route('**/api/apps/available/*', (route) => route.fulfill({ json: [{ key: 'wordpress', trademark: 'WordPress', is_web_app: true }] }))
    await page.route('**/api/apps/install/external-db/test-connection', (route) => {
        expect(route.request().postDataJSON()).toMatchObject({ app_name: 'wordpress', app_origin: 'local' })
        return route.fulfill({ json: { status: 'success', database_type: 'mysql' } })
    })
    await page.route('**/api/apps/install', (route) => route.abort())
    await page.route('**/api/apps/local/install', (route) => route.fulfill({ json: { app_id: 'wordpress' } }))
    await page.route('**/api/settings/domain', (route) => route.fulfill({ json: { wildcard_domain: 'example.test' } }))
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
    await expect(dialog.getByText('content-management', { exact: true })).toBeVisible()
    await expect(dialog.getByText('web-access', { exact: true })).toBeVisible()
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
    const mysql = dialog.getByText('3306/TCP', { exact: true }).locator('../../..')
    await expect(mysql.getByText(/^(No domain support|不支持域名)$/)).toBeVisible()
    await expect(mysql.getByPlaceholder(/^(Closed|未开放)$/)).toHaveValue('')
    await mysql.getByRole('button', { name: /Open public port|开放公网端口/ }).click()
    await mysql.getByPlaceholder(/Enter.*port|请输入端口/).fill('19003')
    await dialog.getByRole('button', { name: /Hide more services|收起更多服务/ }).click()
    await expect(dialog.getByText('3306/TCP')).toHaveCount(0)
    await expand.click()
    await expect(mysql.getByPlaceholder(/Enter.*port|请输入端口/)).toHaveValue('19003')

    await dialog.getByRole('button', { name: /^(Previous|上一步)$/ }).click()
    await dialog.getByRole('combobox').filter({ hasText: /System built-in|系统内置/ }).click()
    await page.locator('[role="option"][data-value="external-db"]').click({ timeout: 5000 })
    const connection = dialog.getByRole('group', { name: /Database connection|数据库连接信息/i })
    for (const [index, value] of ['database.example.test', '3306', 'wordpress', 'wp_user', 'test-password'].entries()) {
        await connection.locator('input').nth(index).fill(value)
    }
    await dialog.getByRole('button', { name: /^(Test connection|测试连接)$/i }).click()
    await expect(dialog.getByRole('button', { name: /^(Test connection|测试连接)$/i })).toBeEnabled()
    await dialog.getByRole('button', { name: /^(Next|下一步)$/ }).click()
    await expect(dialog.getByText('80/TCP', { exact: true })).toBeVisible()
    await expect(dialog.getByText('3306/TCP', { exact: true })).toHaveCount(0)
    const closeWebPort = publicServices.getByRole('button', { name: /Close public port|关闭公网端口/ })
    if (await closeWebPort.count()) await closeWebPort.click()
    await expect(dialog.getByRole('textbox').filter({ visible: true }).last()).toHaveValue('wordpress-web-access.example.test')
    const submitted = page.waitForRequest((request) => new URL(request.url()).pathname === '/api/apps/local/install')
    await install.click()
    expect((await submitted).postDataJSON()).toMatchObject({
        profile: 'external-db',
        port_groups: [{ id: 'wordpress:80/tcp', domains: ['wordpress-web-access.example.test'], mapped_port: null }],
    })
})

for (const shared of [true, false]) {
    test(`Graylog prefers a shared TCP/UDP port when available: ${shared}`, async ({ page }) => {
        await apiLogin(page)
        const graylog = {
            key: 'graylog', trademark: 'Graylog', is_web_app: true, settings: {},
            distribution: [{ dist: 'community', value: ['7.2'] }],
            service_install: {
                declared: true, service: 'graylog', container_port: 5140, protocol: 'tcp', role: 'syslog',
                ports: [...['tcp', 'udp'].map((protocol) => ({
                    service: 'graylog', container_port: 5140, protocol,
                    purpose: 'log-management', usage: 'syslog',
                    scope: 'public', default_open: false, setting: `W9_graylog_5140_${protocol}_PORT_SET`, endpoints: []
                })), { service: 'mongodb', container_port: 27017, protocol: 'tcp', purpose: 'database', scope: 'internal', setting: 'W9_mongodb_27017_tcp_PORT_SET', endpoints: [] }],
                inventory: ['datanode', 'kong-migrations', 'kong-migrations-up'].map(service => ({
                    service, container_port: null, protocol: 'tcp', scope: 'none',
                })),
            },
        }
        await page.route('**/api/apps/available/*', (route) => route.fulfill({ json: [graylog] }))
        await page.route('**/api/apps/local/available', (route) => route.fulfill({ json: [] }))
        await page.route('**/media/json/app-store-manifest_*.json', (route) => route.fulfill({ json: { apps: [graylog] } }))
        await page.route('**/api/apps/images/prewarm/status?**', (route) => route.fulfill({ json: { status: 'ready' } }))
        await page.route('**/api/ports/suggest', (route) => route.fulfill({
            json: {
                suggestions: (route.request().postDataJSON().ports as { key: string; protocols?: string[] }[])
                    .map(({ key, protocols = [] }) => ({
                        key,
                        port: protocols.length === 2 ? (shared ? 9006 : null) : protocols.includes('udp') ? 9007 : 9006
                    })),
            }
        }))
        await page.route('**/api/ports/check?**', (route) => {
            const query = new URL(route.request().url()).searchParams
            const port = Number(query.get('ports'))
            return route.fulfill({
                json: {
                    results: [{
                        port,
                        available: shared || port !== 9006 || query.get('protocol') !== 'udp', reason: null,
                    }]
                }
            })
        })

        await page.goto('/appstore')
        await page.getByText('Graylog', { exact: true }).first().click()
        const dialog = page.locator(OVERLAY).first()
        await dialog.getByRole('button', { name: /^(Install|安装)$/ }).click()
        await dialog.getByRole('button', { name: /^(Next|下一步)$/ }).click()
        await expect(dialog.getByText('graylog', { exact: true })).toHaveCount(1)
        await expect(dialog.getByText('log-management', { exact: true }).locator('..')).toHaveCSS('grid-row-end', 'span 2')
        for (const [protocol, port] of [['TCP', '9006'], ['UDP', shared ? '9006' : '9007']]) {
            const label = dialog.getByText(`5140/${protocol}`, { exact: true })
            await expect(label.locator('..').getByText('syslog', { exact: true })).toBeVisible()
            const row = label.locator('../../..')
            await row.getByRole('button', { name: /Open public port|开放公网端口/ }).click()
            await expect(row.getByPlaceholder(/Enter.*port|请输入端口/)).toHaveValue(port)
        }
        await dialog.getByRole('button', { name: /Show more services|展开更多服务/ }).click()
        await expect(dialog.getByText('database', { exact: true })).toBeVisible()
        await expect(dialog.getByText('27017/TCP', { exact: true })).toBeVisible()
        for (const service of ['datanode', 'kong-migrations', 'kong-migrations-up']) {
            await expect(dialog.getByText(service, { exact: true })).toHaveCount(0)
        }
    })
}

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

test('official WordPress submits a V3 external database selection', async ({ page }) => {
    test.setTimeout(60_000)
    await page.setViewportSize({ width: 1400, height: 900 })
    await apiLogin(page)
    const wordpress = {
        key: 'wordpress', trademark: 'WordPress', is_web_app: true, settings: {},
        distribution: [{ key: 'community', value: ['7.1'] }],
        service_install: {
            declared: true,
            default_scheme: 'http',
            ports: [
                {
                    service: 'wordpress', container_port: 80, protocol: 'tcp', scope: 'public', public: true,
                    setting: 'W9_HTTP_PORT_SET', endpoints: [{ scheme: 'http', roles: ['web'] }],
                },
                {
                    service: 'mysql', container_port: 3306, protocol: 'tcp', scope: 'internal', public: false,
                    setting: 'W9_mysql_3306_tcp_PORT_SET', endpoints: [],
                },
            ],
            database_options: [{
                service: 'mysql', internal_driver: 'mysql', external_only: false,
                drivers: [{ driver: 'mysql', default_port: 3306 }, { driver: 'mariadb', default_port: 3306 }],
                database_required: true,
                note: 'WordPress recommends MySQL 8.0+ or MariaDB 10.11+.',
            }],
        },
    }
    await page.route('**/api/apps/available/*', (route) => route.fulfill({ json: [wordpress] }))
    await page.route('**/api/apps/local/available', (route) => route.fulfill({ json: [] }))
    await page.route('**/media/json/app-store-manifest_*.json', (route) => route.fulfill({ json: { apps: [wordpress] } }))
    await page.route('**/api/apps/images/prewarm/status?**', (route) => route.fulfill({ json: { status: 'ready' } }))
    await page.route('**/api/settings/domain', (route) => route.fulfill({ json: { wildcard_domain: 'example.test' } }))
    await page.route('**/api/ports/suggest', (route) => route.fulfill({
        json: {
            suggestions: (route.request().postDataJSON().ports as { key: string }[])
                .map(({ key }) => ({ key, port: 9001 })),
        },
    }))
    await page.route('**/api/ports/check?**', (route) => route.fulfill({
        json: { results: [{ port: Number(new URL(route.request().url()).searchParams.get('ports')), available: true, reason: null }] },
    }))
    await page.route('**/api/domains/check', (route) => route.fulfill({
        json: { results: (route.request().postDataJSON().domains as string[]).map((domain) => ({ domain, status: 'ok' })) },
    }))
    let testedPayload: Record<string, unknown> | null = null
    await page.route('**/api/apps/install/external-db/test-connection', (route) => {
        testedPayload = route.request().postDataJSON()
        return route.fulfill({ json: { status: 'success', database_type: 'mysql' } })
    })
    await page.route('**/api/apps/install', (route) => route.fulfill({ json: { app_id: 'wordpress' } }))

    await page.goto('/appstore')
    await page.getByText('WordPress', { exact: true }).first().click()
    const dialog = page.locator(OVERLAY).first()
    await dialog.getByRole('button', { name: /^(Install|安装)$/ }).click()
    const install = dialog.getByRole('button', { name: /^(Install|安装)$/ })
    const modeSelect = dialog.getByRole('combobox').filter({ hasText: /System built-in|系统内置/ })
    await expect(dialog.getByText('WordPress recommends MySQL 8.0+ or MariaDB 10.11+.')).toHaveCount(0)
    await modeSelect.click()
    await page.locator('[role="option"]').filter({ hasText: /External database|外接数据库/ }).click()
    const connection = dialog.getByRole('group', { name: /Database connection info|数据库连接信息/ })
    await expect(connection).toBeVisible()
    await expect(dialog.getByText('WordPress recommends MySQL 8.0+ or MariaDB 10.11+.')).toBeVisible()
    await expect(dialog.getByText(/^(Database type|数据库类型)$/)).toHaveCount(0)
    const connectionInputs = connection.locator('input:not([type="hidden"]):not([aria-hidden="true"])')
    await dialog.getByRole('button', { name: /^(Next|下一步)$/ }).click()
    await expect(dialog.getByText(/Database host is required|数据库主机不能为空/)).toBeVisible()
    await expect(connection).toBeVisible()
    await connectionInputs.nth(0).fill('database.example.test')
    await connectionInputs.nth(1).fill('3307')
    await connectionInputs.nth(2).fill('wordpress')
    await connectionInputs.nth(3).fill('wp_user')
    await connectionInputs.nth(4).fill('secret-password')
    await dialog.getByRole('button', { name: /^(Next|下一步)$/ }).click()
    await expect(page.getByText(/Test the database connection successfully before installing|请先测试数据库连接并确认成功/)).toBeVisible()
    await expect(connection).toBeVisible()
    await dialog.getByRole('button', { name: /^(Test connection|测试连接)$/ }).click()
    await expect.poll(() => testedPayload).toMatchObject({
        app_name: 'wordpress', service: 'mysql', driver: 'mysql', host: 'database.example.test',
        port: 3307, database: 'wordpress', username: 'wp_user', password: 'secret-password',
    })
    await expect(dialog.getByRole('button', { name: /^(Test passed|测试通过)$/ })).toBeVisible()

    await dialog.getByRole('button', { name: /^(Next|下一步)$/ }).click()
    await expect(dialog.getByText('80/TCP', { exact: true })).toBeVisible()
    const submitted = page.waitForRequest((request) => new URL(request.url()).pathname === '/api/apps/install')
    await install.click()
    const payload = (await submitted).postDataJSON()
    expect(payload).toMatchObject({
        app_name: 'wordpress',
        external_databases: {
            mysql: {
                driver: 'mysql', host: 'database.example.test', port: 3307,
                database: 'wordpress', user: 'wp_user', password: 'secret-password',
            },
        },
    })
    expect(payload).not.toHaveProperty('profile')
})
