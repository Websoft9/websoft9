import { expect, test, type Page } from '@playwright/test'

import { currentDelta, measureScope } from './scope-geometry'

/**
 * The same content-scoped overlay rule as the app store, for an installed application's detail page.
 *
 * This page is rendered through a child route (`/myapps/:appId`) inside the shell, so its overlay is
 * a sibling of the content area rather than a child of it. It therefore has its own copy of the
 * "measure the content area and follow it" logic and its own regression test - plus a check that the
 * layout switches through the container query instead of the viewport.
 */

const username = process.env.W9_USER || 'websoft9'
const password = process.env.W9_PASSWORD || 'Websoft9@'

const OVERLAY = '.myapps-detail-overlay'
// 1000px 视口下内容列约 780px,正好落在容器查询的 820px 断点内侧;
// 再窄会切到移动端外壳,那是另一套布局,不在本用例范围内。
const NARROW_VIEWPORT = 1000

test('access tables show usage beside each port and offer domain binding only on eligible rows', async ({ page }) => {
    test.setTimeout(60_000)
    await page.setViewportSize({ width: 1440, height: 900 })
    await apiLogin(page)
    const appId = await firstInstalledAppId(page)
    const appDetailUrl = `/api/apps/${appId}`
    const appDetail = await (await page.request.get(appDetailUrl)).json()
    const taskContainer = (name: string, exitCode: number) => ({
        Names: [`/${name}`], Labels: { 'com.docker.compose.service': name },
        State: 'exited', Status: `Exited (${exitCode}) a minute ago`,
    })
    await page.route(url => url.pathname === appDetailUrl, route =>
        route.fulfill({
            json: {
                ...appDetail, has_access: true, has_databases: false,
                containers: [...(appDetail.containers ?? []), taskContainer('test-migration-ok', 0),
                { ...taskContainer('test-migration-with-port', 0), Ports: [{ PrivatePort: 9090, Type: 'tcp' }] },
                taskContainer('test-unaddressable', 1)],
            }
        }))
    const service = 'log-collector'
    const initialNote = 'Read the temporary admin password from the container logs.'
    const loginNote = 'Sign in with the root account after initialization.'
    const group = (container_port: number, protocol: string, usage: string) => ({
        service, container_port, protocol, usage, roles: [], entries: [], bindings: [],
    })
    let hasAlternateWordPressDomain = true
    let hasThirdWordPressDomain = true
    let hasPlainDomain = true
    let webRootDomain = 'plain.example.test'
    let rootDomain = 'site.example.test'
    const alternateWordPressDomain = 'wordpress-secondary-access.example.test'
    await page.route(url => url.pathname === `/api/apps/${appId}/access`, route => route.fulfill({
        json: {
            app_id: appId,
            profile: { enabled: false }, candidates: [], proxy_hosts: [], certificates: [],
            credentials: [
                { kind: 'initial', source: 'instance-config', field: 'setup-username', roles: ['dashboard'], note: initialNote },
                { kind: 'initial', source: 'container-log', field: 'setup-password', roles: ['dashboard'], note: initialNote },
                { kind: 'login', source: 'instance-config', field: 'username', roles: ['dashboard'], value: 'admin', note: loginNote },
                { kind: 'login', source: 'instance-config', field: 'password', roles: ['dashboard'], note: loginNote },
            ],
            service_purposes: {
                [service]: 'content-management', db: 'database',
                'test-migration-ok': 'database-migration', 'test-migration-with-port': 'database-migration',
                'test-unaddressable': 'worker',
            },
            service_groups: [
                {
                    ...group(9000, 'tcp', 'web-access'), domain_scheme: 'http', roles: ['dashboard'],
                    can_set_primary_domain: true,
                    primary_domain: webRootDomain,
                    configured_port: 19090,
                    entries: [{ role: 'dashboard', url: 'https://logs.example.test/', ...(hasPlainDomain ? { direct_url: 'http://192.0.2.10:19090/' } : {}) }],
                    bindings: [
                        ...(hasPlainDomain ? [{ proxy_id: 1, domain_names: ['plain.example.test'], certificate_id: null }] : []),
                        { proxy_id: 2, domain_names: ['logs.example.test', 'logs-alias.example.test'], certificate_id: 9 },
                    ],
                },
                { ...group(5140, 'tcp', 'syslog'), roles: ['api'], internal_address: 'sample-collector:5140' },
                group(5140, 'udp', 'syslog'),
                { ...group(5432, 'tcp', ''), service: 'db', mapped_port: 19003 },
                { service: 'datanode', container_port: null, protocol: 'tcp', roles: [], entries: [], bindings: [] },
                {
                    ...group(80, 'tcp', 'web-access'), service: 'wordpress', domain_scheme: 'http', roles: ['web'],
                    entries: [{ role: 'web', url: 'https://site.example.test/' }],
                    primary_domain: rootDomain,
                    bindings: [
                        { proxy_id: 3, domain_names: ['site.example.test'], certificate_id: 9 },
                        ...(hasThirdWordPressDomain ? [{ proxy_id: 6, domain_names: ['disabled.example.test'], enabled: false }] : []),
                        ...(hasAlternateWordPressDomain ? [{ proxy_id: 4, domain_names: [alternateWordPressDomain], certificate_id: null }] : []),
                        ...(hasThirdWordPressDomain ? [{ proxy_id: 5, domain_names: ['other.example.test'], certificate_id: 10 }] : []),
                    ],
                },
            ],
        }
    }))
    await page.route(`**/api/apps/${appId}/access/credentials/*`, route => {
        const field = new URL(route.request().url()).pathname.split('/').at(-1)
        const isLog = field === 'setup-password'
        return route.fulfill({ json: { field, status: 'ready', source: isLog ? 'container-log' : 'instance-config', content: isLog ? 'test-log-output' : 'test-admin' } })
    })

    await page.goto(`/myapps/${appId}?tab=container`)
    await expect(page.getByText('test-migration-with-port', { exact: true })).toBeVisible({ timeout: 15_000 })
    await expect(page.getByText('test-migration-ok', { exact: true })).toHaveCount(0)
    await expect(page.getByText('test-unaddressable', { exact: true })).toHaveCount(0)
    await page.goto(`/myapps/${appId}?tab=access`)
    const settings = page.locator('.myapps-access-table.is-network')
    await expect(settings).toBeVisible({ timeout: 20000 })
    await expect(settings.locator('.myapps-access-service-cell').filter({ hasText: service })).toHaveAttribute('rowspan', '3')
    await expect(settings.getByText('datanode', { exact: true })).toHaveCount(0)
    await expect(settings.getByText('content-management', { exact: true })).toBeVisible()
    await expect(settings.getByRole('columnheader')).toHaveCount(4)
    const web = settings.getByRole('row').filter({ hasText: '9000/TCP' })
    await expect(web.getByTitle('HTTP', { exact: true }).locator('.lucide-shield-off')).toBeVisible()
    await expect(web.getByTitle('HTTPS', { exact: true }).locator('.lucide-shield-check')).toBeVisible()
    await expect(web.getByRole('cell').filter({ hasText: '9000/TCP' }).locator('xpath=following-sibling::td[1]')).toHaveText('web-access')
    const portField = (await web.locator('.myapps-access-port-field').boundingBox())!
    const usageCell = (await web.getByRole('cell', { name: 'web-access', exact: true }).boundingBox())!
    expect(portField.x + portField.width).toBeLessThan(usageCell.x)
    await expect(settings.getByRole('cell', { name: 'syslog', exact: true })).toHaveCount(2)
    await expect(web.locator('.myapps-access-domain-add')).toHaveCount(1)
    await expect(settings.getByText('5140/TCP', { exact: true })).toBeVisible()
    await expect(settings.getByText('5140/UDP', { exact: true })).toBeVisible()
    await expect(settings.getByRole('row').filter({ hasText: '5140/UDP' }).locator('.myapps-access-port-placeholder')).toBeVisible()
    const result = page.locator('.myapps-access-table.is-result')
    await expect(settings.getByRole('row').filter({ hasText: '5432/TCP' })).toContainText('db')
    await expect(result.getByRole('row').filter({ hasText: 'sample-collector:5140' })).toContainText('api')
    for (const table of [result, settings]) {
        const purpose = table.getByText('content-management', { exact: true })
        await expect(purpose).toBeVisible()
        expect(await purpose.evaluate(element => {
            const range = document.createRange()
            range.selectNodeContents(element)
            return range.getClientRects().length
        })).toBe(1)
    }
    await expect(result.getByText('dashboard', { exact: true })).toBeVisible()
    const dashboard = result.getByRole('row').filter({ hasText: 'dashboard' })
    const credential = dashboard.locator('.myapps-access-cred-link')
    await expect(credential).toHaveText(/查看|View/)
    await expect(credential.locator('svg')).toHaveCount(0)
    await expect(credential).toHaveCSS('border-top-width', '0px')
    await expect(dashboard.locator('td:last-child')).toHaveClass('myapps-access-more-cell')
    await credential.click()
    const credentialsDialog = page.getByRole('dialog')
    const credentialGroups = credentialsDialog.locator('.myapps-runtime-credentials')
    await expect(credentialGroups).toHaveCount(2)
    await expect(credentialsDialog.getByRole('heading', { name: /凭证/ })).toHaveCount(0)
    for (const credentialGroup of await credentialGroups.all()) {
        await expect(credentialGroup.getByRole('heading', { level: 3 })).toBeVisible()
        const fields = credentialGroup.locator('.myapps-access-credential-fields')
        await expect(fields.getByRole('heading')).toHaveCount(0)
        await expect(fields).toHaveCSS('border-top-width', '1px')
        await expect(fields).toHaveCSS('border-radius', '0px')
        await expect(credentialGroup).toHaveCSS('border-top-width', '1px')
        await expect(credentialGroup).toHaveCSS('border-radius', '0px')
    }
    await expect(credentialGroups.first().getByText('test-admin', { exact: true })).toBeVisible()
    const initialRows = credentialGroups.first().locator('.myapps-creds-row')
    await expect(initialRows).toHaveCount(2)
    await expect(initialRows.first().locator('.myapps-creds-label')).toHaveText(/^(用户名|Username)$/)
    const passwordRow = initialRows.nth(1)
    await expect(passwordRow.locator('.myapps-creds-label')).toHaveText(/^(密码|Password)$/)
    const fetchCredential = passwordRow.getByRole('button', { name: /获取密码|Get Password/ })
    await expect(fetchCredential).toBeVisible()
    await expect(credentialGroups.first().locator('.myapps-creds-value')).toHaveCSS('border-top-width', '1px')
    const fetchBox = (await fetchCredential.boundingBox())!
    const usernameBox = (await initialRows.first().boundingBox())!
    expect(fetchBox.y).toBeGreaterThanOrEqual(usernameBox.y + usernameBox.height)
    const loginRows = credentialGroups.last().locator('.myapps-creds-row')
    await expect(loginRows).toHaveCount(2)
    await expect(loginRows.nth(1)).toHaveCSS('border-top-width', '0px')
    await expect(loginRows.nth(1).locator('.myapps-creds-dots')).toBeVisible()
    await expect(credentialGroups.first().getByText(/首次设置临时密码|Temporary setup password/)).toHaveCount(0)
    await expect(credentialsDialog.getByText(initialNote, { exact: true })).toHaveCount(0)
    await expect(credentialsDialog.getByText(loginNote, { exact: true })).toHaveCount(0)
    const tooltip = page.getByRole('tooltip')
    await credentialGroups.first().locator('.myapps-access-credential-help').hover()
    await expect(tooltip).toHaveText(initialNote)
    await expect(tooltip.locator('.MuiTooltip-tooltip')).toHaveCSS('border-radius', '0px')
    await credentialGroups.first().getByRole('heading').hover()
    await expect(tooltip).toBeHidden()
    await fetchCredential.focus()
    await page.keyboard.press('Tab')
    await expect(credentialGroups.last().locator('.myapps-access-credential-help')).toBeFocused()
    await expect(tooltip).toHaveText(loginNote)
    await page.keyboard.press('Tab')
    await expect(tooltip).toBeHidden()
    await fetchCredential.click()
    await expect(passwordRow.getByText('test-log-output')).toBeVisible()
    const output = (await passwordRow.locator('.myapps-runtime-credential-result').boundingBox())!
    expect(output.y).toBeGreaterThan(fetchBox.y + fetchBox.height)
    const copyOutput = credentialGroups.first().locator('.myapps-runtime-output-actions').getByRole('button', { name: /复制内容|Copy/ })
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
    await copyOutput.click()
    await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe('test-log-output')
    await page.evaluate(async () => {
        await navigator.clipboard.writeText('old clipboard value')
        Object.defineProperty(navigator.clipboard, 'writeText', {
            value: () => Promise.reject(new DOMException('Clipboard access denied', 'NotAllowedError')),
        })
    })
    await copyOutput.click()
    await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe('test-log-output')
    await page.evaluate(() => { document.execCommand = () => false })
    await copyOutput.click()
    await expect(page.getByText(/复制失败|Copied failed/, { exact: true })).toBeVisible()
    expect((await credentialsDialog.boundingBox())?.width).toBeGreaterThan(640)
    await credentialsDialog.getByRole('button', { name: /^(关闭|Close)$/ }).click()
    await expect(credentialsDialog).toBeHidden()
    await dashboard.locator('.myapps-access-more-cell button').click()
    await expect(page.getByRole('menuitem').first()).toHaveAttribute('href', 'https://logs.example.test/')
    await expect(page.getByRole('menuitem')).toHaveCount(3)
    await expect(page.getByRole('menuitem', { name: /使用 IP 访问|Open via IP/ })).toHaveAttribute('href', 'http://192.0.2.10:19090/')
    await expect(result.locator('.myapps-access-service-cell').first()).toHaveCSS('font-size', '12px')
    for (const item of await page.getByRole('menuitem').all()) {
        await expect(item).toHaveCSS('font-size', '12px')
    }
    await expect(page.locator('.MuiMenu-paper')).toHaveCSS('border-radius', '0px')
    const copyAddress = page.getByRole('menuitem', { name: /复制地址|Copy address/i })
    await page.evaluate(() => { Reflect.deleteProperty(document, 'execCommand') })
    await copyAddress.click()
    await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe('https://logs.example.test/')
    const copyNotice = page.getByRole('alert').filter({ hasText: /复制成功|Copied successfully/ })
    await expect(copyNotice).toHaveCSS('border-radius', '0px')
    await copyNotice.getByRole('button').click()
    await expect(page.locator('.MuiSnackbar-root')).toHaveCount(0)
    await dashboard.locator('.myapps-access-more-cell button').click()
    await page.evaluate(() => { document.execCommand = () => false })
    await copyAddress.click()
    await expect(page.getByRole('alert').filter({ hasText: /复制失败|Copy failed/ })).toBeVisible()
    await expect(copyNotice).toHaveCount(0)
    await result.getByRole('row').filter({ hasText: 'sample-collector:5140' }).locator('.myapps-access-more-cell button').click()
    await expect(page.getByRole('menuitem')).toHaveCount(1)
    await expect(page.getByRole('menuitem')).not.toHaveAttribute('href')
    await page.keyboard.press('Escape')
    await page.route('**/api/settings/domain', route => route.fulfill({ json: { wildcard_domain: 'apps.example.test' } }))
    await page.route(url => url.pathname === `/api/apps/${appId}/access/root-url`, async route => {
        const request = route.request().postDataJSON()
        expect(request).toMatchObject({ service, container_port: 9000 })
        webRootDomain = request.domain_name
        await route.fulfill({ json: { root_url: webRootDomain, updated: true } })
    })
    for (const domain of ['logs.example.test', 'plain.example.test']) {
        const line = web.locator('.myapps-access-domain-line').filter({ has: page.getByRole('link', { name: domain, exact: true }) })
        const switchRoot = line.getByRole('button', { name: new RegExp(`Root URL.*${domain}`) })
        await expect(line.locator('a + button')).toBeVisible()
        await expect(web.locator('.myapps-access-domain-cell-actions .myapps-access-chip-star')).toHaveCount(0)
        await switchRoot.click()
        await page.getByRole('dialog').getByRole('button', { name: /^(确定|Confirm)$/ }).click()
        await expect(line.locator('.myapps-access-chip-star.is-on')).toBeVisible()
    }
    await page.route('**/api/domains/check', route => {
        const request = route.request().postDataJSON()
        return route.fulfill({
            json: {
                results: (request.domains as string[]).map(domain => ({
                    domain, status: domain.startsWith('occupied.') || (domain === 'plain.example.test' && request.exclude_proxy_id !== 1)
                        ? 'conflict' : 'ok',
                }))
            }
        })
    })
    await web.locator('.myapps-access-domain-cell').filter({ hasText: 'plain.example.test' })
        .getByRole('button', { name: /^(Edit|编辑)$/ }).click()
    const editDialog = page.getByRole('dialog')
    await expect(editDialog.getByRole('textbox')).toHaveValue('plain.example.test')
    const editStatus = editDialog.getByRole('button', { name: /解析正常|Resolved/ })
    await editStatus.hover()
    const domainTooltip = page.getByRole('tooltip').filter({ hasText: /解析正常|Resolved/ })
    await expect(domainTooltip).toBeVisible()
    await expect(domainTooltip).toHaveCSS('z-index', '1600')
    await editDialog.getByRole('button', { name: /取消|cancel/i }).click()
    await web.locator('.myapps-access-domain-add').click()
    const bindDialog = page.getByRole('dialog')
    const domainInput = bindDialog.getByRole('textbox')
    expect(appDetail.app_name).toBeTruthy()
    const domainPrefix = (appDetail.app_name as string).toLowerCase().replace(/[^a-z0-9-]+/g, '-')
    await expect(domainInput).toHaveValue(`${domainPrefix}-log-collector-9000-tcp.apps.example.test`)
    const statusButton = bindDialog.locator('.myapps-domain-chip-field').getByRole('button', { name: /解析正常|Resolved/ })
    await expect(statusButton).toBeVisible()
    await expect(bindDialog.locator('.myapps-domain-chip-mirror-suffix')).toHaveText('.apps.example.test')
    const editedDomain = `${domainPrefix}-custom.apps.example.test`
    await domainInput.fill(editedDomain)
    const bindPath = `/api/apps/${encodeURIComponent(appId)}/access/domains`
    await page.route(url => url.pathname === bindPath, async route => {
        await route.fulfill({ status: 409, json: { details: 'Test bind request' } })
    }, { times: 1 })
    await domainInput.fill('occupied.apps.example.test')
    await bindDialog.getByRole('button', { name: /保存配置|save configuration/i }).click()
    await expect(bindDialog.getByText(/occupied\.apps\.example\.test: (已被其它应用占用|Used by another app)/)).toBeVisible()
    await domainInput.fill(editedDomain)
    const bindResponse = page.waitForResponse(response => new URL(response.url()).pathname === bindPath && response.request().method() === 'PUT')
    await bindDialog.getByRole('button', { name: /保存配置|save configuration/i }).click()
    expect((await bindResponse).request().postDataJSON()).toMatchObject({ domain_names: [editedDomain], service, container_port: 9000 })
    await bindDialog.getByRole('button', { name: /取消|cancel/i }).click()
    await expect(bindDialog).toBeHidden()
    await page.route(url => url.pathname === `/api/apps/${appId}/access/domains/1`, async route => {
        webRootDomain = new URL(route.request().url()).searchParams.get('replacement_domain') ?? ''
        expect(webRootDomain).toBe('logs-alias.example.test')
        hasPlainDomain = false
        await route.fulfill({ status: 204 })
    })
    await web.locator('.myapps-access-domain-cell').first().getByRole('button', { name: /删除域名|Delete domain/i }).click()
    const deleteDialog = page.getByRole('dialog')
    await expect(deleteDialog.getByRole('radio')).toHaveCount(2)
    await deleteDialog.getByRole('radio', { name: 'https://logs-alias.example.test' }).check()
    await deleteDialog.getByRole('button', { name: /删除域名|Delete domain/i }).click()
    await expect(web.locator('.myapps-access-domain-line').first()).toHaveText('logs-alias.example.test')
    await web.locator('.myapps-access-domain-cell').getByRole('button', { name: /删除域名|Delete domain/i }).click()
    await expect(deleteDialog.getByRole('radio')).toHaveCount(0)
    await expect(deleteDialog.locator('#myapps-delete-domain-impact')).toHaveCount(0)
    await expect(deleteDialog.getByRole('button', { name: /删除域名|Delete domain/i })).toBeEnabled()
    await deleteDialog.getByRole('button', { name: /取消|Cancel/ }).click()
    const wordpress = settings.getByRole('row').filter({ hasText: 'site.example.test' })
    const domainButtons = [web.locator('.myapps-access-domain-add'), wordpress.locator('.myapps-access-domain-add')]
    const addButtonPositions = await Promise.all(domainButtons.map(button => button.boundingBox()))
    expect(addButtonPositions[0]!.x).toBeCloseTo(addButtonPositions[1]!.x, 0)
    const shields = await web.locator('.myapps-access-domain-ssl svg').evaluateAll(icons => icons.map(icon => {
        const { width, height } = icon.getBoundingClientRect()
        return [width, height]
    }))
    expect(shields).toEqual([[16, 16]])
    const deleteWordPressBinding = (domain: string) => wordpress.locator('.myapps-access-domain-cell').filter({ hasText: domain })
        .getByRole('button', { name: /删除域名|Delete domain/i }).click()
    const wordPressDomainLinks = wordpress.locator('.myapps-access-domain-cell .myapps-access-address-link')
    await expect(wordPressDomainLinks).toHaveText(['site.example.test', 'other.example.test', 'disabled.example.test', alternateWordPressDomain])
    await deleteWordPressBinding('site.example.test')
    const deleteDescription = deleteDialog.locator('#myapps-delete-domain-description')
    await expect(deleteDescription).toContainText(/当前 Root URL|current Root URL/i)
    await expect(deleteDescription).toContainText('site.example.test')
    await expect(deleteDescription).toHaveCSS('font-weight', '400')
    const replacementGroup = deleteDialog.getByRole('group', { name: /新的 Root URL|new Root URL/i })
    await expect(replacementGroup).toBeVisible()
    await expect(replacementGroup).toHaveCSS('border-top-width', '0px')
    await expect(deleteDialog.getByRole('radio', { name: `http://${alternateWordPressDomain}` })).toBeChecked()
    await expect(deleteDialog.getByRole('radio', { name: /disabled\.example\.test/ })).toHaveCount(0)
    await expect(deleteDescription).not.toContainText(/重新部署|redeploy/i)
    await expect(deleteDialog.locator('#myapps-delete-domain-rebuild')).toHaveCount(0)
    const deleteDialogWidth = (await deleteDialog.boundingBox())!.width
    await page.route(url => url.pathname === `/api/apps/${appId}/access/domains/3`, async route => {
        expect(new URL(route.request().url()).searchParams.get('replacement_domain')).toBe('other.example.test')
        await route.fulfill({ status: 409, json: { details: 'Replacement domain is no longer available' } })
    }, { times: 1 })
    const otherReplacement = deleteDialog.getByRole('radio', { name: 'https://other.example.test' })
    const otherReplacementRow = replacementGroup.locator('label').filter({ hasText: 'https://other.example.test' })
    await expect(otherReplacementRow).toHaveCSS('border-left-color', 'rgba(0, 0, 0, 0)')
    await otherReplacementRow.getByText('https://other.example.test').click()
    await expect(otherReplacement).toBeChecked()
    await expect(otherReplacementRow).not.toHaveCSS('border-left-color', 'rgba(0, 0, 0, 0)')
    await expect(otherReplacementRow).not.toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
    await deleteDialog.getByRole('button', { name: /删除域名|Delete domain/i }).click()
    await expect(deleteDialog.getByRole('alert')).toContainText('Replacement domain is no longer available')
    await expect(otherReplacement).toBeChecked()
    await deleteDialog.getByRole('button', { name: /取消|Cancel/ }).click()
    await page.route(url => url.pathname === `/api/apps/${appId}/access/domains/5`, async route => {
        expect(new URL(route.request().url()).searchParams.has('fallback')).toBe(false)
        hasThirdWordPressDomain = false
        await route.fulfill({ status: 204 })
    })
    await deleteWordPressBinding('other.example.test')
    await expect(deleteDialog.locator('fieldset')).toHaveCount(0)
    await expect(deleteDialog.getByText(/Root URL|site\.example\.test/)).toHaveCount(0)
    await deleteDialog.getByRole('button', { name: /删除域名|Delete domain/i }).click()
    await expect(deleteDialog).toBeHidden()
    expect(await wordpress.getByRole('cell', { name: 'web-access', exact: true }).evaluate(element => {
        const range = document.createRange()
        range.selectNodeContents(element)
        return range.getClientRects().length
    })).toBe(1)
    const alternateLink = wordpress.getByRole('link', { name: alternateWordPressDomain })
    await expect(alternateLink).toHaveCSS('white-space', 'nowrap')
    const domainLayout = await alternateLink.evaluate(element => {
        const row = element.closest('.myapps-access-domain-cell')!
        const widths = [element, element.parentElement!, element.parentElement!.parentElement!, row.firstElementChild!, row.lastElementChild!, row, row.closest('td')!]
            .map(node => `${node.className}:${node.clientWidth}/${getComputedStyle(node).display}`)
        return { textWidth: element.scrollWidth, linkWidth: element.clientWidth, widths }
    })
    expect(domainLayout.textWidth, domainLayout.widths.join(', ')).toBeLessThanOrEqual(domainLayout.linkWidth)
    const addWordPressDomain = wordpress.getByRole('button', { name: /添加域名|Add domain/i })
    await expect(addWordPressDomain.locator('.myapps-access-domain-add-label')).toBeHidden()
    await settings.evaluate(element => element.style.setProperty('min-width', '1200px'))
    await expect(addWordPressDomain.locator('.myapps-access-domain-add-label')).toBeVisible()
    expect(await alternateLink.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
    await settings.evaluate(element => element.style.removeProperty('min-width'))
    let releaseFirstRootRequest: () => void = () => undefined
    const firstRootResponse = new Promise<void>(resolve => { releaseFirstRootRequest = resolve })
    let rootAttempts = 0
    await page.route(url => url.pathname === `/api/apps/${appId}/access/root-url`, async route => {
        rootAttempts += 1
        if (rootAttempts === 1) {
            await firstRootResponse
            await route.fulfill({ status: 409, json: { details: 'Test redeploy failed' } })
        } else {
            rootDomain = alternateWordPressDomain
            await route.fulfill({ json: { root_url: rootDomain, updated: true } })
        }
    })
    await wordpress.getByRole('button', { name: new RegExp(`Root URL.*${alternateWordPressDomain}`) }).click()
    const rootUrlTarget = deleteDialog.locator('#myapps-root-url-target')
    await expect(rootUrlTarget).toContainText(alternateWordPressDomain)
    await expect(rootUrlTarget).toContainText('Root URL')
    await expect(deleteDialog.getByText(/当前主地址|Current primary address|页面跳转|redirects and links/)).toHaveCount(0)
    await expect(deleteDialog.locator('#myapps-root-url-impact')).toContainText(/重新部署|redeploy/)
    expect(deleteDialogWidth).toBeGreaterThan(480)
    expect((await deleteDialog.boundingBox())!.width).toBeCloseTo(deleteDialogWidth, 0)
    const confirmRoot = deleteDialog.getByRole('button', { name: /^(确定|Confirm)$/ })
    await expect(deleteDialog).toHaveCSS('border-radius', '0px')
    await expect(deleteDialog.locator('..')).toHaveCSS('align-items', 'flex-start')
    await expect(confirmRoot).toHaveCSS('border-radius', '0px')
    await confirmRoot.click()
    await expect(deleteDialog.getByRole('status')).toContainText(alternateWordPressDomain)
    await expect(confirmRoot).toBeDisabled()
    await page.keyboard.press('Escape')
    await expect(deleteDialog).toBeVisible()
    releaseFirstRootRequest()
    await expect(deleteDialog.getByRole('alert')).toContainText('Test redeploy failed')
    await confirmRoot.click()
    await expect(deleteDialog).toBeHidden()
    await expect(page.getByText(/Root URL 已更新|Root URL updated/)).toBeVisible()

    const deleteButton = deleteDialog.getByRole('button', { name: /删除域名|Delete domain/i })
    await page.route(url => url.pathname === `/api/apps/${appId}/access/domains/4`, async route => {
        expect(new URL(route.request().url()).searchParams.has('fallback')).toBe(false)
        hasAlternateWordPressDomain = false
        rootDomain = 'site.example.test'
        await route.fulfill({ status: 204 })
    })
    await expect(wordPressDomainLinks).toHaveText([alternateWordPressDomain, 'site.example.test'])
    await wordpress.locator('.myapps-access-domain-cell').filter({ hasText: alternateWordPressDomain })
        .getByRole('button', { name: /删除域名|Delete domain/i }).click()
    await expect(deleteDialog.getByText(/Root URL.*https:\/\/site\.example\.test/)).toBeVisible()
    await expect(deleteDialog.getByRole('radio')).toHaveCount(0)
    await deleteButton.click()
    await expect(deleteDialog).toBeHidden()
    await wordpress.getByRole('button', { name: /删除域名|Delete domain/i }).click()
    await expect(deleteDescription).toContainText(/确认删除当前域名绑定|delete the current domain binding/i)
    await expect(deleteDescription).toContainText('site.example.test')
    const accessChoiceGroup = deleteDialog.getByRole('group', { name: /应用未开放公网端口|this app has no open public port/i })
    await expect(accessChoiceGroup.getByText(/打开一个推荐的公网端口，并重新部署应用|open a recommended public port and redeploy the app/i)).toBeVisible()
    await expect(accessChoiceGroup).toHaveCSS('border-top-width', '0px')
    await expect(deleteButton).toBeEnabled()
    const internal = deleteDialog.getByRole('radio', { name: /仅保留内网访问|internal network access only/i })
    const publish = deleteDialog.getByRole('radio', { name: /开放公网端口|open a public port/i })
    await expect(publish).toBeChecked()
    const chosenFallbacks: string[] = []
    await page.route(url => url.pathname === `/api/apps/${appId}/access/domains/3`, async route => {
        const fallback = new URL(route.request().url()).searchParams.get('fallback') ?? ''
        chosenFallbacks.push(fallback)
        if (fallback === 'internal') await route.fulfill({ status: 409, json: { details: 'Test delete failed' } })
        else await route.fulfill({ status: 204 })
    })
    await internal.check()
    await deleteButton.click()
    await expect(deleteDialog.getByRole('alert')).toContainText('Test delete failed')
    await publish.check()
    await expect(internal).not.toBeChecked()
    let resumeAccessRefresh = () => { }
    const accessRefreshGate = new Promise<void>(resolve => { resumeAccessRefresh = resolve })
    await page.route(url => url.pathname === `/api/apps/${appId}/access`, async route => {
        await accessRefreshGate
        await route.fallback()
    }, { times: 1 })
    try {
        const accessRefresh = page.waitForRequest(request => new URL(request.url()).pathname === `/api/apps/${appId}/access`)
        await deleteButton.click()
        await accessRefresh
        await expect(deleteDialog).toBeHidden()
    } finally {
        resumeAccessRefresh()
    }
    expect(chosenFallbacks).toEqual(['internal', 'publish'])
})

test('database access shows public and internal addresses only according to the host port state', async ({ page }) => {
    await apiLogin(page)
    const appId = await firstInstalledAppId(page)
    const appDetailUrl = `/api/apps/${appId}`
    const appDetail = await (await page.request.get(appDetailUrl)).json()
    await page.route(url => url.pathname === appDetailUrl, route => route.fulfill({
        json: { ...appDetail, has_access: true, has_databases: true, app_name: 'postgresql' },
    }))
    const group = (service: string, port: number, extra: Record<string, unknown>) => ({
        service, container_port: port, protocol: 'tcp', roles: [], entries: [], bindings: [], ...extra,
    })
    await page.route(url => url.pathname === `/api/apps/${appId}/access`, route => route.fulfill({
        json: {
            app_id: appId,
            profile: { enabled: false }, candidates: [], proxy_hosts: [], certificates: [],
            credentials: [{ field: 'username', source: 'instance-config', kind: 'login', roles: ['db'] }],
            service_purposes: {
                postgres: 'relational-database', redis: 'cache', gitea: 'git-hosting', rabbitmq: 'message-broker',
            },
            service_groups: [
                group('postgres', 5432, {
                    usage: 'database-access', roles: ['db'], schemes: ['postgresql'], database_like: true,
                    mapped_port: 15432, configured_port: 15432,
                    external_address: '192.0.2.10:15432', internal_address: 'postgresql-demo:5432',
                }),
                group('redis', 6379, {
                    usage: 'cache', roles: ['cache'], schemes: ['redis'], database_like: true,
                    mapped_port: null, configured_port: null,
                    external_address: null, internal_address: 'postgresql-demo-redis:6379',
                }),
                group('gitea', 22, {
                    usage: 'ssh-access', roles: ['ssh'], schemes: ['ssh'], database_like: false,
                    mapped_port: 19022, configured_port: 19022,
                    external_address: '192.0.2.10:19022', internal_address: 'gitea-demo:22',
                }),
                group('rabbitmq', 5672, {
                    usage: 'messaging', roles: ['mq'], schemes: ['amqp'], database_like: false,
                    mapped_port: null, configured_port: null,
                    external_address: null, internal_address: 'rabbitmq-demo:5672',
                }),
            ],
        }
    }))
    await page.goto(`/myapps/${appId}?tab=access`)
    const result = page.locator('.myapps-access-table.is-result')
    const publicRow = result.getByRole('row').filter({ hasText: 'postgresql://192.0.2.10:15432' })
    await expect(publicRow.getByText('db', { exact: true })).toBeVisible({ timeout: 20000 })
    await expect(publicRow.getByText('postgresql://192.0.2.10:15432', { exact: true })).toBeVisible()
    await expect(publicRow.getByText(/^(公网|Public|内网|Internal)$/)).toHaveCount(0)
    await expect(publicRow.getByText('websoft9', { exact: true })).toHaveCount(0)
    await expect(result.getByRole('row').filter({ hasText: 'postgresql-demo:5432' })).toHaveCount(0)
    await expect(publicRow.locator('.myapps-access-cred-link')).toBeVisible()
    await publicRow.locator('.myapps-access-more-cell button').click()
    await expect(page.getByRole('menuitem', { name: /复制地址|Copy address/ })).toBeVisible()
    await expect(page.getByRole('menuitem', { name: /复制内网地址|Copy internal address/ })).toBeVisible()
    await page.keyboard.press('Escape')

    const internalOnlyRow = result.getByRole('row').filter({ hasText: 'postgresql-demo-redis:6379' })
    await expect(internalOnlyRow.locator('td.myapps-access-entry-cell')).toHaveText('cache')
    await expect(internalOnlyRow.getByText('redis://postgresql-demo-redis:6379', { exact: true })).toBeVisible()
    await expect(internalOnlyRow.getByText('websoft9', { exact: true })).toBeVisible()

    const sshRow = result.getByRole('row').filter({ hasText: '192.0.2.10:19022' })
    await expect(sshRow.getByText('ssh', { exact: true })).toBeVisible()
    await expect(sshRow.getByText('192.0.2.10:19022', { exact: true })).toBeVisible()
    await expect(sshRow.getByText(/^(公网|Public)$/)).toHaveCount(0)
    await expect(sshRow.getByText('websoft9', { exact: true })).toHaveCount(0)
    await expect(sshRow.locator('.myapps-access-cred-link')).toHaveCount(0)
    await sshRow.locator('.myapps-access-more-cell button').click()
    await expect(page.getByRole('menuitem', { name: /复制地址|Copy address/ })).toBeVisible()
    await expect(page.getByRole('menuitem', { name: /复制内网地址|Copy internal address/ })).toBeVisible()
    await expect(page.getByRole('menuitem', { name: /复制 SSH 命令|Copy SSH command/ })).toBeVisible()
    await page.keyboard.press('Escape')

    const mqRow = result.getByRole('row').filter({ hasText: 'amqp://rabbitmq-demo:5672' })
    await expect(mqRow.getByText('mq', { exact: true })).toBeVisible()
    await expect(mqRow.getByText('amqp://rabbitmq-demo:5672', { exact: true })).toBeVisible()
    await expect(mqRow.getByText('websoft9', { exact: true })).toBeVisible()
    await expect(mqRow.locator('.myapps-access-cred-link')).toHaveCount(0)
    await expect(internalOnlyRow.locator('.myapps-access-cred-link')).toHaveCount(0)
})

test('credential dialog supports standalone and direct fields found in upstream packages', async ({ page }) => {
    await apiLogin(page)
    const appId = await firstInstalledAppId(page)
    const appDetailUrl = `/api/apps/${appId}`
    const appDetail = await (await page.request.get(appDetailUrl)).json()
    await page.route(url => url.pathname === appDetailUrl, route => route.fulfill({ json: { ...appDetail, has_access: true, has_databases: false } }))
    const examples = [
        { name: 'Airflow', kind: 'initial', fields: [['setup-username', 'instance-config'], ['setup-password', 'instance-config']] },
        { name: 'Neo4j', kind: 'initial', fields: [['setup-username', 'instance-config']] },
        { name: 'code-server', kind: 'login', fields: [['password', 'instance-config']] },
        { name: 'LocalAI', kind: 'login', fields: [['token', 'instance-config']] },
        { name: 'Jenkins', kind: 'initial', fields: [['setup-password', 'container-file']] },
        { name: 'YouTrack', kind: 'initial', fields: [['setup-token', 'container-file']] },
        { name: 'Vault', kind: 'login', fields: [['token', 'container-log']] },
    ]
    let activeExample = examples[0]
    await page.route(url => url.pathname === `${appDetailUrl}/access`, route => route.fulfill({
        json: {
            app_id: appId, profile: { enabled: false }, candidates: [], proxy_hosts: [], certificates: [],
            credentials: activeExample.fields.map(([field, source]) => ({ field, source, kind: activeExample.kind, roles: ['web'] })),
            service_groups: [{ service: 'web', container_port: 80, protocol: 'tcp', roles: ['web'], entries: [{ role: 'web', url: 'https://app.example.test/' }], bindings: [] }],
        }
    }))
    await page.route(`**${appDetailUrl}/access/credentials/*`, route => {
        const field = new URL(route.request().url()).pathname.split('/').at(-1)
        const source = activeExample.fields.find(([id]) => id === field)?.[1]
        return route.fulfill({ json: { field, source, status: 'ready', content: `${activeExample.name} test value` } })
    })

    for (const example of examples) await test.step(example.name, async () => {
        activeExample = example
        await page.goto(`/myapps/${appId}?tab=access`)
        await page.locator('.myapps-access-cred-link').click()
        const dialog = page.getByRole('dialog')
        await expect(dialog.locator('.myapps-access-credential-group')).toHaveCount(1)
        const rows = dialog.locator('.myapps-creds-row')
        await expect(rows).toHaveCount(example.fields.length)
        const isDirect = example.fields[0][1] === 'instance-config'
        if (isDirect) {
            await expect(dialog.locator('.myapps-runtime-credential-fetch')).toHaveCount(0)
            await expect(dialog.locator('.myapps-creds-copy-btn')).toHaveCount(example.fields.length)
            await expect(dialog.locator('.myapps-creds-dots')).toHaveCount(example.fields.filter(([field]) => !field.endsWith('username')).length)
        } else {
            const isToken = example.fields[0][0].endsWith('token')
            await expect(rows.first().locator('.myapps-creds-label')).toHaveText(isToken ? 'Token' : /^(密码|Password)$/)
            await rows.first().getByRole('button', { name: isToken ? /获取\s*Token|Get Token/ : /获取密码|Get Password/ }).click()
            await expect(rows.first().getByText(`${example.name} test value`, { exact: true })).toBeVisible()
        }
        await dialog.getByRole('button', { name: /^(关闭|Close)$/ }).click()
    })
})

async function apiLogin(page: Page) {
    const response = await page.request.post('/api/auth/login', { data: { username, password } })
    expect(response.ok(), `login failed: ${response.status()}`).toBeTruthy()
}

/** Picks an installed application from the API so the test does not depend on a fixture name. */
async function firstInstalledAppId(page: Page): Promise<string> {
    const response = await page.request.get('/api/apps')
    expect(response.ok(), `cannot list apps: ${response.status()}`).toBeTruthy()
    const apps = (await response.json()) as Array<{ app_id?: string }>
    const appId = apps.map((app) => app.app_id).find((value): value is string => Boolean(value))
    expect(appId, 'the platform has no installed application to open').toBeTruthy()
    return appId as string
}

async function openDetail(page: Page, width: number) {
    await page.setViewportSize({ width, height: 900 })
    await apiLogin(page)
    const appId = await firstInstalledAppId(page)
    await page.goto(`/myapps/${appId}`)
    await expect(page.locator(OVERLAY).first()).toBeVisible({ timeout: 30000 })
    return appId
}

test('an open application detail follows the content area on resize and on sidebar collapse', async ({ page }) => {
    await openDetail(page, 1400)
    await expect.poll(() => currentDelta(page, OVERLAY), { timeout: 15000 }).toBeLessThanOrEqual(1)

    const wide = await measureScope(page, OVERLAY)
    expect(wide).not.toBeNull()

    // 1. Window resize (the original bug report).
    await page.setViewportSize({ width: NARROW_VIEWPORT, height: 900 })
    await expect.poll(async () => {
        const snapshot = await measureScope(page, OVERLAY)
        if (!snapshot) {
            return -1
        }
        return snapshot.main.width < wide!.main.width - 100 ? snapshot.delta : -1
    }, { timeout: 15000 }).toBeLessThanOrEqual(1)

    await page.setViewportSize({ width: 1400, height: 900 })
    await expect.poll(async () => {
        const snapshot = await measureScope(page, OVERLAY)
        if (!snapshot) {
            return -1
        }
        return Math.abs(snapshot.main.width - wide!.main.width) < 5 ? snapshot.delta : -1
    }, { timeout: 15000 }).toBeLessThanOrEqual(1)

    // 2. Layout change without any window resize: only an observed element notices this.
    const collapseButton = page.locator('.app-shell-nav-item--collapse')
    await expect(collapseButton).toBeVisible({ timeout: 15000 })
    await collapseButton.click()

    await expect.poll(async () => {
        const snapshot = await measureScope(page, OVERLAY)
        if (!snapshot) {
            return -1
        }
        return snapshot.main.width > wide!.main.width + 50 ? snapshot.delta : -1
    }, { timeout: 15000 }).toBeLessThanOrEqual(1)

    await collapseButton.click()
    await expect.poll(async () => {
        const snapshot = await measureScope(page, OVERLAY)
        if (!snapshot) {
            return -1
        }
        return Math.abs(snapshot.main.width - wide!.main.width) < 5 ? snapshot.delta : -1
    }, { timeout: 15000 }).toBeLessThanOrEqual(1)
})

test('the application detail switches to a stacked layout through the container query', async ({ page }) => {
    await openDetail(page, 1400)
    const layout = page.locator('.myapps-detail-layout').first()
    await expect(layout).toBeVisible({ timeout: 30000 })

    // 宽内容列:侧栏 + 内容两栏并排
    await expect.poll(async () => layout.evaluate((element) => getComputedStyle(element).flexDirection), {
        timeout: 15000,
    }).toBe('row')

    await page.setViewportSize({ width: NARROW_VIEWPORT, height: 900 })

    // 窄内容列:容器查询切成单列,导航占满整行
    await expect.poll(async () => layout.evaluate((element) => getComputedStyle(element).flexDirection), {
        timeout: 15000,
    }).toBe('column')

    const narrow = await page.evaluate(() => {
        const layoutElement = document.querySelector('.myapps-detail-layout') as HTMLElement
        const navColumn = document.querySelector('.myapps-detail-nav-col') as HTMLElement
        const shell = document.querySelector('.myapps-detail-shell') as HTMLElement
        return {
            layoutWidth: layoutElement.getBoundingClientRect().width,
            navWidth: navColumn.getBoundingClientRect().width,
            overflow: shell.scrollWidth - shell.clientWidth,
        }
    })

    expect(narrow.navWidth).toBeGreaterThan(narrow.layoutWidth - 2)
    // 变窄后不能出现横向滚动条:宽表格改为在自身容器内横向滚动
    expect(narrow.overflow).toBeLessThanOrEqual(1)
})
