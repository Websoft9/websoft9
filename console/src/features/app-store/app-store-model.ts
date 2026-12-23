export function getAppStoreSyncFeedback(status: string | undefined, requestFailed = false): {
    severity: 'success' | 'error'
    messageKey: string
} {
    if (!requestFailed && status === 'ready') {
        return { severity: 'success', messageKey: 'appStorePage.feedback.refreshComplete' }
    }
    return {
        severity: 'error',
        messageKey: !requestFailed && status === 'incompatible'
            ? 'appStorePage.feedback.upgradeRequired'
            : 'appStorePage.feedback.refreshFailed',
    }
}

export type AppStoreSyncFailureKind = 'network' | 'integrity' | 'unavailable' | 'schema' | 'unknown'

export type AppStoreNoticeDescriptor = {
    severity: 'warning' | 'error'
    titleKey: string
    detailKind: 'incompatible' | 'assetsUnavailable' | 'refreshFailed'
    failureKind?: AppStoreSyncFailureKind
}

export const APP_STORE_SYNC_FAILURE_MESSAGE_KEYS: Record<AppStoreSyncFailureKind, string> = {
    network: 'appStorePage.feedback.syncFailure.network',
    integrity: 'appStorePage.feedback.syncFailure.integrity',
    unavailable: 'appStorePage.feedback.syncFailure.unavailable',
    schema: 'appStorePage.feedback.syncFailure.schema',
    unknown: 'appStorePage.feedback.syncFailure.unknown',
}

const APP_STORE_SYNC_FAILURE_KINDS: readonly string[] = Object.keys(APP_STORE_SYNC_FAILURE_MESSAGE_KEYS)

export function resolveAppStoreSyncFailureKind(code?: string | null): AppStoreSyncFailureKind {
    const normalized = (code ?? '').trim().toLowerCase()
    return APP_STORE_SYNC_FAILURE_KINDS.includes(normalized)
        ? (normalized as AppStoreSyncFailureKind)
        : 'unknown'
}

export function resolveAppStoreNotice(
    syncStatus: string | undefined,
    assetsStatus: string | undefined,
    lastSyncErrorCode?: string | null,
): AppStoreNoticeDescriptor | null {
    const unavailable = assetsStatus === 'unavailable' || assetsStatus === 'updating'
    if (syncStatus === 'incompatible') {
        return {
            severity: unavailable ? 'error' : 'warning',
            titleKey: 'appStorePage.incompatibility.title',
            detailKind: 'incompatible',
        }
    }
    if (syncStatus === 'failed') {
        return {
            severity: 'error',
            titleKey: 'appStorePage.incompatibility.lastSyncTitle',
            detailKind: unavailable ? 'assetsUnavailable' : 'refreshFailed',
            failureKind: resolveAppStoreSyncFailureKind(lastSyncErrorCode),
        }
    }
    if (assetsStatus === 'updating') {
        return {
            severity: 'warning',
            titleKey: 'appStorePage.incompatibility.assetsUpdatingTitle',
            detailKind: 'assetsUnavailable',
        }
    }
    if (assetsStatus === 'unavailable') {
        return {
            severity: 'error',
            titleKey: 'appStorePage.incompatibility.assetsUnavailableTitle',
            detailKind: 'assetsUnavailable',
        }
    }
    return null
}

export type AppStoreCatalogItem = {
    key?: string
    title?: string
    position?: number | null
    linkedFrom?: {
        catalogCollection?: {
            items?: AppStoreCatalogItem[]
        }
    }
    catalogCollection?: {
        items?: AppStoreCatalogItem[]
    }
}

export type AppStoreLogo = {
    imageurl?: string
}

export type AppStoreScreenshot = {
    key?: string
    value?: string
}

export type AppStoreScreenshotSource = AppStoreScreenshot | string

export type AppStoreDistribution = {
    key?: string
    value?: string | string[]
}

export type AppStoreInstallProfile = {
    settings?: Record<string, string>
    is_external_database?: boolean
    replaced_services?: string[]
}

type AppStoreAccessPort = {
    service: string
    container_port: number
    protocol: 'tcp' | 'udp'
    /** URL-capable listener: only these groups can take a domain. */
    can_bind_domain?: boolean
    /** Classified from the endpoint roles: `ui` groups are the ones recommended a domain. */
    main_kind?: 'ui' | 'api' | 'infra'
    purpose?: string
    usage?: string
    /** Every listener of the group, carrying the roles that describe what it serves. */
    endpoints?: Array<{ roles?: string[]; scheme?: string; path?: string }>
    scope?: 'public' | 'internal' | 'none'
    port_setting?: string
}

export type AppStoreDatabaseDriver = {
    driver: string
    default_port?: number
}

export type AppStoreDatabaseOption = {
    service: string
    internal_driver?: string | null
    external_only?: boolean
    drivers?: AppStoreDatabaseDriver[]
    database_required?: boolean
    note?: string
}

export type AppStoreServiceInstall = {
    declared?: boolean
    default_scheme?: 'http' | 'https'
    requires_image_auth?: boolean
    image_auth_registry?: string
    ports?: (AppStoreAccessPort & { scope: NonNullable<AppStoreAccessPort['scope']>; setting: string; public: boolean; requireDomain?: boolean; requireHttps?: boolean })[]
    inventory?: (Omit<AppStoreAccessPort, 'container_port'> & { container_port: number | string | null })[]
    database_options?: AppStoreDatabaseOption[]
}

export type AppStoreInstallPort = AppStoreAccessPort & { id: string; public: boolean; requireDomain?: boolean; requireHttps?: boolean }

export function getServiceInstallPorts(install: AppStoreServiceInstall | null | undefined): AppStoreInstallPort[] | undefined {
    if (!install) return undefined
    return (install.ports ?? []).map((port) => ({
        ...port,
        id: `${port.service}:${port.container_port}/${port.protocol}`,
        can_bind_domain: port.scope === 'public' && port.protocol === 'tcp' && port.requireDomain !== false
            && Boolean(port.endpoints?.some(({ scheme }) => scheme === 'http' || scheme === 'https' || scheme === 'ws' || scheme === 'wss')),
        port_setting: port.setting,
    }))
}

export type AppStoreApp = {
    service_install?: AppStoreServiceInstall | null
    service_install_versions?: Record<string, Record<string, AppStoreServiceInstall | null>>
    service_install_errors?: Record<string, Record<string, string>>
    package_revision?: string
    unmanaged_ports?: (AppStoreAccessPort & { mapped_port: number })[] | null
    key?: string
    app_origin?: 'local' | 'development'
    hot?: number
    trademark?: string
    summary?: string
    overview?: string
    description?: string | null
    websiteurl?: string
    updatedAt?: string
    screenshots?: AppStoreScreenshotSource[]
    distribution?: AppStoreDistribution[]
    vcpu?: number
    memory?: number
    storage?: number
    logo?: AppStoreLogo
    catalogCollection?: {
        items?: AppStoreCatalogItem[]
    }
    settings?: Record<string, string>
    is_web_app?: boolean
    default_scheme?: 'http' | 'https'
    profiles?: Record<string, AppStoreInstallProfile>
    help?: Record<string, string>
    production?: boolean
    relatedAppsCollection?: {
        items?: { key?: string; trademark?: string }[]
    }
}

export type AppStoreCategory = {
    id: string
    label: string
}

export type AppStoreInstallDistribution = {
    dist: string
    versions: string[]
}

function normalizeLabel(value: string | undefined, fallback: string) {
    return value?.trim() || fallback
}

export function getAppStoreCategories(apps: AppStoreApp[]): AppStoreCategory[] {
    const seen = new Map<string, AppStoreCategory>()

    for (const app of apps) {
        const mainCategories = app.catalogCollection?.items ?? []

        for (const mainCategory of mainCategories) {
            const mainId = normalizeLabel(mainCategory.key, normalizeLabel(mainCategory.title, 'other')).toLowerCase()
            const mainLabel = normalizeLabel(mainCategory.title, normalizeLabel(mainCategory.key, 'Other'))

            if (!seen.has(mainId)) {
                seen.set(mainId, { id: mainId, label: mainLabel })
            }

            const subCategories = mainCategory.catalogCollection?.items ?? []

            for (const subCategory of subCategories) {
                const subId = normalizeLabel(subCategory.key, normalizeLabel(subCategory.title, mainId)).toLowerCase()
                const subLabel = normalizeLabel(subCategory.title, normalizeLabel(subCategory.key, mainLabel))

                if (!seen.has(subId)) {
                    seen.set(subId, { id: subId, label: subLabel })
                }
            }
        }
    }

    return [...seen.values()].sort((left, right) => left.label.localeCompare(right.label))
}

export function getAppStoreSubCategories(apps: AppStoreApp[], selectedCategoryId: string) {
    if (selectedCategoryId === 'all') {
        return []
    }

    const seen = new Map<string, AppStoreCategory>()

    for (const app of apps) {
        for (const mainCategory of app.catalogCollection?.items ?? []) {
            const mainId = normalizeLabel(mainCategory.key, normalizeLabel(mainCategory.title, 'other')).toLowerCase()
            if (mainId !== selectedCategoryId) {
                continue
            }

            for (const subCategory of mainCategory.catalogCollection?.items ?? []) {
                const subId = normalizeLabel(subCategory.key, normalizeLabel(subCategory.title, mainId)).toLowerCase()
                const subLabel = normalizeLabel(subCategory.title, normalizeLabel(subCategory.key, mainCategory.title ?? 'Other'))

                if (!seen.has(subId)) {
                    seen.set(subId, { id: subId, label: subLabel })
                }
            }
        }
    }

    return [...seen.values()].sort((left, right) => left.label.localeCompare(right.label))
}

export function matchesAppStoreMainCategory(app: AppStoreApp, selectedCategoryId: string) {
    if (selectedCategoryId === 'all') {
        return true
    }

    return (app.catalogCollection?.items ?? []).some((mainCategory) => {
        const mainId = normalizeLabel(mainCategory.key, normalizeLabel(mainCategory.title, 'other')).toLowerCase()
        return mainId === selectedCategoryId
    })
}

export function matchesAppStoreSubCategory(app: AppStoreApp, selectedSubCategoryId: string) {
    if (selectedSubCategoryId === 'all') {
        return true
    }

    return (app.catalogCollection?.items ?? []).some((mainCategory) => {
        return (mainCategory.catalogCollection?.items ?? []).some((subCategory) => {
            const subId = normalizeLabel(subCategory.key, normalizeLabel(subCategory.title, mainCategory.key ?? 'other')).toLowerCase()
            return subId === selectedSubCategoryId
        })
    })
}

export function matchesAppStoreCategory(app: AppStoreApp, selectedCategoryId: string) {
    if (selectedCategoryId === 'all') {
        return true
    }

    const mainCategories = app.catalogCollection?.items ?? []

    return mainCategories.some((mainCategory) => {
        const mainId = normalizeLabel(mainCategory.key, normalizeLabel(mainCategory.title, 'other')).toLowerCase()
        if (mainId === selectedCategoryId) {
            return true
        }

        const subCategories = mainCategory.catalogCollection?.items ?? []
        return subCategories.some((subCategory) => normalizeLabel(subCategory.key, normalizeLabel(subCategory.title, mainId)).toLowerCase() === selectedCategoryId)
    })
}

export function matchesAppStoreSearch(app: AppStoreApp, keyword: string) {
    const normalizedKeyword = keyword.trim().toLowerCase()

    if (!normalizedKeyword) {
        return true
    }

    const searchableParts = [app.key, app.trademark, app.summary]

    return searchableParts.some((part) => part?.toLowerCase().includes(normalizedKeyword))
}

export function getAppStoreVersionSummary(app: AppStoreApp) {
    return getAppStoreInstallDistributions(app).flatMap(({ versions }) => versions).join(', ')
}

const versionCollator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })

function sortAppStoreVersions(versions: string[]) {
    return [...new Set(versions)].sort((left, right) => {
        const latestOrder = Number(left.toLowerCase() === 'latest') - Number(right.toLowerCase() === 'latest')
        if (latestOrder) return latestOrder
        const leftVersion = /^v?(\d+(?:\.\d+)*)([^+]*)(?:\+.*)?$/i.exec(left)
        const rightVersion = /^v?(\d+(?:\.\d+)*)([^+]*)(?:\+.*)?$/i.exec(right)
        if (!leftVersion || !rightVersion) {
            return Number(Boolean(rightVersion)) - Number(Boolean(leftVersion)) || versionCollator.compare(right, left)
        }
        const leftParts = leftVersion[1].split('.')
        const rightParts = rightVersion[1].split('.')
        for (let index = 0; index < Math.max(leftParts.length, rightParts.length); index += 1) {
            const order = versionCollator.compare(rightParts[index] ?? '0', leftParts[index] ?? '0')
            if (order) return order
        }
        return Number(Boolean(leftVersion[2])) - Number(Boolean(rightVersion[2]))
            || versionCollator.compare(rightVersion[2], leftVersion[2])
    })
}

export function getAppStoreInstallDistributions(app: AppStoreApp): AppStoreInstallDistribution[] {
    return (app.distribution ?? [])
        .map((item) => {
            const dist = normalizeLabel(item.key, 'community').toLowerCase()
            const versions = Array.isArray(item.value)
                ? item.value.map((value) => value.trim()).filter(Boolean)
                : (item.value ?? '')
                    .split(',')
                    .map((value) => value.trim())
                    .filter(Boolean)

            return {
                dist,
                versions: sortAppStoreVersions(versions),
            }
        })
        .filter((item) => item.versions.length > 0)
}

export function getPreferredAppStoreInstallDistribution(app: AppStoreApp) {
    const distributions = getAppStoreInstallDistributions(app)
    return distributions.find(({ dist }) => dist === 'community') ?? distributions[0] ?? { dist: 'community', versions: ['latest'] }
}

export function getDefaultAppStoreInstallVersion(versions: string[]) {
    return sortAppStoreVersions(versions)[0] ?? ''
}

export function getPreferredAppStoreScreenshot(app: AppStoreApp) {
    for (const screenshot of app.screenshots ?? []) {
        if (typeof screenshot === 'string') {
            if (screenshot.trim()) {
                return screenshot
            }
            continue
        }
        if (screenshot.value?.trim()) {
            return screenshot.value
        }
    }

    return undefined
}

export function getAppStoreCategoryLabels(app: AppStoreApp) {
    const labels = new Set<string>()

    for (const mainCategory of app.catalogCollection?.items ?? []) {
        const mainLabel = normalizeLabel(mainCategory.title, normalizeLabel(mainCategory.key, 'Other'))
        labels.add(mainLabel)

        for (const subCategory of mainCategory.catalogCollection?.items ?? []) {
            labels.add(normalizeLabel(subCategory.title, normalizeLabel(subCategory.key, mainLabel)))
        }
    }

    return [...labels]
}